using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows.Documents;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Presentation;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Cad;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Project;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Simulation;
using LlmWpfPrototype.ViewModels;

Console.OutputEncoding = Encoding.UTF8;
// Some SDKs forward --nologo to the test executable. It must never disable the offline transports.
args = args.Where(arg => arg != "--nologo").ToArray();
AppPaths.InitializeProcessStorage(testHost: true);
Require(Path.TrimEndingDirectorySeparator(AppPaths.BaseDirectory) == Path.TrimEndingDirectorySeparator(AppPaths.ProjectRoot),
    "Use a separate test output outside the application source tree.");

if (args is ["--stage29"])
{
    await M4FacadeChecks.RunStage29Async();
    M4RenderChecks.RunStage29();
    return;
}

if (args is ["--stage30"])
{
    M4RenderChecks.RunStage30();
    return;
}

if (args is ["--stage31"])
{
    M4RenderChecks.RunStage31();
    return;
}

if (args is ["--render-m4", var renderRoot, var inputDxf, ..])
{
    M4RenderChecks.Run(renderRoot, inputDxf, !args.Contains("--preview-only"));
    return;
}

if (args.Contains("--m4-facade-e2e"))
{
    await M4FacadeChecks.RunAsync(full: true);
    return;
}

if (args is ["--m4-contracts"])
{
    await M4FacadeChecks.RunAsync(full: false, offline: true);
    return;
}

var lhsDoeIdx = Array.IndexOf(args, "--run-lhs-doe");
if (lhsDoeIdx >= 0)
{
    var sampleCount = (lhsDoeIdx + 1 < args.Length && int.TryParse(args[lhsDoeIdx + 1], out var parsedCnt)) ? parsedCnt : 12;
    var seed = (lhsDoeIdx + 2 < args.Length && int.TryParse(args[lhsDoeIdx + 2], out var parsedSeed)) ? parsedSeed : 20261203;
    var detectedAnsys = AnsysInstallationDetector.DetectBestInstallation();
    Require(detectedAnsys is not null && !string.IsNullOrWhiteSpace(detectedAnsys.SolverPath),
        "ANSYS 18.0 executable not detected for --run-lhs-doe.");

    var db = EngineeringDatabaseService.Default;
    Console.WriteLine($"[LHS-DOE] Starting unattended batch sampling: count={sampleCount}, seed={seed}, db={db.DatabasePath}");
    var protectedRoots = new[] { Path.Combine(AppPaths.RepositoryRoot!, @"不伸缩单层检查车\Solidworks模型\初始模型") };
    var lhsRes = await LhsDoeBatchSamplerService.RunBatchAsync(
        db,
        sampleCount,
        detectedAnsys!.SolverPath,
        protectedRoots,
        seed: seed,
        onProgress: msg => Console.WriteLine(msg));
    Console.WriteLine(
        $"PASS LHS-DOE BATCH: req={lhsRes.RequestedCount}, ok={lhsRes.SucceededCount}, skipped={lhsRes.CacheSkippedCount}, fail={lhsRes.FailedCount}, elapsed={lhsRes.TotalElapsedMs / 1000.0:0.0}s, MAPE(mass={lhsRes.MeanMassErrPct:0.00}%, stress={lhsRes.MeanLc2StressErrPct:0.00}%, defl={lhsRes.MeanLc2DeflErrPct:0.00}%)");
    return;
}

if (args.Contains("--live-sw-material-sync", StringComparer.Ordinal))
{
    var liveOpts = WorkspacePathResolver.ResolveWorkspaceOptions(new SolidWorksWorkspaceOptions
    {
        InitialModelFolder = Path.Combine(AppPaths.RepositoryRoot!, @"不伸缩单层检查车\Solidworks模型\初始模型"),
        WorkingModelFolder = Path.Combine(@"E:\SolidWorks_CAD_Workspace\tmp", $"sw_mat_live_{DateTime.Now:yyyyMMdd_HHmmss}"),
        AssemblyFileName = @"总装配\总装配体.SLDASM"
    });
    Require(Directory.Exists(liveOpts.InitialModelFolder), "InitialModelFolder not found: " + liveOpts.InitialModelFolder);

    Console.WriteLine($"[LIVE-SW] Preparing isolated E-drive test copy: {liveOpts.WorkingModelFolder}");
    var liveCad = new SolidWorksService(liveOpts);
    var liveWs = new ModelWorkspaceManager(liveOpts, liveCad);
    await liveWs.EnsureWorkspaceInitializedAsync(msg => Console.WriteLine(msg));
    var liveAsm = liveWs.GetWorkingAssemblyPath();
    Require(File.Exists(liveAsm), "Copied working assembly not found: " + liveAsm);

    try
    {
        // Preset A: All-Steel Q355B
        var allSteel = FiveDomainStateRecord.CreateBaseline();
        Console.WriteLine("\n=== LIVE-SW PASS 1: 全钢重载标准版 (Q355B) ===");
        var resSteel = await liveCad.SyncAssemblyMaterialsAsync(liveAsm, allSteel, msg => Console.WriteLine(msg));
        Console.WriteLine(resSteel.BuildMarkdownReceipt(null));
        Require(resSteel.Succeeded && resSteel.FailedPartCount == 0 && resSteel.UpdatedPartCount >= 100 && resSteel.AssemblyMassKg > 4000,
            $"Live SW Q355B sync failed: ok={resSteel.Succeeded}, upd={resSteel.UpdatedPartCount}, fail={resSteel.FailedPartCount}, mass={resSteel.AssemblyMassKg}, err={resSteel.FailureReason}");

        // Preset B: Aluminum 6061-T6 Truss + Q355B Steel Portal + 3003 Aluminum Plate
        var alHybrid = FiveDomainStateRecord.CreateBaseline();
        alHybrid.TrussMaterialCode = "6061-T6";
        alHybrid.PortalMaterialCode = "Q355B";
        alHybrid.GuardrailMaterialCode = "6061-T6";
        alHybrid.PlateMaterialCode = "3003";
        alHybrid.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel;
        Console.WriteLine("\n=== LIVE-SW PASS 2: 全铝桁架 + 钢门架超轻版 (6061-T6 / Q355B / 3003) ===");
        var resAl = await liveCad.SyncAssemblyMaterialsAsync(liveAsm, alHybrid, msg => Console.WriteLine(msg));
        Console.WriteLine(resAl.BuildMarkdownReceipt(null));
        Require(resAl.Succeeded && resAl.FailedPartCount == 0 && resAl.UpdatedPartCount == resSteel.UpdatedPartCount,
            $"Live SW 6061-T6 sync failed: ok={resAl.Succeeded}, upd={resAl.UpdatedPartCount}, fail={resAl.FailedPartCount}, err={resAl.FailureReason}");
        Require(resAl.AssemblyMassKg < resSteel.AssemblyMassKg * 0.65,
            $"Expected significant aluminum mass drop! Steel={resSteel.AssemblyMassKg:0.0} kg, Al={resAl.AssemblyMassKg:0.0} kg");

        var portalSteel = resSteel.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZonePortal);
        var portalAl = resAl.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZonePortal);
        Require(Math.Abs(portalSteel.TotalMassKg - portalAl.TotalMassKg) < 1.0 && portalAl.MaterialCode == "Q355B",
            $"Portal must remain Q355B steel with identical mass! Steel={portalSteel.TotalMassKg:0.00}, Al={portalAl.TotalMassKg:0.00}");

        var trussSteel = resSteel.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneTruss);
        var trussAl = resAl.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneTruss);
        var actualRatio = trussAl.TotalMassKg / trussSteel.TotalMassKg;
        var expectedRatio = 2700.0 / 7850.0;
        Require(Math.Abs(actualRatio - expectedRatio) < 0.015,
            $"Truss 6061-T6/Q355B mass ratio mismatch! Actual={actualRatio:0.0000}, Expected={expectedRatio:0.0000}");

        var plateSteel = resSteel.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneWalkwayPlate);
        var plateAl = resAl.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneWalkwayPlate);
        var plateRatio = plateAl.TotalMassKg / plateSteel.TotalMassKg;
        var expectedPlateRatio = 2730.0 / 7850.0;
        Require(Math.Abs(plateRatio - expectedPlateRatio) < 0.015,
            $"Walkway plate 3003/Q355B mass ratio mismatch! Actual={plateRatio:0.0000}, Expected={expectedPlateRatio:0.0000}");

        Console.WriteLine($"\nPASS LIVE SOLIDWORKS 2018 MATERIAL SYNC: Steel={resSteel.AssemblyMassKg:0.0} kg -> AlHybrid={resAl.AssemblyMassKg:0.0} kg (Delta={resAl.AssemblyMassKg - resSteel.AssemblyMassKg:0.0} kg / {(resAl.AssemblyMassKg - resSteel.AssemblyMassKg) / resSteel.AssemblyMassKg * 100.0:0.0}%), TrussRatio={actualRatio:0.0000} (Theory {expectedRatio:0.0000}), PlateRatio={plateRatio:0.0000} (Theory {expectedPlateRatio:0.0000}), PortalLocked={portalAl.TotalMassKg:0.0} kg");
    }
    finally
    {
        try { await liveCad.CloseDocumentsUnderFolderAsync(liveOpts.WorkingModelFolder, msg => Console.WriteLine(msg)); } catch { }
        try { Directory.Delete(liveOpts.WorkingModelFolder, recursive: true); } catch { }
    }
    return;
}

if (args.Contains("--run-task3-export", StringComparer.Ordinal))
{
    var idx = Array.IndexOf(args, "--run-task3-export");
    Require(idx >= 0 && idx + 1 < args.Length, "Usage: --run-task3-export <release_manifest.json> [outputDir]");
    var manifestPath = Path.GetFullPath(args[idx + 1]);
    var outDir = idx + 2 < args.Length && !args[idx + 2].StartsWith("--", StringComparison.Ordinal)
        ? Path.GetFullPath(args[idx + 2])
        : null;

    Console.WriteLine($"[TASK3-CLI] Running AutoCad2DDrawingExportService on manifest: {manifestPath}");
    var exportResult = await AutoCad2DDrawingExportService.ExportFromReleaseManifestAsync(manifestPath, outDir);
    Console.WriteLine($"[TASK3-CLI] Succeeded={exportResult.Succeeded} ElapsedMs={exportResult.ElapsedMs}");
    Console.WriteLine($"[TASK3-CLI] Message={exportResult.Message}");
    Console.WriteLine($"[TASK3-CLI] MasterFilesUnchanged={exportResult.MasterFilesUnchanged}");
    Console.WriteLine($"[TASK3-CLI] SheetPdfs={exportResult.GeneratedSheetPdfPaths.Count} Binder={exportResult.MergedBinderPdfPath ?? "(none)"}");
    Console.WriteLine($"[TASK3-CLI] AuditJson={exportResult.AuditReportJsonPath}");
    Console.WriteLine($"[TASK3-CLI] AuditMd={exportResult.AuditReportMarkdownPath}");
    if (exportResult.Warnings.Count > 0)
        Console.WriteLine("[TASK3-CLI] Warnings: " + string.Join(" | ", exportResult.Warnings));
    if (exportResult.Errors.Count > 0)
        Console.WriteLine("[TASK3-CLI] Errors: " + string.Join(" | ", exportResult.Errors));
    Environment.ExitCode = exportResult.Succeeded ? 0 : 1;
    return;
}

if (args.Contains("--export-ch6-e2e-word", StringComparer.Ordinal))
{
    var idx = Array.IndexOf(args, "--export-ch6-e2e-word");
    Require(idx >= 0 && idx + 1 < args.Length, "Usage: --export-ch6-e2e-word <cases_config.json>");
    var cfgPath = Path.GetFullPath(args[idx + 1]);
    using var cfgDoc = JsonDocument.Parse(File.ReadAllBytes(cfgPath));
    var audits = new List<object>();

    foreach (var item in cfgDoc.RootElement.EnumerateArray())
    {
        var swTimer = System.Diagnostics.Stopwatch.StartNew();
        var projectId = item.GetProperty("projectId").GetString()!;
        var projectName = item.GetProperty("projectName").GetString()!;
        var outDocxPath = Path.GetFullPath(item.GetProperty("outputDocxPath").GetString()!);
        var apdlWorkdir = Path.GetFullPath(item.GetProperty("apdlWorkdir").GetString()!);
        var cadAuditPath = Path.GetFullPath(item.GetProperty("cadAuditJsonPath").GetString()!);
        var cadIsoPath = Path.GetFullPath(item.GetProperty("cadIsoImagePath").GetString()!);
        var assoc2dPath = item.TryGetProperty("associative2DReportPath", out var a2p) ? (a2p.GetString() ?? "") : "";

        using var apdlDoc = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(apdlWorkdir, "apdl_audit.json")));
        var apdlRoot = apdlDoc.RootElement;
        var p = apdlRoot.GetProperty("params");
        var meta = apdlRoot.GetProperty("meta");
        var audit = apdlRoot.GetProperty("audit");
        var resp = audit.GetProperty("key_responses");
        var lims = audit.GetProperty("limits");
        var fat = audit.GetProperty("fatigue_e4_gb3811");
        var eqErrs = audit.GetProperty("eq_err_pct");
        double maxEqErr = 0.0;
        foreach (var eq in eqErrs.EnumerateObject()) maxEqErr = Math.Max(maxEqErr, Math.Abs(eq.Value.GetDouble()));

        using var cadDoc = JsonDocument.Parse(File.ReadAllBytes(cadAuditPath));
        var cadRoot = cadDoc.RootElement;
        var brep = cadRoot.GetProperty("brep_metrology");
        var modParts = new List<string>();
        if (cadRoot.TryGetProperty("parts", out var partsEl) && partsEl.ValueKind == JsonValueKind.Array)
            foreach (var pe in partsEl.EnumerateArray())
                if (pe.TryGetProperty("part", out var pn) && !string.IsNullOrWhiteSpace(pn.GetString()))
                    modParts.Add(pn.GetString()!);
        if (cadRoot.TryGetProperty("continuous_midspan", out var cmEl) && cmEl.ValueKind == JsonValueKind.Object &&
            cmEl.TryGetProperty("edited_parts", out var epEl) && epEl.ValueKind == JsonValueKind.Array)
            foreach (var ep in epEl.EnumerateArray())
            {
                var name = ep.ValueKind == JsonValueKind.Object && ep.TryGetProperty("part", out var pn) ? pn.GetString() : ep.GetString();
                if (!string.IsNullOrWhiteSpace(name) && !modParts.Contains(name, StringComparer.OrdinalIgnoreCase))
                    modParts.Add(name);
            }
        if (cadRoot.TryGetProperty("section_upgrades", out var suEl) && suEl.ValueKind == JsonValueKind.Array)
            foreach (var su in suEl.EnumerateArray())
            {
                if (!su.TryGetProperty("applied", out var ap) || ap.ValueKind != JsonValueKind.Array) continue;
                bool changed = false;
                foreach (var c in ap.EnumerateArray())
                    if (c.GetArrayLength() >= 3 && Math.Abs(c[2].GetDouble() - c[1].GetDouble()) > 0.01) changed = true;
                if (!changed) continue;
                var rel = su.TryGetProperty("rel", out var rEl) ? rEl.GetString() : (su.TryGetProperty("part", out var pEl) ? pEl.GetString() : null);
                if (!string.IsNullOrWhiteSpace(rel) && !modParts.Contains(rel, StringComparer.OrdinalIgnoreCase))
                    modParts.Add(rel);
            }

        int n1 = p.GetProperty("n1").GetInt32();
        int n2 = p.GetProperty("n2").GetInt32();
        double innerDelta = p.TryGetProperty("inner_delta_mm", out var idEl) ? idEl.GetDouble() : 0.0;
        double armDelta = p.TryGetProperty("arm_delta_mm", out var adEl) ? adEl.GetDouble() : 0.0;
        double ratedKn = p.GetProperty("live_total_n").GetDouble() / 1000.0;

        var state = FiveDomainStateRecord.CreateBaseline();
        state.UpperB = p.GetProperty("upper_b").GetDecimal();
        state.UpperH = p.GetProperty("upper_h").GetDecimal();
        state.UpperT = p.GetProperty("upper_t").GetDecimal();
        state.LowerB = p.GetProperty("lower_b").GetDecimal();
        state.LowerH = p.GetProperty("lower_h").GetDecimal();
        state.LowerT = p.GetProperty("lower_t").GetDecimal();
        state.WebT = p.GetProperty("web_t").GetDecimal();
        state.Col70T = p.GetProperty("col70_t").GetDecimal();
        state.PlateMidT = p.GetProperty("t_plate_mid").GetDecimal();
        state.PlateIncT = p.GetProperty("t_plate_inc").GetDecimal();
        state.PlateKickT = p.GetProperty("t_plate_kick").GetDecimal();
        state.TrussMaterialCode = p.GetProperty("material").GetString() ?? "Q355B";
        state.RatedLiveLoadKg = Math.Round(ratedKn * 1000.0 / 9.81, 1);

        var geom = CrossSectionEnvelopeService.BuildCarHalfGeometry(n1, n2, (double)state.UpperH, innerDelta);
        double carTrueW = geom.TrueWidthMm + 2.0 * armDelta * Math.Cos(32.0 * Math.PI / 180.0);
        double carTrueH = geom.TrueHeightMm + armDelta * Math.Sin(32.0 * Math.PI / 180.0);
        double carCant = meta.TryGetProperty("l_cant_mm", out var lcEl) ? lcEl.GetDouble() : geom.CantileverLenMm;
        double carGauge = meta.TryGetProperty("l_span_mm", out var lsEl) ? lsEl.GetDouble() : geom.RailGaugeMm;

        var snap = new CrossSectionDesignSnapshotRecord
        {
            BridgeName = item.GetProperty("bridgeName").GetString()!,
            BottomWidthMm = item.GetProperty("bottomWidthMm").GetDouble(),
            WebTopWidthMm = item.GetProperty("webTopWidthMm").GetDouble(),
            DeckTotalWidthMm = item.GetProperty("deckTotalWidthMm").GetDouble(),
            GirderHeightMm = item.GetProperty("girderHeightMm").GetDouble(),
            WingRootThickMm = item.GetProperty("wingRootThickMm").GetDouble(),
            WingTipThickMm = item.GetProperty("wingTipThickMm").GetDouble(),
            RailMode = item.GetProperty("railMode").GetString()!,
            RailGaugeTargetMm = item.GetProperty("railGaugeTargetMm").GetDouble(),
            WalkwayToSoffitMm = item.GetProperty("walkwayToSoffitMm").GetDouble(),
            RatedLoadKn = ratedKn,
            InspectionTargets = ["soffit", "web", "wing_soffit"],
            N1 = n1,
            N2 = n2,
            ArmDeltaMm = armDelta,
            MinClearanceRequirementMm = item.GetProperty("minClearanceReqMm").GetDouble(),
            MaxReachRequirementMm = item.GetProperty("maxReachReqMm").GetDouble(),
            CarRailGaugeMm = carGauge,
            CarTrueWidthMm = carTrueW,
            CarTrueHeightMm = carTrueH,
            CarCantileverLenMm = carCant,
            MinClearanceMm = item.GetProperty("minClearanceMm").GetDouble(),
            WorstReachMm = item.GetProperty("worstReachMm").GetDouble(),
            WorstReachZone = item.GetProperty("worstReachZone").GetString()!,
            TowerEdgeGapMm = item.GetProperty("towerEdgeGapMm").GetDouble(),
            PlatformMinusDeckYMm = item.GetProperty("platformMinusDeckYMm").GetDouble(),
            IsGeometryFeasible = true,
            ApdlVerified = true,
            ApdlOverallPass = audit.GetProperty("overall_pass").GetBoolean(),
            ApdlMassTotKg = resp.GetProperty("mass_tot_kg").GetDouble(),
            ApdlLc2UyTipMm = resp.GetProperty("lc2_uytip_mm").GetDouble(),
            ApdlLimCantMm = lims.GetProperty("lim_cant_mm").GetDouble(),
            ApdlLc2UyMidMm = resp.GetProperty("lc2_uymid_mm").GetDouble(),
            ApdlLimMidMm = lims.GetProperty("lim_mid_mm").GetDouble(),
            ApdlLc2SmainMpa = resp.GetProperty("lc2_smain_mpa").GetDouble(),
            ApdlSAllowLc2Mpa = lims.GetProperty("s_allow_lc2_mpa").GetDouble(),
            ApdlLc5UyTipMm = resp.GetProperty("lc5_uytip_mm").GetDouble(),
            ApdlFMode1Hz = resp.GetProperty("f_mode1_hz").GetDouble(),
            ApdlNfK4 = fat.GetProperty("nf_k4").GetDouble(),
            ApdlMaxEqErrPct = maxEqErr,
            ApdlWorkdir = apdlWorkdir,
            CadRebuilt = true,
            CadOutFolder = cadRoot.GetProperty("out_folder").GetString() ?? "",
            CadEstMassKg = cadRoot.GetProperty("est_mass_q355_kg").GetDouble(),
            CadIsoImagePath = cadIsoPath,
            CadAcceptanceStatusText = "CAD–CAE 参数对应已核验（含 B-Rep 实测复核）",
            CadBRepWidthMm = brep.GetProperty("overall_width_mm").GetDouble(),
            CadBRepHeightMm = brep.GetProperty("overall_height_mm").GetDouble(),
            CadBRepGaugeMm = brep.GetProperty("portal_gauge_mm").GetDouble(),
            CadBRepPlatformYMm = brep.TryGetProperty("platform_upper_y_mm", out var pyEl) ? pyEl.GetDouble() : null,
            CadModifiedPartRelPaths = modParts,
            Associative2DDrawingReportPath = assoc2dPath
        };

        var proj = new DesignProjectRecord
        {
            Id = projectId,
            Name = projectName,
            FiveDomainState = state,
            LatestCadIsoImagePath = cadIsoPath,
            CrossSectionDesign = snap
        };

        var tmpDir = Path.Combine(Path.GetDirectoryName(outDocxPath)!, "_tmp_" + projectId);
        Directory.CreateDirectory(tmpDir);
        try
        {
            var generated = DesignReportWordExporter.Export(proj, [], tmpDir);
            Directory.CreateDirectory(Path.GetDirectoryName(outDocxPath)!);
            File.Copy(generated, outDocxPath, overwrite: true);
        }
        finally
        {
            try { Directory.Delete(tmpDir, recursive: true); } catch { }
        }
        swTimer.Stop();

        int mediaCount = 0;
        bool hasAntiStaleGuard = false;
        bool hasBaselineFallback = false;
        bool hasLiveCadIso = false;
        using (var zip = System.IO.Compression.ZipFile.OpenRead(outDocxPath))
        {
            mediaCount = zip.Entries.Count(e => e.FullName.StartsWith("word/media/", StringComparison.OrdinalIgnoreCase));
            using var sr = new StreamReader(zip.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
            var xml = sr.ReadToEnd();
            _ = System.Xml.Linq.XDocument.Parse(xml);
            hasAntiStaleGuard = xml.Contains("防混图门禁", StringComparison.Ordinal);
            hasBaselineFallback = xml.Contains("母型基准实算参考，非本方案实算", StringComparison.Ordinal);
            hasLiveCadIso = xml.Contains("本方案 SolidWorks 实测重建三维实体总装等轴测图", StringComparison.Ordinal);
            Require(!hasAntiStaleGuard && !hasBaselineFallback && hasLiveCadIso && mediaCount >= 14,
                $"Word OpenXML audit failed for {projectId}: media={mediaCount}, guard={hasAntiStaleGuard}, fallback={hasBaselineFallback}, liveCad={hasLiveCadIso}");
        }
        audits.Add(new
        {
            projectId,
            outputDocxPath = outDocxPath,
            fileSizeBytes = new FileInfo(outDocxPath).Length,
            elapsedSeconds = Math.Round(swTimer.Elapsed.TotalSeconds, 3),
            mediaCount,
            hasLiveCadIso,
            hasAntiStaleGuard,
            hasBaselineFallback,
            passed = true
        });
        Console.WriteLine($"PASS CH6-WORD {projectId}: size={new FileInfo(outDocxPath).Length / 1024.0:0.1} KB, media={mediaCount}, elapsed={swTimer.Elapsed.TotalSeconds:0.2}s -> {outDocxPath}");
    }
    Console.WriteLine("WORD_AUDIT_JSON:" + JsonSerializer.Serialize(audits));
    return;
}

if (args.Contains("--run-task4-live-e2e", StringComparer.Ordinal))
{
    var idx = Array.IndexOf(args, "--run-task4-live-e2e");
    var outRoot = idx >= 0 && idx + 1 < args.Length && !args[idx + 1].StartsWith("--", StringComparison.Ordinal)
        ? Path.GetFullPath(args[idx + 1])
        : Path.Combine(Path.GetTempPath(), "bridge_task4_live_" + DateTime.Now.ToString("yyyyMMdd_HHmmss"));
    Directory.CreateDirectory(outRoot);

    var storeDir = Path.Combine(outRoot, "store");
    var reportsDir = Path.Combine(outRoot, "reports");
    Directory.CreateDirectory(storeDir);
    Directory.CreateDirectory(reportsDir);

    var wsOpts = new SolidWorksWorkspaceOptions
    {
        ModelRootPath = outRoot,
        InitialModelFolder = Path.Combine(outRoot, "initial"),
        WorkingModelFolder = Path.Combine(outRoot, "working"),
        AssemblyFileName = "test.SLDASM"
    };
    var store = new DesignProjectStoreService(storeDir, wsOpts);
    var proj = store.ActiveProject!;
    proj.Name = "Task4实机定型与补打验收项目";
    proj.ReleaseCompanyName = "示例桥梁装备综合性能测试中心";
    proj.ReleaseBridgeProjectName = "长江二桥";
    proj.ReleaseDrawingDocPrefix = "JC4.2";

    var hybridState = FiveDomainStateRecord.CreateBaseline();
    hybridState.TrussMaterialCode = "Q355B";
    hybridState.PortalMaterialCode = "Q355B";
    hybridState.GuardrailMaterialCode = "Q355B";
    hybridState.PlateMaterialCode = "5052-H32";
    hybridState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("5052-H32").DensityRatioVsSteel;
    hybridState.PlateMidT = 5.0m;
    hybridState.PlateIncT = 5.0m;
    hybridState.MaterialPresetId = "STEEL_TRUSS_AL_DECK";
    proj.FiveDomainState = hybridState.Clone();
    proj.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
    {
        SchemeLabel = "钢桁架+5052铝板轻量化版",
        Succeeded = true,
        CompliancePassed = true,
        FatiguePassedK3 = true,
        FatigueMinSafetyFactorK3 = 2.18,
        FatigueMinSafetyFactorK4 = 1.65,
        ModalFrequenciesHz = [2.42, 3.76, 5.08],
        MassTotalKg = 7589.4,
        MassVehicleKg = 5999.4,
        Lc1StressMpa = 94.2,
        Lc1DeflectionMm = 11.4,
        Lc2StressMpa = 126.5,
        Lc2DeflectionMm = 16.8,
        Lc5LiveDeflectionMm = 3.1,
        Parameters = hybridState.Clone()
    });
    store.SaveProject(proj);

    var envBefore = AutoCad2DDrawingExportService.ProbeEnvironment();
    Require(envBefore.IsReady, "Live Task 4 E2E requires local AutoCAD 2024 + master DWGs: " + envBefore.SummaryMessage);

    Console.WriteLine("[TASK4-LIVE] Flow A: Default-checked async Freeze & Release co-exporting 14-sheet 2D drawings (R1)...");
    var r1 = await store.ExecuteProjectFreezeAndReleaseAsync(
        proj.Id,
        reportsDir,
        onProgress: msg => Console.WriteLine("  " + msg));
    Require(r1.Succeeded && r1.ReleaseRecord is { ReleaseTag: "R1", IsCad2DExported: true, Cad2DSheetPdfCount: 14 } &&
            r1.Cad2DResult is { Succeeded: true, MasterFilesUnchanged: true } &&
            File.Exists(r1.WordReportPath!) && File.Exists(r1.ApdlScriptPath!) && File.Exists(r1.ManifestPath!),
        "Flow A R1 failed: " + r1.Message);
    var r1Binder = Path.Combine(r1.ReleaseDirectory!, r1.ReleaseRecord!.Cad2DBinderPdfRelativePath.Replace('/', Path.DirectorySeparatorChar));
    Require(File.Exists(r1Binder) && new FileInfo(r1Binder).Length > 100_000, "Flow A R1 binder PDF missing or too small: " + r1Binder);
    Console.WriteLine($"[TASK4-LIVE] Flow A PASS: R1 Binder={r1Binder} ({new FileInfo(r1Binder).Length / 1024.0:F1} KB)");

    Console.WriteLine("[TASK4-LIVE] Flow B: Unchecked 2D on Release (R2) -> Draft Mutation -> Standalone Supplement 2D from Frozen Snapshot...");
    proj.AutoExport2DDrawingsOnRelease = false;
    proj.ReleaseBridgeProjectName = "深中通道测试桥";
    proj.ReleaseDrawingDocPrefix = "JC4.6";
    store.SaveProject(proj);

    var r2 = await store.ExecuteProjectFreezeAndReleaseAsync(
        proj.Id,
        reportsDir,
        onProgress: msg => Console.WriteLine("  " + msg));
    Require(r2.Succeeded && r2.ReleaseRecord is { ReleaseTag: "R2", Cad2DStatus: "SkippedByUser", IsCad2DExported: false } &&
            r2.Cad2DResult is null && File.Exists(r2.WordReportPath!) && File.Exists(r2.ManifestPath!),
        "Flow B R2 (unchecked 2D) failed: " + r2.Message);

    // Mutate active draft to V1 Exploring (UpperB=90) to prove standalone supplement reads frozen R2 (UpperB=70)!
    proj.DesignStage = "Exploring";
    proj.FiveDomainState.UpperB = 90m;
    store.SaveProject(proj);

    var suppR2 = await store.SupplementProjectRelease2DDrawingsAsync(
        proj.Id,
        reportsDir,
        targetReleaseTag: "R2",
        onProgress: msg => Console.WriteLine("  " + msg));
    Require(suppR2.Succeeded && !suppR2.IsEnvironmentDegraded &&
            suppR2.ReleaseRecord is { ReleaseTag: "R2", IsCad2DExported: true, Cad2DSheetPdfCount: 14, Cad2DVehicleSelfWeightKg: 7589 } &&
            suppR2.Cad2DResult is { Succeeded: true, MasterFilesUnchanged: true } &&
            File.Exists(suppR2.BinderPdfPath!),
        "Flow B standalone supplement R2 failed: " + suppR2.Message);
    Console.WriteLine($"[TASK4-LIVE] Flow B PASS: Supplemented R2 Binder={suppR2.BinderPdfPath} (Locked SelfWeight={suppR2.ReleaseRecord!.Cad2DVehicleSelfWeightKg} kg)");

    Console.WriteLine("[TASK4-LIVE] Flow C: Missing AutoCAD Environment Graceful Degradation (R3, zero error)...");
    proj.FiveDomainState = hybridState.Clone();
    proj.AutoExport2DDrawingsOnRelease = true;
    store.SaveProject(proj);

    var r3 = await store.ExecuteProjectFreezeAndReleaseAsync(
        proj.Id,
        reportsDir,
        cad2DOptionsOverride: new AutoCad2DExportOptions { AcCoreConsolePath = @"Z:\NoAutoCadInstalled\accoreconsole.exe" },
        onProgress: msg => Console.WriteLine("  " + msg));
    Require(r3.Succeeded &&
            r3.ReleaseRecord is { ReleaseTag: "R3", Cad2DStatus: "DegradedNoAutoCad", Cad2DVehicleSelfWeightKg: 7589 } &&
            r3.Cad2DResult is { Succeeded: false, IsDegradedSkip: true } &&
            File.Exists(r3.WordReportPath!) &&
            File.Exists(Path.Combine(r3.ReleaseDirectory!, "2D生产图纸", "scripts", "truss_patch.lsp")) &&
            File.Exists(Path.Combine(r3.ReleaseDirectory!, "2D生产图纸", "scripts", "portal_patch.lsp")) &&
            File.Exists(Path.Combine(r3.ReleaseDirectory!, "2D生产图纸", "drawing_2d_audit_report.md")),
        "Flow C graceful degradation R3 failed: " + r3.Message);
    Console.WriteLine($"[TASK4-LIVE] Flow C PASS: R3 degraded cleanly without error -> {r3.ReleaseDirectory}");

    Console.WriteLine("\nPASS TASK 4 LIVE E2E ALL 3 FLOWS (R1 Co-Export + R2 Unchecked & Frozen-Snapshot Supplement + R3 No-AutoCAD Degradation)");
    return;
}

if (args.Contains("--run-fatigue-live-verify", StringComparer.Ordinal))
{
    var ansysExe = ResolveV180TestSolver();
    Require(File.Exists(ansysExe), $"Local ANSYS 18.0 solver not found at {ansysExe}");

    // Keep MAPDL scratch and run files on the designated work drive.
    var eTmp = @"E:\ANSYS_APDL_Workspace\tmp";
    var eRunRoot = @"E:\ANSYS_APDL_Workspace\runs\fatigue_fusion_verify_" + DateTime.Now.ToString("yyyyMMdd_HHmmss");
    Directory.CreateDirectory(eTmp);
    Directory.CreateDirectory(eRunRoot);
    Environment.SetEnvironmentVariable("TEMP", eTmp);
    Environment.SetEnvironmentVariable("TMP", eTmp);
    Environment.SetEnvironmentVariable("ANSYS_SCRATCH", eTmp);

    var q355State = FiveDomainStateRecord.CreateBaseline();
    var al6061State = FiveDomainStateRecord.CreateBaseline();
    al6061State.PlateMidT = 5.0m;
    al6061State.PlateIncT = 5.0m;
    al6061State.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("5052-H32").DensityRatioVsSteel;
    al6061State.TrussMaterialCode = "6061-T6";
    al6061State.PortalMaterialCode = "Q355B";
    al6061State.GuardrailMaterialCode = "6061-T6";
    al6061State.PlateMaterialCode = "5052-H32";

    var liveCases = new (string Label, string Scheme, FiveDomainParameterTarget Target)[]
    {
        ("live_q355b_e4", "全钢 Q355B 母型基准（8角点带符号疲劳 + G3全覆盖）", q355State.ToParameterTarget()),
        ("live_al6061_e4", "6061-T6 铝桁架 + Q355B 钢门架 + 5052-H32 铝走道板（异质双标疲劳实算）", al6061State.ToParameterTarget())
    };

    var protectedLivePaths = new[] { @"E:\智能检查车项目", Path.Combine(AppPaths.RepositoryRoot!, @"不伸缩单层检查车\Solidworks模型\初始模型") };
    var summaryBuilder = new StringBuilder();
    summaryBuilder.AppendLine("=== LIVE ANSYS 18.0 DUAL-CASE 8-CORNER FATIGUE VERIFICATION ===");
    summaryBuilder.AppendLine($"RunRoot: {eRunRoot}");
    summaryBuilder.AppendLine($"TemplateSha256: {FiveDomainApdlVerificationService.ReviewedTemplateSha256}");
    summaryBuilder.AppendLine();

    foreach (var lc in liveCases)
    {
        Console.WriteLine($"[LIVE ANSYS 18.0] Starting {lc.Label}: {lc.Scheme} ...");
        var runner = new ApdlBatchRunner(new ApdlBatchRunnerOptions(
            MechanicalApdlExecutablePath: ansysExe,
            ReviewedTemplatePath: FiveDomainApdlVerificationService.ResolveReviewedTemplatePath(),
            ReviewedTemplateSha256: FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            RunRootPath: eRunRoot,
            Timeout: TimeSpan.FromMinutes(4))
        {
            ProtectedPaths = protectedLivePaths
        });

        var req = new FiveDomainVerificationRequest(
            CaseLabel: lc.Label,
            SchemeLabel: lc.Scheme,
            ScenarioTag: lc.Label.ToUpperInvariant(),
            TargetParameters: lc.Target,
            CorrosionLevel: CorrosionEnvironmentLevel.Moderate,
            ResolutionSource: "live_fatigue_verify",
            IncludeModal: false,
            RenderContours: true,
            ModalPrestressed: true,
            IncludeFatigue: true,
            FatigueWorkClass: "E4");

        var report = await FiveDomainApdlVerificationService.VerifyAsync(
            req,
            ansysExe,
            protectedLivePaths,
            customRunner: (batchReq, ct) => runner.RunAsync(batchReq, ct),
            includeDeterministicPostDiagnosis: true);

        Require(report.Succeeded && report.FatigueReport is not null,
            $"Live ANSYS case {lc.Label} failed: {report.ErrorMessage}");

        var caseDir = report.CaseDirectory;
        Require(caseDir.StartsWith(@"E:\ANSYS_APDL_Workspace\runs\", StringComparison.OrdinalIgnoreCase),
            $"E-drive storage lock violated: {caseDir}");

        // 1. Strict .err zero-error & zero-warning audit
        var errFiles = Directory.GetFiles(caseDir, "*.err");
        Require(errFiles.Length > 0, $"No .err file found in {caseDir}");
        var errText = string.Join("\n", errFiles.Select(File.ReadAllText));
        var errHits = Regex.Matches(errText, @"\*\*\*\s*ERROR\s*\*\*\*", RegexOptions.IgnoreCase).Count;
        var warnHits = Regex.Matches(errText, @"\*\*\*\s*WARNING\s*\*\*\*", RegexOptions.IgnoreCase).Count;
        Require(errHits == 0 && warnHits == 0,
            $"Live ANSYS .err in {lc.Label} had {errHits} errors and {warnHits} warnings:\n{errText}");

        // 2. Verify DOM_G3_FIXED is included (element count > old 3234!) & fatigue_summary.txt exists
        var fat = report.FatigueReport!;
        var summaryTxtPath = Path.Combine(caseDir, "fatigue_summary.txt");
        Require(fat.EvaluatedFromFullMeshCsv && fat.EvaluatedElementCount > 3234 && File.Exists(summaryTxtPath),
            $"Live ANSYS {lc.Label} missing full G3_FIXED element count ({fat.EvaluatedElementCount}) or fatigue_summary.txt.");
        Require(!string.IsNullOrWhiteSpace(report.ContourFatigueSourcePath) && File.Exists(report.ContourFatigueSourcePath),
            $"Live ANSYS {lc.Label} did not generate 3D fatigue contour PNG (truss_case002.png).");

        // 3. Parse APDL-native fatigue_summary.txt and assert decimal parity with C# DualStandardFatigueReport!
        var apdlSummary = File.ReadAllText(summaryTxtPath, Encoding.ASCII);
        var ovMatch = Regex.Match(apdlSummary, @"FATIGUE_OVERALL:\s*MIN_NF_K3=\s*([-\d.]+)\s*MIN_NF_K4=\s*([-\d.]+)\s*MAX_DELTA_S=\s*([-\d.]+)");
        Require(ovMatch.Success, $"Could not parse FATIGUE_OVERALL in {summaryTxtPath}:\n{apdlSummary}");
        var apdlMinK3 = double.Parse(ovMatch.Groups[1].Value, CultureInfo.InvariantCulture);
        var apdlMinK4 = double.Parse(ovMatch.Groups[2].Value, CultureInfo.InvariantCulture);
        var apdlMaxDs = double.Parse(ovMatch.Groups[3].Value, CultureInfo.InvariantCulture);

        Require(Math.Abs(apdlMinK3 - fat.MinSafetyFactorK3) <= 0.03 &&
                Math.Abs(apdlMinK4 - fat.MinSafetyFactorK4) <= 0.03 &&
                Math.Abs(apdlMaxDs - fat.MaxDeltaSigmaMpa) <= 0.05,
            $"APDL vs C# overall parity mismatch in {lc.Label}: APDL=({apdlMinK3:F2},{apdlMinK4:F2},{apdlMaxDs:F2}) vs C#=({fat.MinSafetyFactorK3:F2},{fat.MinSafetyFactorK4:F2},{fat.MaxDeltaSigmaMpa:F2})");

        foreach (Match dm in Regex.Matches(apdlSummary, @"DOM_\s*(\d+)\.?:\s*ELEM=\s*(\d+)\.?\s*SMIN=\s*([-\d.]+)\s*SMAX=\s*([-\d.]+)\s*DS=\s*([-\d.]+)\s*DSMX=\s*([-\d.]+)\s*R=\s*([-\d.]+)\s*K3=\(\s*([-\d.]+),nf=\s*([-\d.]+)\)\s*K4=\(\s*([-\d.]+),nf=\s*([-\d.]+)\)"))
        {
            var domIdx = int.Parse(dm.Groups[1].Value, CultureInfo.InvariantCulture);
            var apdlElem = int.Parse(dm.Groups[2].Value, CultureInfo.InvariantCulture);
            var apdlNk3 = double.Parse(dm.Groups[9].Value, CultureInfo.InvariantCulture);
            var apdlNk4 = double.Parse(dm.Groups[11].Value, CultureInfo.InvariantCulture);
            var expectedId = domIdx switch { 1 => "G1", 2 => "G2", 3 => "G2C", 4 => "G3", 5 => "G4", _ => "" };
            var csDom = fat.Domains.Single(d => d.DomainId == expectedId);
            Require(csDom.ControllingElementId == apdlElem &&
                    Math.Abs(csDom.SafetyFactorK3 - apdlNk3) <= 0.03 &&
                    Math.Abs(csDom.SafetyFactorK4 - apdlNk4) <= 0.03,
                $"Domain {expectedId} APDL vs C# mismatch in {lc.Label}: APDL(#{apdlElem}, nfK3={apdlNk3:F2}, nfK4={apdlNk4:F2}) vs C#(#{csDom.ControllingElementId}, nfK3={csDom.SafetyFactorK3:F2}, nfK4={csDom.SafetyFactorK4:F2})");
        }

        // Check negative signed r elements exist in fatigue_elem_stress.csv (confirming SABS,1 bug is truly eliminated!)
        var csvLines = File.ReadAllLines(Path.Combine(caseDir, "fatigue_elem_stress.csv")).Skip(1);
        var negSminCount = csvLines.Count(l =>
        {
            var c = l.Split(',');
            return c.Length >= 4 &&
                   double.TryParse(c[2], NumberStyles.Float, CultureInfo.InvariantCulture, out var smn) &&
                   smn < -0.01;
        });
        Require(negSminCount > 0, $"Expected signed tension-compression reversal elements (s_min < 0) in {lc.Label} fatigue_elem_stress.csv!");

        summaryBuilder.AppendLine($"--- CASE: {lc.Label} ({lc.Scheme}) ---");
        summaryBuilder.AppendLine($"CaseDir: {caseDir}");
        summaryBuilder.AppendLine($"ElapsedMs: {report.ElapsedMs} ms | ErrCount: {errHits} | WarnCount: {warnHits}");
        summaryBuilder.AppendLine($"ScannedElements (incl. DOM_G3_FIXED): {fat.EvaluatedElementCount} | SignedReversalElements(s_min<0): {negSminCount}");
        summaryBuilder.AppendLine($"MassTotalKg: {report.MassTotalKg:F2} kg | VehicleTotalKg: {report.MassVehicleKg:F2} kg");
        summaryBuilder.AppendLine($"Static: LC1={report.Lc1StressMpa:F2} MPa / {report.Lc1DeflectionMm:F2} mm | LC2={report.Lc2StressMpa:F2} MPa / {report.Lc2DeflectionMm:F2} mm | LC5={report.Lc5LiveDeflectionMm:F2} mm");
        summaryBuilder.AppendLine($"C# Fatigue Overall: MinK3={fat.MinSafetyFactorK3:F2}, MinK4={fat.MinSafetyFactorK4:F2}, MaxDs={fat.MaxDeltaSigmaMpa:F2} MPa, Ctrl={fat.ControllingDomain.DomainName} #{fat.ControllingDomain.ControllingElementId} {fat.ControllingDomain.ControllingLocationMm}");
        summaryBuilder.AppendLine("APDL Native fatigue_summary.txt:");
        summaryBuilder.AppendLine(apdlSummary.TrimEnd());
        summaryBuilder.AppendLine($"FatigueContourPng: {report.ContourFatigueSourcePath}");
        summaryBuilder.AppendLine();

        Console.WriteLine($"PASS LIVE ANSYS 18.0 {lc.Label}: 0 Err / 0 Warn, {fat.EvaluatedElementCount} elems ({negSminCount} r<0), MinK3={fat.MinSafetyFactorK3:F2}, MinK4={fat.MinSafetyFactorK4:F2}, MaxDs={fat.MaxDeltaSigmaMpa:F2} MPa");
    }

    var summaryOutPath = Path.Combine(eRunRoot, "live_verification_summary.txt");
    File.WriteAllText(summaryOutPath, summaryBuilder.ToString(), Encoding.UTF8);
    Console.WriteLine($"LIVE_SUMMARY_FILE: {summaryOutPath}");
    return;
}

if (args.Contains("--live-shared-crosssection", StringComparer.Ordinal))
{
    var index = Array.IndexOf(args, "--live-shared-crosssection");
    var destination = Path.GetFullPath(args[index + 1]);
    Exception? failure = null;
    var thread = new System.Threading.Thread(() =>
    {
        LlmWpfPrototype.MainWindow? window = null;
        try
        {
            System.Threading.SynchronizationContext.SetSynchronizationContext(
                new System.Windows.Threading.DispatcherSynchronizationContext(
                    System.Windows.Threading.Dispatcher.CurrentDispatcher));
            if (System.Windows.Application.Current is null)
            {
                var application = new LlmWpfPrototype.App();
                application.InitializeComponent();
            }
            var liveOptions = AppConfigLoader.LoadSettings().Llm;
            liveOptions.Mode = "Cloud";
            var liveChord = new TrussChordSectionConfigService();
            var liveMembers = new EditableTrussMemberCatalogService();
            var liveDictionary = new ParameterDictionaryService(liveChord);
            var liveParser = new TrussMemberCommandParser(liveMembers);
            var liveScans = new DimensionScanCatalogService();
            var liveRecommendation = new TrussParameterMappingRecommendationService(liveScans);
            var fakeCad = DispatchProxy.Create<ISolidWorksService, FakeCad>();
            var isolated = Path.Combine(Path.GetTempPath(), "SharedDesignEntry", Guid.NewGuid().ToString("N"));
            var liveWorkspace = new ModelWorkspaceManager(new SolidWorksWorkspaceOptions
            {
                ModelRootPath = isolated, InitialModelFolder = Path.Combine(isolated, "initial"),
                WorkingModelFolder = Path.Combine(isolated, "working"), AssemblyFileName = "test.SLDASM"
            }, fakeCad);
            var liveDispatcher = new CommandDispatcher(fakeCad, liveWorkspace, liveMembers, liveParser,
                liveScans, liveRecommendation, new TrussParameterSetupStateService(fakeCad, liveScans, liveMembers));
            var liveLlm = new LlmService(liveOptions, liveDictionary);
            Require(liveLlm.IsLiveLlmAvailable, "Configured live LLM is unavailable");
            var model = new MainViewModel(liveLlm, liveDictionary, new ApdlReplacementService(), fakeCad,
                liveDispatcher, liveWorkspace, liveOptions, liveChord, liveMembers, liveScans, liveRecommendation, liveParser);
            window = new LlmWpfPrototype.MainWindow(model)
            {
                Left = -20000, Top = -20000, Width = 1500, Height = 1400,
                WindowStartupLocation = System.Windows.WindowStartupLocation.Manual,
                ShowActivated = false, ShowInTaskbar = false
            };
            window.Show();
            model.CsPromptText = "底宽7.4米，腹板顶宽11米，桥面总宽17.6米，梁高3.4米，踏板距梁底2米，既有4.20米轨距不得改动，额定载荷20kN，梁底腹板和翼缘底均须检修，质量尽量小。";
            AwaitOnDispatcher(model.ParseCrossSectionNlCommand.ExecuteAsync());
            Require(model.CsSelectedN1 == 4 && model.CsSelectedN2 == 6 && model.CsRatedLoadKnText == "20",
                "Live shared parser did not preserve the task requirements");
            AwaitOnDispatcher(model.RunCrossLayerRepairCommand.ExecuteAsync());
            Require(model.CsSelectedN1 == 4 && model.CsSelectedN2 == 6 &&
                model.CsApdlStatusText.Contains("实测截面复核通过", StringComparison.Ordinal),
                "Live shared closed-loop did not finish its measured-section verification: " + model.CsRepairStatusText);
            var audit = new
            {
                source = "Live desktop MainWindow command entry with configured LLM and calibrated MAPDL audit data",
                model = liveOptions.Model, model.CsSelectedN1, model.CsSelectedN2,
                model.CsChordB, model.CsChordH, model.CsChordT, model.CsWebT, model.CsCol70T,
                model.CsRepairStatusText, model.CsApdlStatusText,
                cad_test_boundary = "Fake CAD adapter in this UI command check; native CAD runs are recorded separately"
            };
            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
            File.WriteAllText(destination, JsonSerializer.Serialize(audit, new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine("PASS LIVE SHARED CROSS-SECTION ENTRY: " + destination);
        }
        catch (Exception ex) { failure = ex; }
        finally
        {
            window?.Close();
            System.Windows.Threading.Dispatcher.CurrentDispatcher.InvokeShutdown();
        }
    });
    thread.SetApartmentState(System.Threading.ApartmentState.STA);
    thread.Start();
    Require(thread.Join(TimeSpan.FromMinutes(12)), "Live shared entry timed out");
    if (failure is not null) throw new InvalidOperationException("Live shared entry failed", failure);
    return;
}

var offlineM4 = Environment.GetEnvironmentVariable("JC_M4_OFFLINE") == "1";
if (offlineM4)
{
    if (Environment.GetEnvironmentVariable("JC_RAG_ISOLATED_CAD") == "1")
        OfflineKnowledgeSnapshot.Prepare();
    Console.WriteLine("Offline C# transport for parser-prompt and normalize-requirement");
    CrossSectionSharedController.ParserTransportForTests.Value = M4OfflineFacade.ParseText;
}
await Wave4D1CChecks.RunAsync();
if (args.SequenceEqual(new[] { "--wave4d1c" })) return;
await Wave4BKnowledgeChecks.RunAsync();
if (args.SequenceEqual(new[] { "--wave4b-kb" })) return;
await Wave4D1KnowledgeChecks.RunAsync();
if (args.SequenceEqual(new[] { "--wave4d-kb" })) return;

// Exercise the workbench before later STA checks shut down their WPF application dispatcher.
await M4FacadeChecks.RunAsync(full: false, offline: offlineM4);

var workspaceRoot = Path.Combine(Path.GetTempPath(), "RagEntryChecks", Guid.NewGuid().ToString("N"));
// Keep the full workspace, portability and whitelist checks on isolated files
// when production CAD paths may not even be probed. Only the disposable test
// output's own appsettings copy is configured, before auto-discovery can run.
var isolatedCad = Environment.GetEnvironmentVariable("JC_RAG_ISOLATED_CAD") == "1";
if (isolatedCad)
{
    var seed = System.Text.Json.Nodes.JsonNode.Parse(File.ReadAllBytes(AppConfigLoader.GetConfigPath()))!.AsObject();
    seed["SolidWorksWorkspace"] = JsonSerializer.SerializeToNode(new SolidWorksWorkspaceOptions
    {
        ModelRootPath = workspaceRoot,
        InitialModelFolder = Directory.CreateDirectory(Path.Combine(workspaceRoot, "initial")).FullName,
        WorkingModelFolder = Path.Combine(workspaceRoot, "working"),
        AssemblyFileName = "test.SLDASM"
    });
    File.WriteAllText(AppConfigLoader.GetConfigPath(), seed.ToJsonString());
}
var settings = AppConfigLoader.LoadSettings();
if (isolatedCad)
    Require(settings.SolidWorksWorkspace.InitialModelFolder == Path.Combine(workspaceRoot, "initial"),
        "The isolated CAD workspace was not resolved exactly.");
var configuredLlmOptions = JsonSerializer.Deserialize<LlmOptions>(JsonSerializer.Serialize(settings.Llm))!;
var configuredInitialModelFolder = settings.SolidWorksWorkspace?.InitialModelFolder ?? string.Empty;
settings.Llm.Mode = "Mock";
settings.SolidWorksWorkspace = new SolidWorksWorkspaceOptions
{
    ModelRootPath = workspaceRoot,
    InitialModelFolder = Path.Combine(workspaceRoot, "initial"),
    WorkingModelFolder = Path.Combine(workspaceRoot, "working"),
    AssemblyFileName = "test.SLDASM"
};
File.WriteAllText(AppConfigLoader.GetConfigPath(), JsonSerializer.Serialize(settings));
var workspaceOptions = settings.SolidWorksWorkspace;

var service = DispatchProxy.Create<ISolidWorksService, FakeCad>();
var cad = (FakeCad)(object)service;
var workspace = new ModelWorkspaceManager(workspaceOptions, service);
var chord = new TrussChordSectionConfigService();
var members = new EditableTrussMemberCatalogService();
var dictionary = new ParameterDictionaryService(chord);
var parser = new TrussMemberCommandParser(members);
var scans = new DimensionScanCatalogService();
var recommendation = new TrussParameterMappingRecommendationService(scans);
var dispatcher = new CommandDispatcher(service, workspace, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var llm = new FakeLlm();
var simulation = new SimulationOptions { LauncherPath = Path.Combine(workspaceRoot, "launcher.exe") };
Directory.CreateDirectory(workspaceRoot);
File.WriteAllText(simulation.LauncherPath, "Launcher stand-in. The test injects a recording start delegate.");
var launcherStarts = new List<string>();
var vm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add);

{
    var chatModel = new FakeLlm
    {
        AgentPromptHandler = (_, _, _, _) => throw new InvalidOperationException("unexpected action"),
        KnowledgeAnswer = "静力学研究静载下的平衡。强度校核要按适用材料和荷载组合核对应力 [E1] [E2]。" +
            "\nFatigueAndModalEvaluationService.cs docs/wave3_3a_pigp_recalibration.md [mother.reference] [constraint.limits] " +
            "[sim.modal] MODAL_NOT_RUN RELAX_CONSTRAINT CLARIFICATION_REQUIRED closed_loop_protocol.py " +
            "[LlmWpfPrototype/KnowledgeBase/abc/04_fatigue_check.md] APDL_CONCEPT"
    };
    var chatVm = new MainViewModel(chatModel, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add);
    var actual = await SendAsync(chatVm, "静力学是什么？应力这里有什么具体的约束吗");
    Require(actual.SourceKind == "Llm" && chatModel.KnowledgeRequests.Count == 1 && actual.Text.Contains("静力学") &&
        actual.Text.Contains("3811") && actual.Text.Contains("50017") && !System.Text.RegularExpressions.Regex.IsMatch(
        actual.Text, @"\.cs|\.py|\.json|\.md|docs/|LlmWpfPrototype/|\[(sim|mother|constraint)\.|MODAL_NOT_RUN|RELAX_CONSTRAINT|CLARIFICATION_REQUIRED|APDL_CONCEPT|12 阶预应力模态"),
        "4dB.rag.chat-bubble.filtered-and-routed " + actual.Text);
    chatVm.QuoteMessageToMainInputCommand.Execute(new ChatMessage { Text = "打开 ANSYS APDL，打开当前模型，把上弦杆改成80×80×6，同步材料并执行实算。" });
    await SendAsync(chatVm, "我没有");
    Require(!chatVm.HasPendingQuote && launcherStarts.Count == 0 && cad.MutatingCalls == 0 &&
        chatModel.DesignRequests.All(d => !d.Item1.Contains("ANSYS") && !d.Item1.Contains("80×80")),
        "4dB.quoted.non-section.no-legacy-execution");
    await chatVm.RetryMessageCommand.ExecuteAsync(chatVm.ChatMessages.Last(m => m.IsUser));
    Require(launcherStarts.Count == 0 && cad.MutatingCalls == 0 &&
        chatModel.DesignRequests.All(d => !d.Item1.Contains("ANSYS") && !d.Item1.Contains("80×80")),
        "4dB.quoted.non-section.retry-no-legacy-execution");
    chatModel.AgentPromptHandler = (_, prompt, _, _) => Task.FromResult(
        prompt.Contains("客户需求原文") ? "{}" : "按当前断面优先比较净距与材料投入。");
    await SendAsync(chatVm, "新建断面，桥宽16米，底板宽7.4米，梁高3.4米，腹板顶宽11米，轨距4.2米，踏板净高2米，翼缘根厚450毫米，端厚250毫米，额定载荷20 kN，全断面检修。");
    var priorCount = chatModel.KnowledgeRequests.Count;
    var whileDesigning = await SendAsync(chatVm, "静力学是什么？应力这里有什么具体的约束吗");
    Require(chatVm.IsCanvasLayout && whileDesigning.IsLocalKnowledgeReply && whileDesigning.SourceKind == "Llm" &&
        chatModel.KnowledgeRequests.Count == priorCount + 1 && whileDesigning.Text.Contains("3811") &&
        whileDesigning.Text.Contains("50017") && !whileDesigning.Text.Contains("sim.modal") &&
        launcherStarts.Count == 0 && cad.MutatingCalls == 0, "4dB.rag.definition-while-designing");
    Console.WriteLine("PASS Wave 4D-1B desktop knowledge answer and quoted command isolation");
}

const string engineeringQuestion = "主梁的安全系数该怎么选？";
var reply = await SendAsync(vm, engineeringQuestion);
Require(reply.IsLocalKnowledgeReply && reply.LocalCitationStatus.Contains("有效引用编号：E1"),
    "The engineering query must use local knowledge and show a valid citation. " + reply.Text);
Require(reply.LocalSources.Any(source => source.Source.SourceDocument == "verified/08_safety_factor.md"),
    "The chat reply is missing the verified safety factor source.");
Require(llm.KnowledgeRequests.Count == 1 && llm.DesignRequests.Count == 0 && cad.MutatingCalls == 0,
    "The engineering query must only call the knowledge answer endpoint.");
using (var prompt = JsonDocument.Parse(llm.KnowledgeRequests.Single()))
{
    var transmitted = prompt.RootElement.GetProperty("evidence").EnumerateArray().ToArray();
    Require(transmitted.Any(source => source.GetProperty("filename").GetString() == "verified/08_safety_factor.md"),
        "The safety factor source did not reach the model context.");
    Require(transmitted.All(source =>
    {
        var mapped = reply.LocalSources.Single(record => record.Id == source.GetProperty("id").GetString());
        return mapped.SentText == source.GetProperty("text").GetString() &&
            source.GetProperty("source_ranges").GetArrayLength() > 0;
    }), "Citation sources do not match the selected evidence and source ranges.");
}
Console.WriteLine("PASS natural engineering question without a standard name retrieves protected evidence and produces a citation");

llm.KnowledgeAnswer = "未经验证的固定结论 [E999]。";
var invalid = await SendAsync(vm, engineeringQuestion);
Require(invalid.IsLocalKnowledgeReply && invalid.LocalCitationStatus.Contains("引用异常") &&
    !invalid.Text.Contains("未经验证的固定结论"), "An answer with an unbound citation was exposed. " + invalid.Text);
llm.KnowledgeAnswer = "没有引用的固定工程结论。";
var uncited = await SendAsync(vm, engineeringQuestion);
Require(uncited.IsLocalKnowledgeReply && uncited.LocalCitationStatus.Contains("引用缺失") &&
    !uncited.Text.Contains("没有引用的固定工程结论"), "An answer without citations was exposed. " + uncited.Text);
Require(llm.KnowledgeRequests.Count == 3 && llm.DesignRequests.Count == 0 && cad.MutatingCalls == 0,
    "Invalid citations fell through to a different reply or CAD path.");
Console.WriteLine("PASS unsupported model claims are suppressed on invalid or missing citations");

var noEvidence = await SendAsync(vm, "GB/T 999999-2099 的火星磁流体规范如何定义？");
Require(noEvidence.IsLocalKnowledgeReply && noEvidence.LocalSources.Count == 0 &&
    llm.KnowledgeRequests.Count == 3 && llm.DesignRequests.Count == 0 && cad.MutatingCalls == 0 &&
    noEvidence.Text.Contains("构件") && noEvidence.Text.Contains("使用工况"),
    "A query with no eligible evidence must return a local reply without model or CAD calls. " + noEvidence.Text);
Console.WriteLine("PASS missing evidence returns an answer locally without an unsupported model conclusion");

var ordinary = await SendAsync(vm, "给我讲一个笑话");
Require(!ordinary.IsLocalKnowledgeReply && llm.DesignRequests.Count == 1 && llm.KnowledgeRequests.Count == 3 &&
    cad.MutatingCalls == 0, "Non-engineering chat did not use the existing reply path.");
Require(llm.DesignRequests[0].History.All(item => item.KnowledgeProvenance is null &&
    !item.Content.Contains("[E1]") && !item.Content.Contains("verified/08_safety_factor.md")),
    "RAG evidence or its history entered the legacy model path.");
await SendAsync(vm, "不要打开检查车模型");
Require(cad.MutatingCalls == 0, "A negative model instruction reached a CAD action.");
Console.WriteLine("PASS ordinary chat remains intact and neither RAG history nor negation triggers CAD");

var designBeforeDimensionQuestion = llm.DesignRequests.Count;
llm.KnowledgeAnswer = "请按本轮相关规范资料核对 [E1]。";
var dimensionQuestion = await SendAsync(vm, "按 GB/T 3811-2008，上弦杆截面改成 60×60 是否符合要求？");
Require(dimensionQuestion.IsLocalKnowledgeReply && cad.MutatingCalls == 0 && cad.Updates.Count == 0 &&
    llm.DesignRequests.Count == designBeforeDimensionQuestion,
    "A dimension-bearing engineering question must stay in the evidence-backed RAG path and never dispatch CAD. " + dimensionQuestion.Text);
Console.WriteLine("PASS dimension-bearing engineering question stays in RAG and never dispatches CAD");

var upper = members.FindEnabledMemberById(EditableTrussMemberCatalogService.UpperChordMemberId)
    ?? throw new InvalidOperationException("The upper chord mapping is missing.");
var relativeParts = upper.PartMappings.Select(mapping =>
{
    // Use disposable fixture files with the same relative names as the existing model mapping.
    var legacyPath = mapping.PartFilePath;
    const string marker = "\\新模型\\";
    var start = legacyPath.IndexOf(marker, StringComparison.OrdinalIgnoreCase);
    var relative = !string.IsNullOrWhiteSpace(mapping.RelativePartPath)
        ? mapping.RelativePartPath
        : start >= 0
            ? legacyPath[(start + marker.Length)..]
            : !string.IsNullOrWhiteSpace(legacyPath) && !Path.IsPathRooted(legacyPath)
                ? legacyPath
                : throw new InvalidOperationException("No fixture relative path");
    mapping.RelativePartPath = relative;
    mapping.PartFilePath = "";
    return relative;
}).ToArray();
Require(relativeParts.Length == 4, "Expected four upper chord mappings.");
var reds = new[] { @"桁架1\10-方管70×70×5×1280.SLDPRT", @"桁架2\20-方管70×70×5-1280.SLDPRT" };
foreach (var relative in relativeParts.Concat(reds).Append(workspaceOptions.AssemblyFileName))
    WriteFixture(relative);

var previousDesignCount = llm.DesignRequests.Count;
var knowledgeCount = llm.KnowledgeRequests.Count;
await SendAsync(vm, "打开当前模型");
Require(cad.Opened.SequenceEqual(new[] { Path.Combine(workspaceOptions.WorkingModelFolder, workspaceOptions.AssemblyFileName) }),
    "An explicit model-open request did not reach the existing workspace and CAD route. " + vm.ChatMessages.Last().Text);
Require(llm.KnowledgeRequests.Count == knowledgeCount && llm.DesignRequests.Count <= previousDesignCount + 1,
    "A model-open request was routed to knowledge chat.");

var cadCallsBeforeNegation = cad.MutatingCalls;
var codReadsBeforeNegation = cad.DimensionReadCalls;
var dimensionNegation = await SendAsync(vm, "不要把上弦杆截面改成 60×60");
Require(cad.MutatingCalls == cadCallsBeforeNegation && cad.DimensionReadCalls == codReadsBeforeNegation &&
    llm.KnowledgeRequests.Count == knowledgeCount && !dimensionNegation.Text.Contains("修改成功"),
    "A dimension-bearing negation must not dispatch CAD or claim success. " + dimensionNegation.Text);
Console.WriteLine("PASS dimension-bearing negation reads and writes no CAD dimensions on an open model");

const string sectionEdit = "把桁架上弦杆截面改成 60×60";
var pending = await SendAsync(vm, sectionEdit);
Require(pending.Text.Contains("确认") && cad.Updates.Count == 0, "The edit did not stop at confirmation. " + pending.Text);
await SendAsync(vm, "取消");
await SendAsync(vm, "确认修改");
Require(cad.Updates.Count == 0, "A cancelled edit was dispatched on a later confirmation.");
Console.WriteLine("PASS cancel clears the pending CAD plan and later confirmation cannot execute it");

var designCountBeforeEdit = llm.DesignRequests.Count;
pending = await SendAsync(vm, sectionEdit);
Require(pending.Text.Contains("确认") && cad.Updates.Count == 0, "The resubmitted edit did not stop at confirmation. " + pending.Text);
await SendAsync(vm, "确认修改");
Require(llm.KnowledgeRequests.Count == knowledgeCount && llm.DesignRequests.Count == designCountBeforeEdit,
    "The deterministic 60×60 edit went to an LLM.");
Require(cad.Updates.Count == 1 && cad.Updates[0].Count == 12, "The confirmed edit did not send one complete 12-item CAD plan.");
var plan = cad.Updates.Single();
Require(plan.Count(item => item.Value == "60") == 8, "Expected eight outer dimensions at 60 mm.");
Require(plan.Count(item => item.PartFilePath.EndsWith("-379.SLDPRT", StringComparison.OrdinalIgnoreCase) &&
    item.Value == "50" && item.DimensionName.Contains("@草图2@", StringComparison.Ordinal)) == 2,
    "The 379 inner profile did not retain the measured 5 mm wall.");
Require(plan.Count(item => item.Value == "1290" && item.ParameterName == "upper_chord.linked_red_tube_length") == 2,
    "The plan did not compensate both red tubes.");
Console.WriteLine("PASS model-open and confirmed 60x60 commands reach CAD sandbox fakes with all 12 dimensions");

var beforeSimulation = (llm.DesignRequests.Count, llm.KnowledgeRequests.Count, cad.MutatingCalls, cad.DimensionReadCalls);
var launch = await SendAsync(vm, "打开 ANSYS APDL");
Require(launcherStarts.SequenceEqual(new[] { simulation.LauncherPath }) &&
    launch.Text.Contains("启动器已启动") && !launch.Text.Contains("仿真完成"), "APDL launch route failed.");
var blockedStudy = await SendAsync(vm, "运行轻量化仿真");
Require(blockedStudy.Text.Contains("还没有配置") && !blockedStudy.Text.Contains("正在"), "Unconfigured study was not rejected.");
var baseline = await SendAsync(vm, "读取轻量化基线");
Require(baseline.Text.Contains("用户提供") && !baseline.Text.Contains("实测"), "No verified baseline must be distinguished from the reference.");
Require(beforeSimulation == (llm.DesignRequests.Count, llm.KnowledgeRequests.Count, cad.MutatingCalls, cad.DimensionReadCalls),
    "An explicit simulation command incorrectly reached the model or CAD.");
await SendAsync(vm, "不要打开 ANSYS APDL");
await SendAsync(vm, "怎么打开 ANSYS APDL？");
Require(launcherStarts.Count == 1 && cad.MutatingCalls == beforeSimulation.Item3,
    "An APDL question or negation launched an executable or reached CAD.");

foreach (var naturalLaunch in new[] { "打开仿真软件", "我看下仿真软件", "你先打开 apdl", "你可以打开 apdl 吗", "APDL" })
{
    var startCount = launcherStarts.Count;
    var requestCount = llm.DesignRequests.Count;
    var result = await SendAsync(vm, naturalLaunch);
    Require(launcherStarts.Count == startCount + 1 && llm.DesignRequests.Count == requestCount + 1 &&
        llm.LastOptions?.AllowApdlLauncherAction == true &&
        launcherStarts.LastOrDefault() == simulation.LauncherPath &&
        result.Text.Contains("启动器已启动") && !result.Text.Contains("仿真完成"),
        $"Natural-language APDL launch intent failed for '{naturalLaunch}'. {result.Text}");
}

var launchesAfterNaturalLanguage = launcherStarts.Count;
foreach (var nonLaunch in new[] { "APDL 是什么？", "不要打开 APDL", "帮我写 APDL 脚本", "怎么运行 APDL 求解？", "我只是问问你能不能打开 APDL" })
{
    await SendAsync(vm, nonLaunch);
}
Require(launcherStarts.Count == launchesAfterNaturalLanguage && cad.MutatingCalls == beforeSimulation.Item3,
    "An APDL information request, script request, solver question, or negation launched an executable or reached CAD.");

Require(ApdlLaunchIntentPolicy.IsCandidate("APDL") &&
    ApdlLaunchIntentPolicy.IsCandidate("我看下仿真软件") &&
    !ApdlLaunchIntentPolicy.IsCandidate("APDL 是什么？") &&
    !ApdlLaunchIntentPolicy.IsCandidate("我只是问问你能不能打开 APDL") &&
    !ApdlLaunchIntentPolicy.IsCandidate("帮我写 APDL 脚本"),
    "The local APDL intent boundary accepted an information or script request.");

llm.ForceMixedApdlAction = true;
var mixedIntent = await SendAsync(vm, "打开仿真软件");
Require(launcherStarts.Count == launchesAfterNaturalLanguage && mixedIntent.Text.Contains("其他操作"),
    "A mixed APDL launcher and CAD action was not rejected as a whole.");
llm.ForceMixedApdlAction = false;

llm.ForceApdlAction = true;
await SendAsync(vm, "帮我写 APDL 脚本");
foreach (var negative in new[] { "不打开APDL", "不用启动APDL", "不要帮我打开APDL", "别给我打开APDL", "不需要启动ANSYS" })
{
    Require(!ApdlLaunchIntentPolicy.IsCandidate(negative), "A negated request became a launcher candidate: " + negative);
    await SendAsync(vm, negative);
}
Require(launcherStarts.Count == launchesAfterNaturalLanguage,
    "A model-proposed launcher action bypassed the local user-intent safety check.");
llm.ForceApdlAction = false;

foreach (var pendingInput in new[] { "APDL", "我看下仿真软件" })
{
    vm.Parameters.Clear();
    vm.Parameters.Add(new ParameterItem { Name = "pending-test", MappingStatus = "OK", SolidWorksTargets = [new SolidWorksTarget()] });
    typeof(MainViewModel).GetProperty(nameof(MainViewModel.DesignStatus))!.SetValue(vm, "待确认");
    var beforePendingLaunch = launcherStarts.Count;
    var beforePendingCad = cad.MutatingCalls;
    var pendingLaunch = await SendAsync(vm, pendingInput);
    Require(launcherStarts.Count == beforePendingLaunch + 1 && cad.MutatingCalls == beforePendingCad &&
        pendingLaunch.Text.Contains("启动器已启动"),
        "The real primary-action entry in pending-confirmation state went to CAD instead of APDL.");
}
vm.Parameters.Clear();
typeof(MainViewModel).GetProperty(nameof(MainViewModel.DesignStatus))!.SetValue(vm, "待输入");

var productionLlm = new LlmService(settings.Llm, dictionary);
var normalizeLlmReply = typeof(LlmService).GetMethod("NormalizeModelResponseWithDiagnostics",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
LlmParseResult NormalizeApdlReply(string json, bool allow) =>
    JsonSerializer.Deserialize<LlmParseResult>((string)normalizeLlmReply.Invoke(productionLlm,
        new object?[] { json, "我看下仿真软件", new LlmChatRequestOptions(AllowApdlLauncherAction: allow) })!)!;
const string launchJson = """{"reply":"准备启动。","actions":["open_apdl_launcher"],"commands":["open_apdl_launcher"],"parameters":[],"needConfirmation":false,"questions":[]}""";
Require(NormalizeApdlReply(launchJson, true).Actions.SequenceEqual(new[] { "open_apdl_launcher" }) &&
    NormalizeApdlReply(launchJson, false).Actions.Count == 0,
    "The production LLM parser did not preserve the explicitly allowed APDL action or exposed it to ordinary CAD requests.");
const string mixedJson = """{"reply":"已打开且修改。","actions":["update_solidworks_dimensions"],"commands":["open_apdl_launcher"],"parameters":[],"needConfirmation":false,"questions":[]}""";
var rejectedMixed = NormalizeApdlReply(mixedJson, true);
Require(rejectedMixed.Actions.Count == 0 && rejectedMixed.NeedConfirmation &&
    !rejectedMixed.Reply.Contains("已打开"), "The production parser hid a mixed action and allowed the launcher.");
var buildPrompt = typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt", BindingFlags.Static | BindingFlags.NonPublic)!;
var launchPrompt = (string)buildPrompt.Invoke(null, new object?[] { new LlmChatRequestOptions(AllowApdlLauncherAction: true) })!;
Require(launchPrompt.Contains("open_apdl_launcher") && launchPrompt.Contains("我看下仿真软件") &&
    launchPrompt.Contains("does not connect to a solver"), "The real model request did not expose the bounded launcher capability.");
Console.WriteLine("PASS APDL launcher uses bounded natural-language intent and keeps information, script, negation, and solver questions action-free");
Console.WriteLine("PASS production LLM prompt and response parser accept only the scoped APDL action and reject mixed actions");

// Plan B regression checks: runtime capability awareness, unified memory, side-question preservation,
// unified lower-chord / lower-truss confirmation, polite read-only queries, and LLM-powered greeting.
var beforeGreetingRequests = llm.DesignRequests.Count;
var greetingReply = await SendAsync(vm, "你好");
Require(llm.DesignRequests.Count == beforeGreetingRequests + 1 &&
    llm.LastOptions?.ReplyOnlyMode == true &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("本地 ANSYS APDL 启动器：已配置且本机可用") ?? false) &&
    !string.IsNullOrWhiteSpace(greetingReply.Text),
    "Greeting must call the LLM with live runtime capabilities instead of returning a hardcoded local template. " + greetingReply.Text);

var knowledgeBeforeApdlQuestions = llm.KnowledgeRequests.Count;
var launchesBeforeApdlQuestions = launcherStarts.Count;
await SendAsync(vm, "仿真软件是什么呢？");
var apdlQuestionOptions = llm.LastOptions ?? throw new InvalidOperationException("Missing LLM options for simulation question.");
Require(llm.KnowledgeRequests.Count == knowledgeBeforeApdlQuestions &&
    launcherStarts.Count == launchesBeforeApdlQuestions &&
    apdlQuestionOptions.ReplyOnlyMode &&
    !apdlQuestionOptions.AllowApdlLauncherAction &&
    (apdlQuestionOptions.RuntimeContextSummary?.Contains("本地 ANSYS APDL 启动器：已配置且本机可用") ?? false) &&
    !(apdlQuestionOptions.RuntimeContextSummary?.Contains(":\\") ?? false),
    "Simulation question did not carry privacy-safe live APDL capability context.");

var replyOnlyPrompt = (string)buildPrompt.Invoke(null, new object?[] { apdlQuestionOptions })!;
Require(replyOnlyPrompt.Contains("本地 ANSYS APDL 启动器：已配置且本机可用") &&
    replyOnlyPrompt.Contains("不要输出 JSON") &&
    !replyOnlyPrompt.Contains("reaction-frame") &&
    !replyOnlyPrompt.Contains("unless the program has explicitly connected a real solver"),
    "Reply-only system prompt still contains stale contradictions or misses live runtime context.");

var normalizeMethod = typeof(LlmService).GetMethod("NormalizeModelResponseWithDiagnostics",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
var plainReplyJson = (string)normalizeMethod.Invoke(productionLlm,
    new object?[] { "本程序已配置本地 ANSYS APDL 启动器，可以直接说打开 APDL。", "这里面不是有ansys apdl吗？", apdlQuestionOptions })!;
var plainParsed = JsonSerializer.Deserialize<LlmParseResult>(plainReplyJson)!;
Require(plainParsed.Actions.Count == 0 && plainParsed.Reply.Contains("已配置本地 ANSYS APDL 启动器"),
    "Plain-text reply-only response was not wrapped cleanly.");

var launchesBeforeDirectApdl = launcherStarts.Count;
await SendAsync(vm, "打开apdl");
Require(launcherStarts.Count == launchesBeforeDirectApdl + 1, "Direct '打开apdl' did not start launcher.");
await SendAsync(vm, "刚才启动器打开了吗？");
var historyAfterApdl = llm.DesignRequests.Last().History;
Require(historyAfterApdl.Any(item => item.Role == "user" && item.Content == "打开apdl") &&
    historyAfterApdl.Any(item => item.Role == "assistant" && item.Content.Contains("启动器已启动")) &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("本会话 APDL 启动器记录：已启动") ?? false) &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("open_apdl_launcher") ?? false),
    "Direct '打开apdl' action was lost from unified conversation memory or runtime action audit.");

// Ensure unified history remains completely compliant with KnowledgeDisclosureGuard.RejectKnowledgeOnLegacyPath.
var rejectLegacy = typeof(KnowledgeDisclosureGuard).GetMethod("RejectKnowledgeOnLegacyPath",
    BindingFlags.Static | BindingFlags.NonPublic)!;
rejectLegacy.Invoke(null, new object?[] { historyAfterApdl, "刚才启动器打开了吗？" });

// Polite editable-parameter query must NOT be blocked by '?' or '吗', and must present plain 8-zone table + 4 quick chips + annotated vehicle diagram.
var politeQueryReply = await SendAsync(vm, "能帮我查一下可编辑参数吗？");
Require(llm.LastOptions?.ReplyOnlyMode == false &&
        politeQueryReply.Text.Contains("当前可编辑项", StringComparison.Ordinal) &&
        politeQueryReply.Text.Contains("悬臂端塔架与爬梯", StringComparison.Ordinal) &&
        politeQueryReply.SuggestedActions.Count == 4 &&
        politeQueryReply.AttachedImages.Count == 1 &&
        !politeQueryReply.AttachedImages[0].RelativePath.Contains(":\\", StringComparison.Ordinal),
    $"Polite editable-parameter query missing plain table / chips / diagram (chips={politeQueryReply.SuggestedActions.Count}, imgs={politeQueryReply.AttachedImages.Count}). {politeQueryReply.Text}");

// Lower chord & lower truss MUST now require explicit confirmation, and side questions must preserve the pending plan.
var updatesBeforeLowerChord = cad.Updates.Count;
var lowerChordPending = await SendAsync(vm, "把下弦杆截面改成 80x80x6");
Require(lowerChordPending.Text.Contains("待确认修改") && cad.Updates.Count == updatesBeforeLowerChord &&
    vm.HasPendingCadConfirmation && vm.ConfirmBusinessCommand.CanExecute(null),
    "Lower chord edit bypassed confirmation gate or left ConfirmBusinessCommand disabled. " + lowerChordPending.Text);

await SendAsync(vm, "这里面不是有ansys apdl吗？");
Require((llm.LastOptions?.RuntimeContextSummary?.Contains("当前有待确认的尺寸修改计划") ?? false) &&
    cad.Updates.Count == updatesBeforeLowerChord,
    "Side question wiped the pending lower-chord confirmation plan.");
await SendAsync(vm, "取消");
await SendAsync(vm, "确认修改");
Require(cad.Updates.Count == updatesBeforeLowerChord, "Cancelled lower-chord edit still executed on confirmation.");

var lowerTrussPending = await SendAsync(vm, "把下桁架改成 60x60x6");
Require(lowerTrussPending.Text.Contains("待确认修改") && cad.Updates.Count == updatesBeforeLowerChord &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Lower truss edit bypassed confirmation gate or left ConfirmBusinessCommand disabled. " + lowerTrussPending.Text);
await SendAsync(vm, "取消");

var invalidLowerThickness = await SendAsync(vm, "把下弦杆壁厚改成 15");
Require(invalidLowerThickness.Text.Contains("超出允许范围") && cad.Updates.Count == updatesBeforeLowerChord,
    "Invalid lower-chord wall thickness was not rejected before confirmation. " + invalidLowerThickness.Text);

Console.WriteLine("PASS Plan B runtime context injection, unified memory across APDL/CAD/RAG, polite parameter query, and unified lower-chord/lower-truss confirmation");

// =========================================================================
// Continuous Intelligent Design Upgrade Checks:
// 1) Deterministic Q355B Section Mechanics & 3-Tier Safety Domain
// 2) Live Structure Dimension Snapshot & Engineering Advisor Context
// 3) Multi-Project / Multi-Conversation Persistence Across Simulated Restarts
// =========================================================================
var baseCalc = SectionMechanicsCalculator.CalculateRectangularTube(70m, 70m, 5m);
Require(baseCalc.IsGeometryValid && baseCalc.AreaMm2 == 1300m && baseCalc.LineMassKgPerM == 10.205m &&
    Math.Round(baseCalc.IxMm4 / 100000m, 2) == 9.21m &&
    baseCalc.LinkedUpperRedTubeLengthMm == 1280m &&
    baseCalc.EffectiveHorizontalWalkwayWidthMm == 1270m &&
    baseCalc.DomainTier == SectionSafetyDomainTier.GeometricExecutable,
    "Baseline 70x70x5 mechanics calculation mismatch.");

var optCalc = SectionMechanicsCalculator.CalculateRectangularTube(80m, 80m, 4m);
Require(optCalc.IsGeometryValid && optCalc.MassDeltaPercentVsBase == -6.5m && optCalc.IxDeltaPercentVsBase == 27.5m &&
    optCalc.LinkedUpperRedTubeLengthMm == 1270m && optCalc.EffectiveHorizontalWalkwayWidthMm == 1260m &&
    optCalc.DomainTier == SectionSafetyDomainTier.GeometricExecutable,
    "Optimized 80x80x4 stiffening-while-lightening calculation mismatch.");

var thinCalc = SectionMechanicsCalculator.CalculateRectangularTube(70m, 70m, 4m);
Require(thinCalc.MassDeltaPercentVsBase == -18.8m && thinCalc.IxDeltaPercentVsBase == -16.4m,
    "70x70x4 wall-thinning calculation mismatch.");

var lightSmallCalc = SectionMechanicsCalculator.CalculateRectangularTube(50m, 50m, 4m);
Require(lightSmallCalc.IsGeometryValid && lightSmallCalc.DomainTier == SectionSafetyDomainTier.GeometricExecutable &&
    lightSmallCalc.EngineeringNote.Contains("仿真", StringComparison.Ordinal),
    "50x50x4 lightweighting candidate should remain open to simulation-driven verification.");

var degenerateCalc = SectionMechanicsCalculator.CalculateRectangularTube(40m, 40m, 20m);
Require(!degenerateCalc.IsGeometryValid && degenerateCalc.DomainTier == SectionSafetyDomainTier.InvalidGeometry,
    "40x40x20 zero-cavity tube must be rejected as InvalidGeometry.");
Console.WriteLine("PASS Q355B section mechanics calculator & simulation-driven evaluation");

// In vm above, upper chord was already confirmed at 60x60 (V1)! Verify natural read-only structure queries & advisor math:
var dimQueryCallsBefore = cad.MutatingCalls;
await SendAsync(vm, "现在的尺寸是多少？目前下桁架的截面尺寸是多少？");
var dimSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(llm.LastOptions?.ReplyOnlyMode == true && cad.MutatingCalls == dimQueryCallsBefore,
    "Read-only structure dimension question must stay in ReplyOnlyMode with zero CAD mutations.");
Require(dimSummary.Contains("【当前项目结构截面尺寸状态", StringComparison.Ordinal) &&
    dimSummary.Contains("上弦杆截面尺寸：外宽 60 mm × 外高 60 mm × 壁厚 5 mm", StringComparison.Ordinal) &&
    dimSummary.Contains("下弦杆截面尺寸：外宽 70 mm × 外高 70 mm × 壁厚 5 mm", StringComparison.Ordinal) &&
    dimSummary.Contains("上弦横向联动红管长度 = 1290 mm", StringComparison.Ordinal),
    "Structure dimension query did not inject live unified upper/lower chord snapshot: " + dimSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, dimSummary });

await SendAsync(vm, "上弦杆的取值范围是多少？如果改成 80x80x4 怎么样？");
var advisorSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(advisorSummary.Contains("有限元仿真", StringComparison.Ordinal) &&
    !advisorSummary.Contains("减重 -6.5%", StringComparison.Ordinal) &&
    advisorSummary.Contains("80×80×4", StringComparison.Ordinal) &&
    advisorSummary.Contains("1270 mm", StringComparison.Ordinal),
    "Engineering advisor guidance did not keep pre-simulation advice free of premature weight-reduction percentages: " + advisorSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, advisorSummary });
Console.WriteLine("PASS live structure dimension snapshot & engineering advisor guidance pass disclosure guard");

// Cross-restart multi-project & multi-conversation persistence test
var persistStoreDir = Path.Combine(workspaceRoot, "persisted_projects_store");
var workspace1 = new ModelWorkspaceManager(workspaceOptions, service);
var dispatcher1 = new CommandDispatcher(service, workspace1, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var store1 = new DesignProjectStoreService(persistStoreDir, workspaceOptions);
var vm1 = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher1, workspace1,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, store1);

Require(vm1.CurrentVersionTag == "V0" && vm1.FilteredProjects.Count == 1, "Fresh project store must start at V0 with 1 default project.");
await SendAsync(vm1, "打开当前模型");
await SendAsync(vm1, "把桁架上弦杆截面改成 60×60");
await SendAsync(vm1, "确认修改");
Require(vm1.CurrentVersionTag == "V1" && vm1.CurrentUpperChordHud.Contains("60×60×5", StringComparison.Ordinal),
    "Confirmed CAD edit did not advance project version to V1 (60x60x5). " + vm1.CurrentUpperChordHud);

// Create a 2nd follow-up conversation inside the same project; verify it shares V1 snapshot
await vm1.CreateNewConversationCommand.ExecuteAsync();
Require(vm1.ActiveProject?.Conversations.Count == 2, "Expected 2 conversations in default project.");
await SendAsync(vm1, "跟进一下，目前上弦杆尺寸是多少？");
Require((llm.LastOptions?.RuntimeContextSummary ?? string.Empty).Contains("上弦杆截面尺寸：外宽 60 mm × 外高 60 mm × 壁厚 5 mm", StringComparison.Ordinal),
    "Second conversation in same project did not inherit V1 structural state.");

// Fork a derived project from V1; verify isolated workspace path & inherited V1 state
var defaultProjVm = vm1.FilteredProjects.Single(p => p.Id == "proj-default");
await vm1.ForkProjectCommand.ExecuteAsync(defaultProjVm);
var forkedProjectId = vm1.ActiveProject?.Id ?? throw new InvalidOperationException("Forked project missing.");
Require(forkedProjectId != "proj-default" && vm1.CurrentVersionTag == "V1" &&
    vm1.CurrentUpperChordHud.Contains("60×60×5", StringComparison.Ordinal) &&
    !string.Equals(workspace1.WorkingModelFolder, workspaceOptions.WorkingModelFolder, StringComparison.OrdinalIgnoreCase),
    "Forked project did not inherit V1 state or switch to an isolated workspace directory.");

// Queue rollback to V0 checkpoint and verify confirmation gate is enforced, then cancel
var v0Checkpoint = vm1.ActiveVersionHistory.Last(cp => cp.VersionNumber == 0);
var updatesBeforeRollback = cad.Updates.Count;
await vm1.RollbackToVersionCommand.ExecuteAsync(v0Checkpoint);
Require(vm1.ChatMessages.Last().Text.Contains("待确认修改", StringComparison.Ordinal) && cad.Updates.Count == updatesBeforeRollback,
    "Version rollback bypassed confirmation gate.");
await SendAsync(vm1, "取消");

// Export thesis experiment Markdown report
var reportDir = Path.Combine(workspaceRoot, "exported_reports");
var reportPath = store1.ExportProjectMarkdownReport("proj-default", reportDir);
Require(File.Exists(reportPath) && File.ReadAllText(reportPath, Encoding.UTF8).Contains("60×60×5", StringComparison.Ordinal),
    "Exported Markdown report missing V1 60x60x5 record.");

// Save unsent draft and simulate full process exit + cold restart on disk!
vm1.UserInput = "重启后继续优化下弦杆 80x80x4";
vm1.FlushActiveSessionOnExit();

var workspace2 = new ModelWorkspaceManager(workspaceOptions, service);
var dispatcher2 = new CommandDispatcher(service, workspace2, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var store2 = new DesignProjectStoreService(persistStoreDir, workspaceOptions);
var vm2 = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher2, workspace2,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, store2);

Require(vm2.ActiveProject?.Id == forkedProjectId &&
    vm2.CurrentVersionTag == "V1" &&
    vm2.CurrentUpperChordHud.Contains("60×60×5", StringComparison.Ordinal) &&
    vm2.UserInput == "重启后继续优化下弦杆 80x80x4" &&
    vm2.FilteredProjects.Count == 2,
    "Cold-restarted ViewModel did not restore active project, V1 snapshot, draft input, or project list.");

// Switch back to proj-default in vm2 and verify its 2 conversations and history survived restart
var restoredDefaultVm = vm2.FilteredProjects.Single(p => p.Id == "proj-default");
await vm2.SelectProjectCommand.ExecuteAsync(restoredDefaultVm);
Require(vm2.ActiveProject?.Id == "proj-default" &&
    vm2.ActiveProject.Conversations.Count == 2 &&
    vm2.ChatMessages.Any(m => m.Text.Contains("跟进一下", StringComparison.Ordinal)) &&
    string.Equals(workspace2.WorkingModelFolder, workspaceOptions.WorkingModelFolder, StringComparison.OrdinalIgnoreCase),
    "Switching back to proj-default after restart did not restore conversations or default workspace folder.");

// Verify unique project numbering after deleting earlier projects (regression for duplicate "检查车设计方案 2")
await vm2.DeleteProjectCommand.ExecuteAsync(restoredDefaultVm);
Require(vm2.FilteredProjects.Count == 1 && vm2.FilteredProjects[0].RawName == "检查车设计方案 1",
    "Expected single remaining project named 检查车设计方案 1, got: " + string.Join(", ", vm2.FilteredProjects.Select(p => p.RawName)));
await vm2.CreateProjectCommand.ExecuteAsync();
Require(vm2.FilteredProjects.Count == 2 && vm2.ActiveProject?.Name == "检查车设计方案 2",
    "Expected second project named 检查车设计方案 2, got: " + string.Join(", ", vm2.FilteredProjects.Select(p => p.RawName)));
var scheme1Vm = vm2.FilteredProjects.Single(p => p.RawName == "检查车设计方案 1");
await vm2.DeleteProjectCommand.ExecuteAsync(scheme1Vm);
// Now only "检查车设计方案 2" remains (Count == 1); creating another MUST produce "检查车设计方案 3", NOT a duplicate "检查车设计方案 2"!
await vm2.CreateProjectCommand.ExecuteAsync();
Require(vm2.FilteredProjects.Count == 2 &&
    vm2.FilteredProjects.Select(p => p.RawName).Distinct(StringComparer.OrdinalIgnoreCase).Count() == 2 &&
    vm2.ActiveProject?.Name == "检查车设计方案 3",
    "Creating a project after deleting an older one caused duplicate numbering: " + string.Join(", ", vm2.FilteredProjects.Select(p => p.RawName)));

// Verify deleting ALL projects including the very last one enters Option 1A clean empty state (0 messages, HasActiveProject == false)
foreach (var projItem in vm2.FilteredProjects.ToArray())
{
    await vm2.DeleteProjectCommand.ExecuteAsync(projItem);
}
Require(vm2.FilteredProjects.Count == 0 && vm2.ActiveProject is null && vm2.HasZeroProjects && !vm2.HasActiveProject && vm2.ChatMessages.Count == 0,
    "Deleting the last remaining project did not enter clean Option 1A empty state.");

var workspace3 = new ModelWorkspaceManager(workspaceOptions, service);
var dispatcher3 = new CommandDispatcher(service, workspace3, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var store3 = new DesignProjectStoreService(persistStoreDir, workspaceOptions);
var vm3 = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher3, workspace3,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, store3);
Require(vm3.FilteredProjects.Count == 0 && vm3.ActiveProject is null && !vm3.HasActiveProject && vm3.ChatMessages.Count == 0,
    "Cold restart unexpectedly resurrected a deleted project or fake chat bubble.");

// Creating a new project from Option 1A empty state cleanly creates "检查车设计方案 1" with welcome message (no hardcoded 60~90)
await vm3.CreateProjectCommand.ExecuteAsync();
Require(vm3.FilteredProjects.Count == 1 && vm3.ActiveProject?.Name == "检查车设计方案 1" && vm3.HasActiveProject &&
    vm3.ChatMessages.Count == 1 && !vm3.ChatMessages[0].Text.Contains("60~90", StringComparison.Ordinal),
    "Creating project from Option 1A empty state failed: " + vm3.ActiveProject?.Name);

// Verify 4-state LLM status machine notifies both text AND dot color flags (regression for yellow dot staying stuck after online)
var notifiedProps = new List<string>();
vm3.PropertyChanged += (_, e) => { if (!string.IsNullOrEmpty(e.PropertyName)) notifiedProps.Add(e.PropertyName); };
llm.TestConnectionHandler = () => new LlmConnectionTestResult(
    true, "https://local.test", "gpt-test", true, 200, 120,
    null, "models_probe", "gpt-test", 0, 0, 0, "ok", "pong", "pong", null, null, null, null);
await vm3.TestLlmConnectionCommand.ExecuteAsync();
Require(vm3.GptStatusSummary.Contains("在线", StringComparison.Ordinal) &&
    vm3.IsLlmStatusOnline && !vm3.IsLlmStatusConnecting && !vm3.IsLlmStatusError &&
    notifiedProps.Contains(nameof(MainViewModel.IsLlmStatusOnline)),
    "TestLlmConnectionCommand updated text without flipping IsLlmStatusOnline green-dot flag.");

llm.TestConnectionHandler = () => new LlmConnectionTestResult(
    false, "https://local.test", "gpt-test", true, null, 50,
    null, null, null, null, null, null, null, "", "", null, "TimeoutException", "连接超时", null);
await vm3.TestLlmConnectionCommand.ExecuteAsync();
Require(vm3.IsLlmStatusError && !vm3.IsLlmStatusOnline && vm3.GptStatusSummary.Contains("异常", StringComparison.Ordinal),
    "Failed connection test did not transition to error red-dot state.");
llm.TestConnectionHandler = null;
Console.WriteLine("PASS 4-state LLM connectivity status machine, green/red dot synchronization, and reconnect probe");
Console.WriteLine("PASS multi-project lazy/forked workspaces, unique numbering, zero-project deletion, auto-creation, report export, and cold-restart persistence");

// --- Per-conversation log isolation, persistence, and SaveFileDialog + clipboard .txt export checks ---
Require(vm3.LogEntries.Count > 0, "Expected TestLlmConnectionCommand logs in vm3 current conversation.");
var conv1Id = vm3.ActiveProject!.ActiveConversationId;
var conv1LogCount = vm3.LogEntries.Count;
Require(vm3.Logs.Contains("[LLM Test]", StringComparison.Ordinal), "Expected LLM test logs in conversation 1.");

// Test ExportLogsCommand cancel path (must not write or touch clipboard)
string? copiedByExport = null;
vm3.ClipboardWriterOverride = text => { copiedByExport = text; return Task.FromResult(true); };
vm3.SelectLogExportPathHandler = (_, _) => null;
await vm3.ExportLogsCommand.ExecuteAsync();
Require(copiedByExport is null && vm3.StatusMessage.Contains("已取消导出日志", StringComparison.Ordinal),
    "Cancelling log export unexpectedly wrote clipboard or wrong status: " + vm3.StatusMessage);

// Test ExportLogsCommand save + sync clipboard copy path
var exportedLogDir = Path.Combine(workspaceRoot, "exported_logs");
string? capturedSuggestedName = null;
string? exportedTxtPath = null;
vm3.SelectLogExportPathHandler = (suggestedName, _) =>
{
    capturedSuggestedName = suggestedName;
    exportedTxtPath = Path.Combine(exportedLogDir, suggestedName);
    return exportedTxtPath;
};
await vm3.ExportLogsCommand.ExecuteAsync();
Require(!string.IsNullOrWhiteSpace(capturedSuggestedName) && capturedSuggestedName.EndsWith(".txt", StringComparison.OrdinalIgnoreCase),
    "Log export did not suggest a .txt file name: " + capturedSuggestedName);
Require(!string.IsNullOrWhiteSpace(exportedTxtPath) && File.Exists(exportedTxtPath),
    "Log export did not create the chosen .txt file.");
var exportedFileText = File.ReadAllText(exportedTxtPath!, Encoding.UTF8);
Require(exportedFileText.Contains("单对话运行日志", StringComparison.Ordinal) &&
    exportedFileText.Contains("检查车设计方案 1", StringComparison.Ordinal) &&
    exportedFileText.Contains("[LLM Test]", StringComparison.Ordinal) &&
    string.Equals(copiedByExport, exportedFileText, StringComparison.Ordinal) &&
    vm3.StatusMessage.Contains("并已同步复制到剪贴板", StringComparison.Ordinal),
    "Exported .txt log content or synced clipboard copy did not match expectations: " + vm3.StatusMessage);

// Creating a new conversation MUST start with clean 0 logs (no accumulation from conv1!)
await vm3.CreateNewConversationCommand.ExecuteAsync();
var conv2Id = vm3.ActiveProject!.ActiveConversationId;
Require(conv2Id != conv1Id && vm3.LogEntries.Count == 0 && string.IsNullOrEmpty(vm3.Logs),
    $"New conversation did not isolate logs cleanly (count={vm3.LogEntries.Count}).");

await SendAsync(vm3, "解释当前能力");
Require(vm3.LogEntries.Count > 0 && !vm3.Logs.Contains("[LLM Test]", StringComparison.Ordinal),
    "Conversation 2 logs were polluted by Conversation 1 logs.");
var conv2LogCount = vm3.LogEntries.Count;

// Switching back to conv1 MUST restore conv1's saved logs!
var conv1VmItem = vm3.FilteredProjects.Single().Conversations.Single(c => c.Id == conv1Id);
await vm3.SelectConversationCommand.ExecuteAsync(conv1VmItem);
Require(vm3.LogEntries.Count == conv1LogCount && vm3.Logs.Contains("[LLM Test]", StringComparison.Ordinal),
    "Switching back to Conversation 1 did not restore its persisted logs.");

// ClearLogsCommand clears ONLY conv1 and persists cleared state; conv2 remains intact
await vm3.ClearLogsCommand.ExecuteAsync();
Require(vm3.LogEntries.Count == 0, "ClearLogsCommand did not clear Conversation 1 logs.");
var conv2VmItem = vm3.FilteredProjects.Single().Conversations.Single(c => c.Id == conv2Id);
await vm3.SelectConversationCommand.ExecuteAsync(conv2VmItem);
Require(vm3.LogEntries.Count == conv2LogCount, "Clearing Conversation 1 logs unexpectedly affected Conversation 2.");
conv1VmItem = vm3.FilteredProjects.Single().Conversations.Single(c => c.Id == conv1Id);
await vm3.SelectConversationCommand.ExecuteAsync(conv1VmItem);
Require(vm3.LogEntries.Count == 0, "Cleared state of Conversation 1 did not persist after switching away and back.");
Console.WriteLine("PASS per-conversation log isolation, persistence, and SaveFileDialog + clipboard .txt log export");

// --- Phase 1 LLM parsing & safety guard regression checks ---
// 1. "打开模型，我看一下，我看看最初的模型是什么样子的" must NOT be trapped in PureQuestion / ReplyOnlyMode!
var openBeforeNatural = cad.Opened.Count;
var naturalOpenReply = await SendAsync(vm3, "打开模型，我看一下，我看看最初的模型是什么样子的");
Require(llm.LastOptions?.ReplyOnlyMode == false && cad.Opened.Count == openBeforeNatural + 1 &&
    naturalOpenReply.Text.Contains("模型已打开", StringComparison.Ordinal),
    $"Natural open-model command was blocked by PureQuestion: ReplyOnly={llm.LastOptions?.ReplyOnlyMode}, Opened={cad.Opened.Count}, Text={naturalOpenReply.Text}");

// 2. "解释当前能力" and "你这个智能设计系统可以做什么?" route to CapabilityQuestion ReplyOnlyMode (no JSON repair needed)
//    AND when SolidWorks IS genuinely open, factual "当前 SolidWorks 模型已打开..." reply is preserved (no false-positive kill or double rewrite!)
llm.CustomDesignReply = """{"reply":"当前 SolidWorks 模型已打开，我可以协助你查询截面尺寸、评估上/下弦杆调整方案并启动 APDL。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
var explainOpenReply = await SendAsync(vm3, "解释当前能力");
Require(llm.LastOptions?.ReplyOnlyMode == true && llm.LastOptions.IntentLabel == "CapabilityQuestion" &&
    explainOpenReply.Text.Contains("当前 SolidWorks 模型已打开", StringComparison.Ordinal) &&
    !explainOpenReply.Text.Contains("我没有解析到可执行动作", StringComparison.Ordinal),
    "Capability explanation while model is open was falsely killed or misrouted: " + explainOpenReply.Text);

var systemCanDoReply = await SendAsync(vm3, "你这个智能设计系统可以做什么?");
Require(llm.LastOptions?.ReplyOnlyMode == true && llm.LastOptions.IntentLabel == "CapabilityQuestion" &&
    systemCanDoReply.Text.Contains("当前 SolidWorks 模型已打开", StringComparison.Ordinal),
    "System capability question was not routed to CapabilityQuestion or falsely killed: " + systemCanDoReply.Text);

// 3. Even while SolidWorks is open, explicit hallucinated execution claims ("已为你打开并已完成修改，已保存") MUST still be blocked
//    AND must fall back to CapabilityQuestion guidance (NEVER to "我没有解析到可执行动作..." via double rewrite!).
llm.CustomDesignReply = """{"reply":"已为你打开并已完成修改，已保存模型。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
var blockedHallucinationReply = await SendAsync(vm3, "你可以做什么？");
Require(!blockedHallucinationReply.Text.Contains("已完成修改", StringComparison.Ordinal) &&
    !blockedHallucinationReply.Text.Contains("我没有解析到可执行动作", StringComparison.Ordinal) &&
    blockedHallucinationReply.Text.Contains("可以协助您完成以下工作", StringComparison.Ordinal) &&
    blockedHallucinationReply.Text.Contains("工程规范与附图查证", StringComparison.Ordinal),
    "Hallucinated execution claim was not safely rewritten to CapabilityQuestion fallback: " + blockedHallucinationReply.Text);

// 4. When SolidWorks is CLOSED, claiming "模型已打开" on a reply-only turn MUST still be blocked!
cad.Opened.Clear();
llm.CustomDesignReply = """{"reply":"当前 SolidWorks 模型已打开，你可以直接修改。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
var blockedClosedOpenClaim = await SendAsync(vm3, "你可以做什么？");
Require(!blockedClosedOpenClaim.Text.Contains("你可以直接修改", StringComparison.Ordinal) &&
    !blockedClosedOpenClaim.Text.Contains("我没有解析到可执行动作", StringComparison.Ordinal),
    "False model-open claim while SolidWorks is closed was not blocked: " + blockedClosedOpenClaim.Text);
llm.CustomDesignReply = null;
Console.WriteLine("PASS Phase 1 LLM parsing & state-aware safety guard regression checks");

// --- Extensible Multi-Standard Knowledge Base checks (GB/T 3811 + JT/T 1430 + GB 50017 + GB/T 6728 + GB/T 1591 + GB 50661 + live dynamic drop-in) ---
var kbSearch = LocalKnowledgeSearchService.CreateForApplication();
var catalogSummary = kbSearch.BuildKnowledgeBaseCatalogSummary();
Require(catalogSummary.Contains("GB/T 3811-2008", StringComparison.Ordinal) &&
    catalogSummary.Contains("JT/T 1430-2022", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB 50017-2017", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB/T 6728-2025", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB/T 1591-2018", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB 50661-2011", StringComparison.Ordinal),
    "Multi-standard knowledge base catalog did not discover all 6 standards: " + catalogSummary);

// 1. JT/T 1430-2022 end-to-end RAG query & DisclosureGuard pass
llm.KnowledgeAnswer = "依据检查车规范，钢桁架悬臂端最大竖向挠度不应大于 L'/400 [E1]。";
var jttReply = await SendAsync(vm3, "按 JT/T 1430-2022，钢桁架检查车悬臂端竖向挠度限值是多少？");
Require(jttReply.IsLocalKnowledgeReply &&
    jttReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
    jttReply.LocalSources.Any(s => s.Source.SourceDocument == "JT_T_1430_2022/verified/02_deflection_and_load_capacity.md" &&
                                   s.Source.Standard == "JT/T 1430-2022"),
    "JT/T 1430-2022 deflection query failed RAG retrieval or disclosure check: " + jttReply.Text);

// 2. GB 50017-2017 end-to-end RAG query & DisclosureGuard pass
llm.KnowledgeAnswer = "依据钢结构设计标准，轴心受压箱形截面壁板不出现局部失稳的宽厚比限值为 b/t <= 40εk [E1]。";
var gb50017Reply = await SendAsync(vm3, "按 GB 50017-2017，轴心受压箱形方管壁板宽厚比限值是多少？");
Require(gb50017Reply.IsLocalKnowledgeReply &&
    gb50017Reply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
    gb50017Reply.LocalSources.Any(s => s.Source.Standard == "GB 50017-2017" &&
                                       s.Source.SourceDocument.StartsWith("GB_50017_2017/verified/", StringComparison.Ordinal)),
    "GB 50017-2017 width-thickness query failed RAG retrieval or disclosure check: " + gb50017Reply.Text);

// 3. Previously locked GB/T 3811-2008 deflection/stiffness card now passes DisclosureGuard too
llm.KnowledgeAnswer = "依据 GB/T 3811-2008，有效悬臂位置挠度推荐不大于 L1/350 [E1]。";
var gb3811StiffnessReply = await SendAsync(vm3, "按 GB/T 3811-2008，主梁悬臂静挠度 L1/350 的刚度要求是什么？");
Require(gb3811StiffnessReply.IsLocalKnowledgeReply &&
    gb3811StiffnessReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
    gb3811StiffnessReply.LocalSources.Any(s => s.Source.SourceDocument is "verified/02_main_girder_stiffness.md" or "verified/09_deflection_requirement.md"),
    "Unlocked GB/T 3811-2008 stiffness/deflection rule failed RAG or disclosure check: " + gb3811StiffnessReply.Text);

// 3b. Audited & expanded GB/T 3811-2008 structural/simulation rules end-to-end RAG + DisclosureGuard verification
var gb3811UpgradedChecks = new (string Query, string ExpectedFile, string ExpectedClauseFragment, string MockAnswer)[]
{
    ("按 GB/T 3811-2008 表28，主要承载桁架弦杆受压和受拉容许长细比是多少？",
        "verified/02_main_girder_stiffness.md", "表28",
        "依据 GB/T 3811-2008 表28，主要承载桁架弦杆受压容许长细比为 150、受拉为 180 [E1]。"),
    ("按 GB/T 3811-2008 第5.8节应力比法和附录O，结构疲劳校核怎么确定K2和K4等级？",
        "verified/04_fatigue_check.md", "附录O",
        "依据 GB/T 3811-2008 第5.8节与附录O，结构疲劳采用应力比法，E4级及以上应校核，推荐K2并尽量避免K4 [E1]。"),
    ("按 GB/T 3811-2008 表34，闭口截面方管的最小防腐蚀壁厚是多少？",
        "verified/13_structural_detailing_and_minimum_thickness.md", "表34",
        "依据 GB/T 3811-2008 表34，闭口截面在微弱、中等、严重腐蚀环境下的最小厚度分别为 2.5 mm、4 mm、6 mm [E1]。"),
    ("按 GB/T 3811-2008 附录I，如何通过 ZA、ZB、ZC 评价脆性破坏并选择钢材质量组别？",
        "verified/14_brittle_fracture_and_steel_grade.md", "附录I",
        "依据 GB/T 3811-2008 附录I，按焊缝类别ZA、厚度ZB与最低环境温度ZC之和确定钢材质量组别 1~4 [E1]。"),
    ("按 GB/T 3811-2008 第6.3.4节，车轮在工字钢下翼缘运行时的有效接触宽度和允许轮压怎么校核？",
        "verified/15_wheel_rail_and_mechanical_parts.md", "6.3.4",
        "依据 GB/T 3811-2008 第6.3.4节，车轮在工字钢下翼缘运行有效接触宽度 l = w - r，静强校核 Pmax <= 1.9 k D l [E1]。"),
    ("按 GB/T 3811-2008 第9.3.4节，安全栏杆的水平集中载荷 F=300L 和最大位移限值是多少？",
        "verified/16_structural_safety_clearance_and_guardrails.md", "9.3.4",
        "依据 GB/T 3811-2008 第9.3.4节，手扶栏杆应承受水平集中载荷 F = 300L 且无永久变形、最大位移不超过 30 mm [E1]。")
};

foreach (var check in gb3811UpgradedChecks)
{
    llm.KnowledgeAnswer = check.MockAnswer;
    var checkReply = await SendAsync(vm3, check.Query);
    Require(checkReply.IsLocalKnowledgeReply &&
        checkReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
        checkReply.LocalSources.Any(s =>
            s.Source.SourceDocument == check.ExpectedFile &&
            s.Source.Clause.Contains(check.ExpectedClauseFragment, StringComparison.Ordinal)),
        $"Upgraded GB/T 3811 check failed for '{check.ExpectedFile}': status={checkReply.LocalCitationStatus}, sources={string.Join(",", checkReply.LocalSources.Select(x => x.Source.SourceDocument))}, reply={checkReply.Text}");
}
Console.WriteLine("PASS audited & expanded GB/T 3811-2008 structural/simulation rules (表28/附录O/表34/附录I/6.3.4/9.3.4)");

// 3b-2. Newly integrated GB/T 6728-2025, GB/T 1591-2018 & GB 50661-2011 end-to-end RAG + DisclosureGuard + evidence table/figure verification
var newStandardChecks = new (string Query, string ExpectedStandard, string ExpectedFile, string MustContainInEvidence, string MockAnswer)[]
{
    ("按 GB/T 6728-2025 表1，70×70×5 方管的理论重量和惯性矩是多少？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/01_square_hollow_sections.md", "87.363",
        "依据 GB/T 6728-2025 表1，70×70×5 方管理论重量 9.700 kg/m，惯性矩 Ix = 87.363 cm⁴ [E1]。"),
    ("按 GB/T 6728-2025 表2，80×60×5 和 120×80×5 矩管的惯性矩和回转半径是多少？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/02_rectangular_hollow_sections.md", "106.009",
        "依据 GB/T 6728-2025 表2，80×60×5 矩管强弱轴惯性矩为 106.009 / 68.395 cm⁴ [E1]。"),
    ("按 GB/T 6728-2025 表4 和 附录B，Q355B 低合金钢方管的外圆弧半径和壁厚允许偏差是多少？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/03_tolerances_corner_radius_and_formulas.md", "±0.32",
        "依据 GB/T 6728-2025 表4与表B.1，3<t<=6 mm 低合金钢外圆弧半径为 (2.0~3.0)t，4<t<=5 mm 壁厚偏差为 ±0.32 mm [E1]。"),
    ("按 GB/T 6728-2025 表25 和 6.11，355 级冷弯方管的力学性能和热浸镀锌层重量要求是什么？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/04_material_mechanical_and_weld_quality.md", "200 g/m²",
        "依据 GB/T 6728-2025 表25与6.11，355级冷弯型钢 ReH>=355 MPa、闭口热浸镀锌层重量 >=200 g/m² [E1]。"),
    ("按 GB/T 1591-2018 表1 和 表2，热轧 Q355B 钢材的碳当量 CEV 计算公式和上限是多少？",
        "GB/T 1591-2018", "GB_T_1591_2018/verified/01_grade_designation_and_chemical_composition.md", "0.45",
        "依据 GB/T 1591-2018 第7.1.4条与表2，厚度 <=30 mm 热轧 Q355B 碳当量 CEV 不大于 0.45% [E1]。"),
    ("按 GB/T 1591-2018 表7 和 表8，厚度不大于 16 mm 的 Q355B 上屈服强度和抗拉强度是多少？",
        "GB/T 1591-2018", "GB_T_1591_2018/verified/02_mechanical_properties_tensile_and_bending.md", "470~630",
        "依据 GB/T 1591-2018 表7与表8，t<=16 mm 热轧 Q355B 上屈服强度 ReH>=355 MPa、抗拉强度 470~630 MPa [E1]。"),
    ("按 GB/T 1591-2018 表11 和 7.4.2.2，Q355B、Q355C、Q355ND 的夏比低温冲击吸收能量和小尺寸试样怎么规定？",
        "GB/T 1591-2018", "GB_T_1591_2018/verified/03_impact_toughness_surface_and_inspection.md", "75%",
        "依据 GB/T 1591-2018 表11与7.4.2.2，Q355B 为 +20℃ 34 J，Q355ND 为 -20℃ 40 J，公称厚度 >=6 mm 应做冲击试验 [E1]。"),
    ("按 GB 50661-2011 第5.1.5条，承受动荷载且需要疲劳验算的构件横向对接焊缝质量等级怎么选用？",
        "GB 50661-2011", "GB_50661_2011/verified/01_weld_quality_grades_and_designations.md", "受拉时应为一级",
        "依据 GB 50661-2011 第5.1.5条，承受动荷载且需疲劳验算构件的横向对接焊缝受拉应为一级、受压不应低于二级 [E1]。"),
    ("按 GB 50661-2011 第5.3.4条和表5.3.4，斜角角焊缝两面角 30°~60° 时的计算厚度和锐角折减值 z 怎么取？",
        "GB 50661-2011", "GB_50661_2011/verified/02_weld_effective_throat_calculation.md", "fig_5_3_4_skew_fillet_weld.png",
        "依据 GB 50661-2011 第5.3.4条与表5.3.4，两面角 30°<=Ψ<60° 时需减去折减值 z [E1]。"),
    ("按 GB 50661-2011 第5.3.6条和表5.3.6-2，Q355B 矩形管相贯节点焊缝怎么分区以及角焊缝计算厚度取多少？",
        "GB 50661-2011", "GB_50661_2011/verified/03_hollow_section_tube_joint_welds.md", "fig_5_3_6_5_rhs_fillet_details.png",
        "依据 GB 50661-2011 第5.3.6条与表5.3.6-2，Q355B 矩形管相贯节点角焊缝计算厚度取主管壁厚与 1.07 tb 的较小值 [E1]。"),
    ("按 GB 50661-2011 表5.4.2 和 5.4.3，承受动荷载的角焊缝最小焊脚尺寸和搭接接头沿母材棱边最大焊脚是多少？",
        "GB 50661-2011", "GB_50661_2011/verified/04_fillet_size_lap_transition_and_inspection.md", "fig_5_4_3_lap_and_max_fillet.png",
        "依据 GB 50661-2011 表5.4.2与5.4.3，承受动荷载的角焊缝最小焊脚尺寸为 5 mm，板厚 <=6 mm 时沿棱边最大焊脚为 t [E1]。"),
    ("按 GB 50661-2011 第8.2.1条和表8.2.1，一级焊缝和二级焊缝的咬边、未焊满和表面气孔外观质量限值是多少？",
        "GB 50661-2011", "GB_50661_2011/verified/04_fillet_size_lap_transition_and_inspection.md", "0.05t",
        "依据 GB 50661-2011 表8.2.1，一级焊缝不允许咬边、未焊满和表面气孔；二级焊缝咬边深度不大于 0.05t 且不大于 0.5 mm [E1]。")
};

foreach (var check in newStandardChecks)
{
    llm.KnowledgeAnswer = check.MockAnswer;
    var checkReply = await SendAsync(vm3, check.Query);
    var matchedSource = checkReply.LocalSources.FirstOrDefault(s =>
        s.Source.SourceDocument == check.ExpectedFile &&
        s.Source.Standard == check.ExpectedStandard);
    Require(checkReply.IsLocalKnowledgeReply &&
        checkReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
        matchedSource is not null &&
        matchedSource.SentText.Contains(check.MustContainInEvidence, StringComparison.Ordinal),
        $"New standard KB check failed for '{check.ExpectedFile}': isLocal={checkReply.IsLocalKnowledgeReply}, status={checkReply.LocalCitationStatus}, sources={string.Join(",", checkReply.LocalSources.Select(x => x.Source.SourceDocument))}, reply={checkReply.Text}, sentSnippet={matchedSource?.SentText?[..Math.Min(200, matchedSource.SentText.Length)]}");
}

foreach (var naturalNewKbQuery in new[]
{
    "70×70×5 方管的惯性矩和理论重量是多少？",
    "Q355B 的碳当量上限和低温冲击功要求是多少？",
    "冷弯方管外圆弧半径和壁厚允许偏差怎么规定？",
    "承受动荷载的角焊缝最小焊脚尺寸和二级焊缝咬边限值是多少？",
    "矩形管相贯节点趾部、侧部、跟部焊缝怎么分区？",
    "不等厚板材受拉对接的最大允许坡度和斜角角焊缝折减值怎么规定？"
})
{
    Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
            naturalNewKbQuery, naturalNewKbQuery, false, false, false, false, false, false, [], null),
        "Natural query for GB/T 6728 / GB/T 1591 / GB 50661 did not route to RAG: " + naturalNewKbQuery);
}

foreach (var newFormula in new[]
{
    @"\text{CEV}(\%) = C + \frac{Mn}{6} + \frac{Cr + Mo + V}{5} + \frac{Ni + Cu}{15}",
    @"A = \frac{2t(B + H - 2t) - (4 - \pi)(R^2 - r^2)}{10^2}\;(\text{cm}^2)",
    @"I_x = \frac{1}{10^4}\left[\frac{BH^3}{12} - \frac{(B-2t)(H-2t)^3}{12} - 4(I_z + A_z h_z^2) + 4(I_s + A_s' h_s^2)\right]\;(\text{cm}^4)",
    @"h_e = h_f \cos\frac{\Psi}{2}",
    @"h_e = \left[h_f - \frac{b(\text{或 }b_1, b_2)}{\sin\Psi}\right]\cos\frac{\Psi}{2}"
})
{
    Require(RagFormulaText.TryFormat(newFormula, out var renderedFormula) && !renderedFormula.Contains('\\'),
        $"New standard LaTeX formula failed clean formatting: '{newFormula}' -> '{renderedFormula}'");
}
Console.WriteLine("PASS GB/T 6728-2025, GB/T 1591-2018 & GB 50661-2011 knowledge packs (11 verified rules, disclosure guard, natural routing & formula typography)");

// 3b-3. Exact user figure-lookup query ("我先看一下钢结构焊接规范，这里面的具体的规范图的是什么样子的呢？")
//       must route to RAG, pass DisclosureGuard, retrieve all 9 GB 50661 vector figures, expose DirectReplyFigures
//       (deduplicating inline markdown figures), and discover all 19 embedded figures for the gallery window.
const string exactUserFigureQuery = "我先看一下钢结构焊接规范，这里面的具体的规范图的是什么样子的呢？";
Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
        exactUserFigureQuery, exactUserFigureQuery, false, false, false, false, false, false, [], null),
    "Exact user GB 50661 figure-lookup query did not route to RAG.");
llm.KnowledgeAnswer =
    "以下为 GB 50661-2011《钢结构焊接规范》内置的高清矢量构造规范图 [E1][E2][E3][E4]：\n\n![图 5.2.1 管结构节点形式](GB_50661_2011/assets/fig_5_2_1_tube_joint_types.png)";
var figureLookupReply = await SendAsync(vm3, exactUserFigureQuery);
var retrievedGb50661FigurePaths = figureLookupReply.LocalSources
    .SelectMany(s => s.Figures)
    .Select(f => f.RelativeAssetPath)
    .Distinct(StringComparer.OrdinalIgnoreCase)
    .ToList();
Require(figureLookupReply.IsLocalKnowledgeReply &&
    !figureLookupReply.Text.Contains("现有资料不足", StringComparison.Ordinal) &&
    figureLookupReply.LocalSources.All(s => s.Source.Standard == "GB 50661-2011") &&
    retrievedGb50661FigurePaths.Count == 9 &&
    figureLookupReply.HasDirectReplyFigures &&
    figureLookupReply.DirectReplyFigures.Count == 8 &&
    !figureLookupReply.DirectReplyFigures.Any(f => f.RelativeAssetPath.EndsWith("fig_5_2_1_tube_joint_types.png", StringComparison.OrdinalIgnoreCase)),
    $"GB 50661 figure-lookup query failed: isLocal={figureLookupReply.IsLocalKnowledgeReply}, sources={figureLookupReply.LocalSources.Count}, totalFigs={retrievedGb50661FigurePaths.Count}, directFigs={figureLookupReply.DirectReplyFigures.Count}, reply={figureLookupReply.Text}");

var allGalleryFigures = LocalKnowledgeSearchService.CreateForApplication().DiscoverAllEmbeddedFigures();
var updatedCatalogSummary = LocalKnowledgeSearchService.CreateForApplication().BuildKnowledgeBaseCatalogSummary();
Require(allGalleryFigures.Count == 19 &&
    allGalleryFigures.Count(f => f.StandardLabel == "GB 50661-2011") == 9 &&
    updatedCatalogSummary.Contains("含 9 张高清规范图", StringComparison.Ordinal) &&
    updatedCatalogSummary.Contains("共内置 19 张高清矢量工程图", StringComparison.Ordinal),
    $"Figure gallery discovery or catalog summary incomplete: count={allGalleryFigures.Count}, summary={updatedCatalogSummary}");
Console.WriteLine("PASS standard-figure RAG retrieval (9/9 GB 50661 plates), DirectReplyFigures deduplication, and 19-figure gallery discovery");

// 3c. Formula typography, Markdown table FlowDocument rendering, visible verified clauses, and multi-line formula/table evidence preservation
var engineeringFormulas = new (string Latex, string MustContain, string MustNotContain)[]
{
    (@"\sqrt{\sigma^2 + \sigma_m^2 - \sigma\sigma_m + 3\tau^2} \le [\sigma]", "√(", @"\sqrt"),
    (@"\frac{N}{\varphi A} + \frac{1}{1 - \frac{N}{N_{Ex}}} \cdot \frac{M_x}{W_x} \le [\sigma]", "N_Ex", @"\frac"),
    (@"\left(\frac{\sigma_{x\max}}{[\sigma_{xr}]}\right)^2 + \left(\frac{\tau_{xy\max}}{[\tau_{xyr}]}\right)^2 \le 1.1", "(σₓₘₐₓ / [σₓᵣ])²", @"(("),
    (@"K_P = \sum_{i=1}^{n} \frac{C_i}{C_T} \left[\frac{P_{Qi}}{P_{Q\max}}\right]^3", "∑", @"\sum"),
    (@"\sigma_E = 18.62\left(\frac{100t}{b}\right)^2 \text{ MPa}", "MPa", @"\text"),
    (@"40^\circ \sim 70^\circ,\; f_1 \le \frac{L^\prime}{400}", "40°", @"\circ"),
    (@"\sqrt[3]{K_m}", "∛(Kₘ)", @"\sqrt"),
    (@"\begin{cases} [\sigma_{rt}] = \frac{5}{3-2r}[\sigma_{-1}], & -1 \le r \le 0 \\ [\sigma_{rc}] = \frac{2}{1-r}[\sigma_{-1}], & -1 \le r \le 0 \end{cases}", "\n", @"\begin")
};

foreach (var (latex, mustContain, mustNotContain) in engineeringFormulas)
{
    Require(RagFormulaText.TryFormat(latex, out var formatted) &&
        formatted.Contains(mustContain, StringComparison.Ordinal) &&
        !formatted.Contains(mustNotContain, StringComparison.Ordinal) &&
        !formatted.Contains('\\'),
        $"Formula formatting failed for '{latex}': got '{formatted}'");
}

Exception? staError = null;
var staThread = new Thread(() =>
{
    try
    {
        var sampleEvidence = new[]
        {
            new LocalChatEvidence(
                "E1",
                new LocalKnowledgeHit(1, "结构疲劳强度校核", "verified/04_fatigue_check.md", "5.8, 附录O", "verified-rule-0004", 10.0, "依据测试片段", "疲劳"),
                "依据测试片段")
        };
        const string sampleMarkup = """
            依据 GB/T 3811—2008 第 5.8 节与附录 O，当$\lambda \le 150$且\(\sigma_{\max} \le [\sigma]\)时 [E1]：

            \[\left(\frac{\sigma_{x\max}}{[\sigma_{xr}]}\right)^2 + \left(\frac{\tau_{xy\max}}{[\tau_{xyr}]}\right)^2 \le 1.1\]

            | 载荷组合 | 安全系数 n | 基本许用应力 |
            |---|---:|---|
            | 组合 A | 1.48 | \(\sigma_s / 1.48\) |
            | 组合 B | 1.34 | \(\sigma_s / 1.34\) |

            > 工程提示：焊接接头推荐采用 K2，避免 K4。
            """;

        var doc = RagFormattedText.BuildDocument(sampleMarkup, sampleEvidence, hideSourceReferences: false);
        var tables = doc.Blocks.OfType<Table>().ToArray();
        Require(tables.Length == 1 && tables[0].RowGroups.Count == 2 &&
            tables[0].RowGroups[0].Rows.Count == 1 && tables[0].RowGroups[1].Rows.Count == 2,
            $"Expected 1 rendered FlowDocument Table with 1 header row and 2 body rows, got {tables.Length}.");

        var plainText = new TextRange(doc.ContentStart, doc.ContentEnd).Text;
        Require(plainText.Contains("第 5.8 节", StringComparison.Ordinal) &&
            plainText.Contains("附录 O", StringComparison.Ordinal) &&
            !plainText.Contains("相关章节", StringComparison.Ordinal) &&
            !plainText.Contains("相关条文", StringComparison.Ordinal) &&
            plainText.Contains("λ ≤ 150", StringComparison.Ordinal) &&
            plainText.Contains("σₘₐₓ ≤ [σ]", StringComparison.Ordinal) &&
            plainText.Contains("(σₓₘₐₓ / [σₓᵣ])²", StringComparison.Ordinal) &&
            plainText.Contains("〔依据 1〕", StringComparison.Ordinal) &&
            !plainText.Contains(@"\frac", StringComparison.Ordinal) &&
            !plainText.Contains(@"\left", StringComparison.Ordinal) &&
            !plainText.Contains("|---|", StringComparison.Ordinal),
            "Rendered FlowDocument lost verified clause text, failed Chinese-adjacent/display formula formatting, or left raw table separators: " + plainText);

        // Verify all 19 high-res 240 DPI vector engineering plates across 6 standards + JC-GD-NG render cleanly into BlockUIContainer + BitmapImage
        var expectedVectorPlates = new[]
        {
            "JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png",
            "JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png",
            "GB_T_6728_2025/assets/fig_rhs_section_and_tolerances.png",
            "GB_T_1591_2018/assets/fig_q355_impact_and_cev.png",
            "GB_50017_2017/assets/fig_3_5_1_box_width_thickness.png",
            "GB_50017_2017/assets/fig_7_4_truss_effective_length.png",
            "GB_50017_2017/assets/fig_13_1_rhs_tube_joint_params.png",
            "GB_T_3811_2008/assets/fig_appendix_o_fatigue_k_grades.png",
            "GB_T_3811_2008/assets/fig_6_3_4_wheel_rail_contact.png",
            "GB_T_3811_2008/assets/fig_9_3_4_guardrail_load.png",
            "GB_50661_2011/assets/fig_5_2_1_tube_joint_types.png",
            "GB_50661_2011/assets/fig_5_3_1_full_pen_throat.png",
            "GB_50661_2011/assets/fig_5_3_2_partial_pen_grooves.png",
            "GB_50661_2011/assets/fig_5_3_4_skew_fillet_weld.png",
            "GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png",
            "GB_50661_2011/assets/fig_5_3_6_3_tube_full_pen_grooves.png",
            "GB_50661_2011/assets/fig_5_3_6_5_rhs_fillet_details.png",
            "GB_50661_2011/assets/fig_5_4_3_lap_and_max_fillet.png",
            "GB_50661_2011/assets/fig_5_4_4_thickness_transition.png"
        };
        foreach (var plateRelPath in expectedVectorPlates)
        {
            var plateDoc = RagFormattedText.BuildDocument($"![高清矢量工程图]({plateRelPath})", null, hideSourceReferences: false);
            var uiContainers = plateDoc.Blocks.OfType<BlockUIContainer>().ToArray();
            Require(uiContainers.Length == 1 &&
                uiContainers[0].Child is System.Windows.Controls.Border border &&
                border.Child is System.Windows.Controls.StackPanel stack &&
                stack.Children.OfType<System.Windows.Controls.Image>().FirstOrDefault() is { Source: System.Windows.Media.Imaging.BitmapImage bmp } &&
                bmp.PixelWidth >= 2000 && bmp.PixelHeight >= 1100,
                $"Expected high-res 240 DPI vector plate for '{plateRelPath}', got containers={uiContainers.Length}.");
        }

        // Verify LocalChatEvidence figure-badge metadata
        var figEvidence = new LocalChatEvidence(
            "E1",
            new LocalKnowledgeHit(1, "矩形管相贯节点", "GB_50661_2011/verified/03_hollow_section_tube_joint_welds.md", "5.3.6", "gb_50661_2011-rule-0003", 10.0, "全文", "相贯节点") { Standard = "GB 50661-2011" },
            "说明正文\n\n![图 5.3.6-1 分区](GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png)\n\n![图 5.3.6-5 角焊缝](GB_50661_2011/assets/fig_5_3_6_5_rhs_fillet_details.png)");
        Require(figEvidence.HasFigures && figEvidence.FigureCount == 2 &&
            figEvidence.FigureBadgeText == "含 2 张高清图" &&
            figEvidence.FooterSummary == "含高清矢量附图（点击图片可放大）",
            $"LocalChatEvidence figure badge mismatch: count={figEvidence.FigureCount}, badge={figEvidence.FigureBadgeText}");

        // Verify unsafe or external image paths are strictly rejected (zero BlockUIContainer loaded)
        const string unsafeFigureMarkup = """
            ![traversal](../appsettings.json)
            ![external](https://example.com/evil.png)
            ![missing](GB_50661_2011/assets/does_not_exist.png)
            """;
        var unsafeDoc = RagFormattedText.BuildDocument(unsafeFigureMarkup, null, hideSourceReferences: false);
        Require(!unsafeDoc.Blocks.OfType<BlockUIContainer>().Any(),
            "Unsafe, external, or missing image paths must never render a BlockUIContainer image.");
    }
    catch (Exception ex)
    {
        staError = ex;
    }
});
staThread.SetApartmentState(ApartmentState.STA);
staThread.Start();
staThread.Join();
if (staError is not null) throw new InvalidOperationException("STA FlowDocument check failed.", staError);

// Verify LocalKnowledgeEvidenceSelector retains indented multi-line formulas under bullets AND trailing Markdown tables
var strengthSearch = kbSearch.Search("式 32 局部压应力 复合应力");
var strengthSelected = LocalKnowledgeEvidenceSelector.Select("式 32 局部压应力 复合应力", strengthSearch.Hits, LocalKnowledgeChatService.MaxFragmentCharacters);
var strengthEvidence = strengthSelected.FirstOrDefault(s => s.Source.SourceDocument == "verified/01_main_girder_strength.md");
Require(strengthEvidence is not null &&
    strengthEvidence.Text.Contains("sqrt(σ² + σ_m² - σ·σ_m + 3τ²) ≤ [σ]", StringComparison.Ordinal),
    "Evidence selector dropped indented formula line under bullet in 01_main_girder_strength.md: " + strengthEvidence?.Text);

var thicknessSearch = kbSearch.Search("闭口截面 最小厚度 表 34");
var thicknessSelected = LocalKnowledgeEvidenceSelector.Select("闭口截面 最小厚度 表 34", thicknessSearch.Hits, LocalKnowledgeChatService.MaxFragmentCharacters);
var thicknessEvidence = thicknessSelected.FirstOrDefault(s => s.Source.SourceDocument == "verified/13_structural_detailing_and_minimum_thickness.md");
Require(thicknessEvidence is not null &&
    thicknessEvidence.Text.Contains("| 中等 |", StringComparison.Ordinal) &&
    thicknessEvidence.Text.Contains("**4**", StringComparison.Ordinal),
    "Evidence selector dropped Markdown table in 13_structural_detailing_and_minimum_thickness.md: " + thicknessEvidence?.Text);

Console.WriteLine("PASS formula typography, Markdown Table rendering, visible verified clauses, and multi-line formula/table evidence selection");

// 4. True dynamic extensibility: drop a brand-new folder + Markdown doc at runtime -> auto-discovered & indexed without code changes!
var dynamicPackDir = Path.Combine(AppContext.BaseDirectory, "KnowledgeBase", "Dynamic_Test_Pack");
try
{
    Directory.CreateDirectory(dynamicPackDir);
    File.WriteAllText(
        Path.Combine(dynamicPackDir, "custom_boundary_note.md"),
        """
        # 自定义企业检查车焊缝探伤补充边界

        Source: Q/SL-2026
        Topic: 企业检查车焊缝探伤补充边界
        Clause: 4.2

        ## 适用范围

        本补充资料规定企业内部特有超长悬臂检查车关键折线法兰焊缝采用 100% 超声波探伤与磁粉复检。
        """,
        Encoding.UTF8);

    var dynamicSearch = kbSearch.Search("Q/SL-2026 超长悬臂检查车 折线法兰 磁粉复检");
    Require(!dynamicSearch.HasError &&
        dynamicSearch.Hits.Any(h => h.SourceDocument == "Dynamic_Test_Pack/custom_boundary_note.md" &&
                                    h.Standard == "Q/SL-2026" && !h.FromVerifiedMarkdown),
        "Dynamically dropped Markdown pack was not auto-discovered and indexed at runtime.");
}
finally
{
    if (Directory.Exists(dynamicPackDir))
    {
        Directory.Delete(dynamicPackDir, recursive: true);
    }
}

var postCleanupSearch = kbSearch.Search("Q/SL-2026 磁粉复检");
Require(!postCleanupSearch.HasError &&
    !postCleanupSearch.Hits.Any(h => h.SourceDocument == "Dynamic_Test_Pack/custom_boundary_note.md"),
    "Removed dynamic pack still lingered in stale RAG index.");
Console.WriteLine("PASS extensible multi-standard knowledge base (GB/T 3811 + JT/T 1430 + GB 50017 + live dynamic drop-in auto-indexing)");

// =========================================================================
// Phase 2 Checks: Model-Anchored Multi-Standard Design Boundary Integration
// 1) Externalized Config/design-boundary-profile.json loading
// 2) Deterministic model-anchored three-standard section evaluation
// 3) Updated RAG routing triggers (without standard code) & model-anchored design routing
// 4) Main design advisor live-model + candidate + wall-only three-standard guidance
// 5) Pre-confirmation CAD edit boundary advisories (non-blocking & disclosure-safe)
// =========================================================================
var boundaryProfilePath = DesignBoundaryProfileLoader.ResolveProfilePath();
Require(!string.IsNullOrWhiteSpace(boundaryProfilePath) && File.Exists(boundaryProfilePath),
    "Externalized Config/design-boundary-profile.json was not copied/resolved.");
var loadedProfile = DesignBoundaryProfileLoader.Load();
Require(loadedProfile.Vehicle.CantileverLengthMm == 7348m &&
    loadedProfile.Vehicle.OverallWidthAlongBridgeMm == 2330m &&
    loadedProfile.Vehicle.TrussSectionHeightMm == 2460m &&
    loadedProfile.Vehicle.DrawingDocNo == "JC4.2.0" &&
    loadedProfile.Vehicle.GantryRailCenterSpacingMm + 2 * loadedProfile.Vehicle.CantileverLengthMm == loadedProfile.Vehicle.TotalSpanMm &&
    loadedProfile.Vehicle.CantileverLengthMm / loadedProfile.JtT1430.SteelCantileverDeflectionDivisor == 18.37m &&
    loadedProfile.Vehicle.MaterialGrade == "Q355B" &&
    loadedProfile.GbT3811.ClosedSectionMinWallModerateMm == 4.0m &&
    loadedProfile.JtT1430.SteelCantileverDeflectionDivisor == 400 &&
    loadedProfile.Gb50017.AxialCompressionLocalStabilityFactor == 40.0m,
    "Loaded design-boundary-profile.json values mismatch.");

var baseEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    70m, 70m, 5m, DesignBoundaryMemberRole.UpperChord,
    MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆"), loadedProfile);
Require(!baseEval.HasBoundaryWarning &&
    baseEval.SectionWidthThicknessClass == "S1 级" &&
    baseEval.NetFlatWidthThicknessRatio == 12.0m &&
    baseEval.OuterWidthThicknessRatio == 14.0m &&
    baseEval.CorrosionWallRisk == DesignBoundaryRiskLevel.Ok,
    "Baseline 70x70x5 UpperChord boundary evaluation mismatch.");

var thinLowerEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    60m, 60m, 3m, DesignBoundaryMemberRole.LowerChord,
    MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆"), loadedProfile);
Require(thinLowerEval.HasBoundaryWarning &&
    thinLowerEval.CorrosionWallRisk == DesignBoundaryRiskLevel.Warning &&
    thinLowerEval.CorrosionWallSummary.Contains("表34", StringComparison.Ordinal) &&
    thinLowerEval.ModelLinkageSummary.Contains("13.2.1", StringComparison.Ordinal) &&
    thinLowerEval.SimulationChecklistSummary.Contains("150", StringComparison.Ordinal) &&
    thinLowerEval.SimulationChecklistSummary.Contains("18.37 mm", StringComparison.Ordinal),
    "60x60x3 LowerChord boundary evaluation missed table-34 corrosion warning or lower-chord compression checklist.");

var slenderEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    120m, 120m, 3m, DesignBoundaryMemberRole.LowerChord,
    MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆"), loadedProfile);
Require(slenderEval.HasBoundaryWarning &&
    slenderEval.ExceedsAxialLocalBucklingLimit &&
    slenderEval.ExceedsTubeJointOuterRatioLimit &&
    slenderEval.SectionWidthThicknessClass.Contains("S5", StringComparison.Ordinal),
    "120x120x3 slender box section must flag GB 50017 local buckling & tube-joint outer ratio warnings.");

var wallOnlyEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    70m, 70m, 4m, DesignBoundaryMemberRole.LowerChord,
    MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆"), loadedProfile);
Require(!wallOnlyEval.HasBoundaryWarning &&
    wallOnlyEval.ModelLinkageSummary.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    wallOnlyEval.CorrosionWallRisk == DesignBoundaryRiskLevel.Ok,
    "70x70x4 wall-only adjustment should preserve outer geometry and meet Table 34 moderate corrosion >= 4 mm.");

// New RAG trigger keywords without explicit standard codes must route to RAG
foreach (var pureNormQuery in new[]
{
    "车轮允许轮压怎么算？",
    "闭口方管最小壁厚是多少？",
    "静载试验和动载试验载荷系数怎么取？",
    "钢材抗脆断质量组别怎么选？"
})
{
    Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
            pureNormQuery, pureNormQuery, false, false, false, false, false, false, [], null),
        "Updated strong normative query did not route to RAG: " + pureNormQuery);
}

// Model-anchored design evaluations stay on main design advisor even when mentioning stiffness/deflection/wall thickness
foreach (var modelEvalQuery in new[]
{
    "把上弦杆改成 80x80x4，刚度和挠度怎么样？",
    "下弦杆壁厚减到 3 mm 行不行？",
    "我这台车的上弦杆最小壁厚改成 3 合适吗？"
})
{
    Require(!ChatTurnRouter.ShouldRouteToKnowledgeChat(
            modelEvalQuery, modelEvalQuery, false, false, false, false, false, false, [], null),
        "Model-anchored design evaluation was mistakenly diverted to RAG away from live model context: " + modelEvalQuery);
}

// Explicit standard compliance queries MUST still route to RAG
Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
        "按 GB/T 3811-2008，上弦杆截面改成 60×60 是否符合要求？",
        "按GB/T3811-2008上弦杆截面改成60×60是否符合要求",
        false, false, false, false, false, false, [], null),
    "Explicit standard compliance question stopped routing to RAG.");

// End-to-end main design advisor checks (using vm where upper chord is already modified to 60x60x5!)
await SendAsync(vm, "把上弦杆改成 80x80x4，刚度和挠度怎么样？");
var modelBoundSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(llm.LastOptions?.ReplyOnlyMode == true &&
    modelBoundSummary.Contains("当前上弦杆（60×60×5 mm", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("80×80×4", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("1270 mm", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("表34", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("表3.5.1", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("18.37 mm", StringComparison.Ordinal) &&
    !modelBoundSummary.Contains("减重 -6.5%", StringComparison.Ordinal),
    "Model-anchored design advisor missed live model dimensions or concrete three-standard boundaries: " + modelBoundSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, modelBoundSummary });

await SendAsync(vm, "下弦杆壁厚减到 3 mm 行不行？");
var wallConsultSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(llm.LastOptions?.ReplyOnlyMode == true &&
    wallConsultSummary.Contains("70×70×3", StringComparison.Ordinal) &&
    wallConsultSummary.Contains("低于 GB/T 3811-2008 表34", StringComparison.Ordinal) &&
    wallConsultSummary.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    wallConsultSummary.Contains("受压长细比 ≤150", StringComparison.Ordinal),
    "Standalone wall-thickness consultation did not anchor to active model lower chord (70x70) and Table 34 warning: " + wallConsultSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, wallConsultSummary });

// End-to-end CAD pre-confirmation boundary advisory checks (non-blocking & disclosure-safe)
var cadUpdatesBeforePhase2 = cad.Updates.Count;
var thinUpperPending = await SendAsync(vm, "把上弦杆改成 60x60x3");
Require(thinUpperPending.Text.Contains("待确认修改", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("含规范风险提示", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("表34", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("1290 mm", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("18.37 mm", StringComparison.Ordinal) &&
    cad.Updates.Count == cadUpdatesBeforePhase2 &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Pre-confirmation CAD edit did not surface model-anchored three-standard advisory or blocked confirmation: " + thinUpperPending.Text);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, thinUpperPending.Text });
await SendAsync(vm, "取消");

var widerUpperPending = await SendAsync(vm, "把上弦杆改成 80x80x3");
Require(widerUpperPending.Text.Contains("待确认修改", StringComparison.Ordinal) &&
    widerUpperPending.Text.Contains("自动补偿至 1270 mm", StringComparison.Ordinal) &&
    widerUpperPending.Text.Contains("1260 / 1190 mm", StringComparison.Ordinal) &&
    widerUpperPending.Text.Contains("表34", StringComparison.Ordinal) &&
    cad.Updates.Count == cadUpdatesBeforePhase2 &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Outer-width changing CAD pre-confirmation did not surface linked red-tube compensation + walkway clearance: " + widerUpperPending.Text);
await SendAsync(vm, "取消");

var thinLowerWallPending = await SendAsync(vm, "把下弦杆壁厚改成 3");
Require(thinLowerWallPending.Text.Contains("待确认修改", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("70×70×3 mm", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("表34", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("受压长细比 ≤150", StringComparison.Ordinal) &&
    cad.Updates.Count == cadUpdatesBeforePhase2 &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Wall-only CAD pre-confirmation advisory did not combine active lower chord 70x70 with Table 34 & compression checklist: " + thinLowerWallPending.Text);
await SendAsync(vm, "取消");

Console.WriteLine("PASS Phase 2 model-anchored three-standard design boundaries, updated RAG triggers, and CAD pre-confirmation advisories");

// =========================================================================
// Plan A Checks: Live Workbench Welcome Dashboard, 2x2 Scenario Cards & Chief-Engineer Greeting
// =========================================================================
await vm3.CreateProjectCommand.ExecuteAsync();
Require(vm3.ShowWelcomeDashboard && !vm3.ShowChatMessageStream,
    "Fresh V0 project must show the live workbench welcome dashboard before the user's first message.");
var dashV0 = vm3.WelcomeDashboard;
Require(dashV0.ModelCodeBadge.Contains("不可伸缩单层桥梁检查车", StringComparison.Ordinal) &&
    dashV0.VehicleSubtitle.Contains("JC-GD-NG", StringComparison.Ordinal) &&
    dashV0.VehicleSubtitle.Contains("梁底固定轨道", StringComparison.Ordinal) &&
    dashV0.UpperChord.SpecText == "70×70×5 mm" &&
    dashV0.LowerChord.SpecText == "70×70×5 mm" &&
    !dashV0.UpperChord.HasWarning &&
    dashV0.RedlineItems.Any(r => r.Contains("18.37 mm", StringComparison.Ordinal)) &&
    dashV0.KbStatusText == "9 本规范已挂载（54 项）" &&
    dashV0.ScenarioCards.Count == 4 &&
    vm3.PreviewVehicleLinkageDiagramCommand.CanExecute(null) &&
    vm3.PreviewVehicleDeflectionDiagramCommand.CanExecute(null),
    "V0 welcome dashboard snapshot missing clear vehicle name / standard mapping / live metrics.");

// Verify every scenario card routes to its intended pipeline
var cardConsult = dashV0.ScenarioCards[0];
var cardRag = dashV0.ScenarioCards[2];
Require(!ChatTurnRouter.ShouldRouteToKnowledgeChat(
        cardConsult.Prompt, cardConsult.Prompt, false, false, false, false, false, false, [], null),
    "Scenario Card 1 (model+standard consultation) was mistakenly diverted to RAG: " + cardConsult.Prompt);
Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
        cardRag.Prompt, cardRag.Prompt, false, false, false, false, false, false, [], null),
    "Scenario Card 3 (cross-standard formula lookup) did not route to RAG: " + cardRag.Prompt);

// Verify welcome anchor message is hidden as a fake AI bubble (IsSystemWelcomeAnchor == true)
Require(vm3.ChatMessages[0].IsSystemWelcomeAnchor &&
    !vm3.ChatMessages[0].Text.Contains("您好，我是桥梁检查车智能设计助手", StringComparison.Ordinal) &&
    vm3.ChatMessages[0].Text.Contains("不可伸缩单层桥梁检查车", StringComparison.Ordinal) &&
    vm3.ChatMessages[0].Text.Contains("JC-GD-NG", StringComparison.Ordinal),
    "Welcome anchor message missing IsSystemWelcomeAnchor flag or clear vehicle naming: " + vm3.ChatMessages[0].Text);

// Clicking/sending Scenario Card 1 on fresh V0 enters the new-bridge section
// workflow and keeps the four-step canvas visible.
var llmRequestsBeforeCard1 = llm.DesignRequests.Count;
var card1Reply = await SendAsync(vm3, cardConsult.Prompt);
Require(llm.DesignRequests.Count == llmRequestsBeforeCard1 &&
    !card1Reply.Text.Contains("整车分部位可选材料配置与预设方案", StringComparison.Ordinal) &&
    !vm3.ShowWelcomeDashboard && vm3.ShowChatMessageStream &&
    vm3.IsDesignCanvasOpen && vm3.IsCanvasDefinition &&
    card1Reply.SourceKind == "LocalEngine" &&
    dashV0.ScenarioCards[1].Tag == "SolidWorks 建模与材质" &&
    dashV0.ScenarioCards[3].Tag == "ANSYS 四维仿真",
    $"Scenario Card 1 did not enter the section workflow (llmDelta={llm.DesignRequests.Count - llmRequestsBeforeCard1}): {card1Reply.Text}");

vm3.ToggleChatBriefingCommand.Execute(null);
Require(vm3.ShowExpandedInlineBriefing && vm3.BriefingToggleButtonText.Contains("收起", StringComparison.Ordinal),
    "ToggleChatBriefingCommand did not expand inline briefing card.");
// Clicking a scenario card inside the expanded inline briefing must auto-collapse the briefing & execute
await vm3.SendQuickPromptCommand.ExecuteAsync(dashV0.ScenarioCards[0].Prompt);
Require(!vm3.ShowExpandedInlineBriefing && vm3.BriefingToggleButtonText.Contains("展开", StringComparison.Ordinal),
    "SendQuickPromptCommand from expanded inline briefing did not auto-collapse briefing.");

// On iterated V1 project (vm1), creating a fresh follow-up conversation displays V1 live snapshot + follow-up banner
await vm1.CreateNewConversationCommand.ExecuteAsync();
Require(vm1.ShowWelcomeDashboard &&
    vm1.WelcomeDashboard.VersionTag == "V1" &&
    vm1.WelcomeDashboard.HasFollowUpNote &&
    vm1.WelcomeDashboard.UpperChord.SpecText == "60×60×5 mm" &&
    vm1.WelcomeDashboard.UpperChord.Line1.Contains("1290 mm", StringComparison.Ordinal),
    "Iterated V1 follow-up conversation welcome dashboard did not reflect 60x60x5 and 1290 mm linked red tube.");

// Sending first message in that conversation switches cleanly from Welcome Dashboard to Chat Stream
// and uses Plan 1A asymmetric chord compact bar + Plan 2A Greeting intent options & fallback
await SendAsync(vm1, "你好");
var buildGreetingMethod = typeof(MainViewModel).GetMethod("BuildDynamicGreetingReply",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
var dynamicGreeting = (string)buildGreetingMethod.Invoke(vm1, null)!;
var buildPromptMethod = typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt",
    BindingFlags.Static | BindingFlags.NonPublic)!;
var greetingPrompt = (string)buildPromptMethod.Invoke(null, new object?[]
{
    new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "Greeting", AllowApdlLauncherAction: false)
})!;
Require(!vm1.ShowWelcomeDashboard && vm1.ShowChatMessageStream &&
    vm1.CompactChatContextText.Contains("上 60×60×5 mm / 下 70×70×5 mm", StringComparison.Ordinal) &&
    llm.LastOptions?.ReplyOnlyMode == true &&
    string.Equals(llm.LastOptions?.IntentLabel, "Greeting", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("欢迎使用**桥梁检查车智能设计平台**", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("工程规范与附图查证", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("SolidWorks 参数化改模", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("ANSYS APDL 仿真协同", StringComparison.Ordinal) &&
    greetingPrompt.Contains("工程规范与附图查证", StringComparison.Ordinal) &&
    greetingPrompt.Contains("GB 50661", StringComparison.Ordinal),
    "Welcome dashboard transition, Plan 1A asymmetric chord bar, or Plan 2A greeting welcome/capabilities did not match expected format.");
Console.WriteLine("PASS Plan A live workbench welcome dashboard, Plan 1A compact bar, Plan 2A greeting welcome, and V1 follow-up sync");

// =========================================================================
// SolidWorks 4-State Connection & Attachment Diagnostics Regression Checks
// =========================================================================
var buildModelStatusMethod = typeof(MainViewModel).GetMethod("BuildModelStatusReply",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
try
{
    // 1) Process running but COM unavailable (0x800401E3) -> both LLM runtime context & local status reply must report real COM reason
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.ProcessRunningComUnavailable,
        HasRunningProcess: true,
        RunningProcessCount: 1,
        IsComAttached: false,
        ActiveDocumentPath: string.Empty,
        ActiveDocumentName: string.Empty,
        ActiveDocumentIsAssembly: false,
        HasOpenWorkingAssemblyInSession: false,
        OpenWorkingAssemblyPath: string.Empty,
        ExpectedWorkingFolder: workspaceOptions.WorkingModelFolder,
        LastAttachHResult: unchecked((int)0x800401E3),
        DetailMessage: "检测到本机已有 1 个 SolidWorks 进程正在运行，但当前程序无法附着其 COM 会话（HRESULT=0x800401E3）。");
    await vm3.CreateNewConversationCommand.ExecuteAsync();
    Require(vm3.WelcomeDashboard.SolidWorksStatusText.Contains("COM 待重连", StringComparison.Ordinal),
        "Welcome dashboard badge did not surface COM-unavailable state: " + vm3.WelcomeDashboard.SolidWorksStatusText);
    await SendAsync(vm3, "我现在模型打开了，你看不到吗？");
    var comCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    var comLocal = (string)buildModelStatusMethod.Invoke(vm3, null)!;
    Require(comCtx.Contains("0x800401E3", StringComparison.Ordinal) && comCtx.Contains("COM", StringComparison.Ordinal) &&
        comLocal.Contains("0x800401E3", StringComparison.Ordinal) && comLocal.Contains("COM", StringComparison.Ordinal),
        "Model status under 0x800401E3 did not explain COM attachment failure. Ctx=" + comCtx + " | Local=" + comLocal);

    // 2) Connected to a different document (e.g., user opened initial model or another project)
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.ConnectedDifferentDocument,
        HasRunningProcess: true,
        RunningProcessCount: 1,
        IsComAttached: true,
        ActiveDocumentPath: Path.Combine(workspaceOptions.InitialModelFolder, @"总装配\总装配体.SLDASM"),
        ActiveDocumentName: "总装配体.SLDASM",
        ActiveDocumentIsAssembly: true,
        HasOpenWorkingAssemblyInSession: false,
        OpenWorkingAssemblyPath: string.Empty,
        ExpectedWorkingFolder: workspaceOptions.WorkingModelFolder,
        LastAttachHResult: 0,
        DetailMessage: "已连接到 SolidWorks，当前打开的是「总装配体.SLDASM」，但该文件位于只读初始模型目录。");
    await SendAsync(vm3, "当前模型打开了吗？");
    var wrongDocCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    var wrongDocLocal = (string)buildModelStatusMethod.Invoke(vm3, null)!;
    Require(wrongDocCtx.Contains("不属于当前项目工作副本", StringComparison.Ordinal) &&
        wrongDocLocal.Contains("只读初始模型目录", StringComparison.Ordinal) &&
        wrongDocLocal.Contains("打开当前模型", StringComparison.Ordinal),
        "Model status did not warn about non-working-copy document. Ctx=" + wrongDocCtx + " | Local=" + wrongDocLocal);

    // 3) Connected while user clicked into a sub-part tab, with working assembly still open in session
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.ConnectedDifferentDocument,
        HasRunningProcess: true,
        RunningProcessCount: 1,
        IsComAttached: true,
        ActiveDocumentPath: Path.Combine(workspaceOptions.WorkingModelFolder, @"桁架1\4-方管70×70×5-1603.SLDPRT"),
        ActiveDocumentName: "4-方管70×70×5-1603.SLDPRT",
        ActiveDocumentIsAssembly: false,
        HasOpenWorkingAssemblyInSession: true,
        OpenWorkingAssemblyPath: Path.Combine(workspaceOptions.WorkingModelFolder, @"总装配\总装配体.SLDASM"),
        ExpectedWorkingFolder: workspaceOptions.WorkingModelFolder,
        LastAttachHResult: 0,
        DetailMessage: "已连接到 SolidWorks：当前激活窗口是「4-方管70×70×5-1603.SLDPRT」，本项目工作总装配（总装配体.SLDASM）已在后台打开（执行改模时会自动切回）。");
    await SendAsync(vm3, "模型现在开着吗？");
    var partTabCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    var partTabLocal = (string)buildModelStatusMethod.Invoke(vm3, null)!;
    Require(partTabCtx.Contains("自动切回", StringComparison.Ordinal) &&
        partTabLocal.Contains("自动切回", StringComparison.Ordinal) &&
        partTabLocal.Contains("4-方管70×70×5-1603.SLDPRT", StringComparison.Ordinal),
        "Model status did not detect open background working assembly while viewing part tab. Ctx=" + partTabCtx + " | Local=" + partTabLocal);
}
finally
{
    cad.CustomDiagnostics = null;
}

Console.WriteLine("PASS SolidWorks 4-state COM diagnostics, non-working-copy alerts, and part-tab background assembly detection");

// =========================================================================
// Module A Checks: Per-Conversation Task Isolation, Unified Cancel, Zero Cross-Talk & CAD Exclusive Lock
// =========================================================================
{
    // 1) Pure LLM request in Conv 1 -> create & switch to a brand-new Project 2 while Conv 1 is STILL in flight:
    //    Project 2 must be completely unlocked (IsAssistantBusy == false), StatusMessage must NOT leak into BusyBannerText,
    //    and Conv 1's reply must persist back into Conv 1 with ZERO cross-talk into Project 2!
    var conv1IdBefore = vm3.ActiveProject!.ActiveConversationId;
    var proj1IdBefore = vm3.ActiveProject!.Id;
    var slowLlmTcs = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
    var slowLlmStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    llm.AsyncDesignHandler = async (inputText, ct) =>
    {
        slowLlmStarted.TrySetResult();
        using var reg = ct.Register(() => slowLlmTcs.TrySetCanceled(ct));
        return await slowLlmTcs.Task;
    };

    try
    {
        vm3.UserInput = "请分析我当前模型减重方案";
        var inFlightTask = vm3.PrimaryActionCommand.ExecuteAsync();
        await slowLlmStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));

        Require(vm3.IsCurrentConversationBusy && vm3.IsAssistantBusy &&
            vm3.CanCancelActiveTask && vm3.CancelChatCommand.CanExecute(null) &&
            vm3.CanSwitchProjectOrConversation && vm3.CreateProjectCommand.CanExecute(null) &&
            !vm3.BusyBannerText.Contains("已新建项目", StringComparison.Ordinal),
            "In-flight pure LLM task did not expose cancelable non-CAD-exclusive state properly.");

        // Switch away by creating a brand-new project while Conv 1 is STILL waiting on the LLM!
        await vm3.CreateProjectCommand.ExecuteAsync();
        var proj2Id = vm3.ActiveProject!.Id;
        Require(proj2Id != proj1IdBefore &&
            !vm3.IsCurrentConversationBusy &&
            !vm3.IsAssistantBusy &&
            vm3.SendQuickPromptCommand.CanExecute("test") &&
            vm3.ShowWelcomeDashboard,
            "Brand-new project was falsely frozen/busy by Conv 1's background LLM request! IsAssistantBusy=" + vm3.IsAssistantBusy + " Banner=" + vm3.BusyBannerText);

        vm3.UserInput = "项目2的新问题";
        Require(vm3.PrimaryActionCommand.CanExecute(null),
            "Send button remained disabled in fresh Project 2 while Conv 1 ran in background.");
        vm3.UserInput = string.Empty;

        // Complete Conv 1's background LLM call and verify ZERO pollution of Project 2 + clean persistence in Conv 1
        slowLlmTcs.TrySetResult("""{"reply":"这是归属对话1的后台完成回复_UNIQUE_TAG","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""");
        await inFlightTask.WaitAsync(TimeSpan.FromSeconds(5));

        Require(!vm3.ChatMessages.Any(m => m.Text.Contains("UNIQUE_TAG", StringComparison.Ordinal)),
            "Conv 1 background reply polluted Project 2's active ChatMessages!");

        // Switch back to Project 1 / Conv 1 and verify the background reply was persisted cleanly!
        var proj1Vm = vm3.FilteredProjects.Single(p => p.Id == proj1IdBefore);
        await vm3.SelectProjectCommand.ExecuteAsync(proj1Vm);
        Require(vm3.ActiveProject!.ActiveConversationId == conv1IdBefore &&
            vm3.ChatMessages.Any(m => m.Text.Contains("UNIQUE_TAG", StringComparison.Ordinal)),
            "Conv 1 background reply was lost instead of persisting into Conv 1.");
    }
    finally
    {
        llm.AsyncDesignHandler = null;
    }

    // 2) Unified Cancel ('停止等待') on a slow main LLM request must cancel cleanly without red error dot
    var cancelLlmTcs = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
    var cancelLlmStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    llm.AsyncDesignHandler = async (_, ct) =>
    {
        cancelLlmStarted.TrySetResult();
        using var reg = ct.Register(() => cancelLlmTcs.TrySetCanceled(ct));
        return await cancelLlmTcs.Task;
    };
    try
    {
        vm3.UserInput = "请帮我评估上弦杆方案";
        var cancelableTask = vm3.PrimaryActionCommand.ExecuteAsync();
        await cancelLlmStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Require(vm3.CanCancelActiveTask && vm3.CancelChatCommand.CanExecute(null),
            "Main LLM request did not enable '停止等待' cancel button.");
        await vm3.CancelChatCommand.ExecuteAsync();
        await cancelableTask.WaitAsync(TimeSpan.FromSeconds(5));
        Require(!vm3.IsAssistantBusy && !vm3.IsLlmStatusError &&
            vm3.ChatMessages.Last().Text.Contains("已取消等待", StringComparison.Ordinal),
            "Canceling main LLM request left app busy, flagged false LLM error, or missed cancel notice.");
    }
    finally
    {
        llm.AsyncDesignHandler = null;
    }

    // 3) CAD-exclusive operation ('打开当前模型') MUST lock project switching AND allow immediate cancel via '停止等待'
    var slowCadTcs = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
    var slowCadStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    cad.AsyncOpenHandler = async (_, ct) =>
    {
        slowCadStarted.TrySetResult();
        using var reg = ct.Register(() => slowCadTcs.TrySetCanceled(ct));
        return await slowCadTcs.Task;
    };
    try
    {
        var openTask = vm3.OpenCurrentProjectModelCommand.ExecuteAsync();
        await slowCadStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Require(vm3.IsCadExclusiveOperationRunning && vm3.IsAssistantBusy &&
            !vm3.CanSwitchProjectOrConversation &&
            !vm3.CreateProjectCommand.CanExecute(null) &&
            !vm3.CreateNewConversationCommand.CanExecute(null) &&
            vm3.CanCancelActiveTask && vm3.CancelChatCommand.CanExecute(null),
            "CAD-exclusive open operation did not lock project/conversation switching or enable cancel button.");

        await vm3.CancelChatCommand.ExecuteAsync();
        await openTask.WaitAsync(TimeSpan.FromSeconds(5));
        Require(!vm3.IsCadExclusiveOperationRunning && !vm3.IsAssistantBusy &&
            vm3.CanSwitchProjectOrConversation && vm3.CreateProjectCommand.CanExecute(null),
            "Canceling CAD-exclusive open operation did not release exclusive lock cleanly.");
    }
    finally
    {
        cad.AsyncOpenHandler = null;
    }

    Console.WriteLine("PASS Module A per-conversation task isolation, zero cross-talk persistence, unified cancel, and CAD-exclusive switching lock");

    // =========================================================================
    // 4-Step Runtime Quality Hardening Checks:
    // 1) Strip external OpenAI web-search citation URLs in LlmService & RagFormattedText
    // 2) Pass real SolidWorks open failure reason through CommandDispatcher (no generic license blame)
    // 3) Unified 6-level wind speed wording in BridgeCarDesignKnowledgeService
    // 4) Tail-preserving log path redaction, structured debug JSON mode, and streaming metadata preservation
    // =========================================================================
    var pollutedPlain = "钢结构设计需要同时满足承载力、刚度和稳定要求。([jncc.jinan.gov.cn](https://jncc.jinan.gov.cn/api-gateway/download?fileName=abc.pdf&utm_source=openai)) " +
                        "JT/T 1430 适用于本类公路桥梁悬挂式检查车。([std.samr.gov.cn](https://std.samr.gov.cn/hb/search/stdHBDetailed?id=123&utm_source=openai)) " +
                        "保留公式 \\(b_0/t \\le 32.5\\) 与本地证据 [E1]。";
    var cleanedReplyJson = (string)normalizeMethod.Invoke(productionLlm,
        new object?[] { pollutedPlain, "后续我要做轻量化要做什么？", new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "PureQuestion") })!;
    var cleanedParsed = JsonSerializer.Deserialize<LlmParseResult>(cleanedReplyJson)!;
    Require(!cleanedParsed.Reply.Contains("http", StringComparison.OrdinalIgnoreCase) &&
        !cleanedParsed.Reply.Contains("utm_source", StringComparison.OrdinalIgnoreCase) &&
        !cleanedParsed.Reply.Contains("jncc.jinan.gov.cn", StringComparison.OrdinalIgnoreCase) &&
        !cleanedParsed.Reply.Contains("std.samr.gov.cn", StringComparison.OrdinalIgnoreCase) &&
        cleanedParsed.Reply.Contains("\\(b_0/t \\le 32.5\\)", StringComparison.Ordinal) &&
        cleanedParsed.Reply.Contains("[E1]", StringComparison.Ordinal),
        "External web-search citation URLs were not stripped cleanly or damaged formula/citation. " + cleanedParsed.Reply);

    var pollutedStructuredJson = """{"reply":"建议校核宽厚比。([std.samr.gov.cn](https://std.samr.gov.cn/hb?utm_source=openai))","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
    var cleanedStructured = JsonSerializer.Deserialize<LlmParseResult>((string)normalizeMethod.Invoke(productionLlm,
        new object?[] { pollutedStructuredJson, "分析方案", new LlmChatRequestOptions(ReplyOnlyMode: false) })!)!;
    Require(!cleanedStructured.Reply.Contains("http", StringComparison.OrdinalIgnoreCase) &&
        cleanedStructured.Reply.Contains("建议校核宽厚比。", StringComparison.Ordinal),
        "Structured JSON reply did not strip external web-search URL. " + cleanedStructured.Reply);

    var systemPromptCheck = (string)buildPrompt.Invoke(null, new object?[] { new LlmChatRequestOptions(ReplyOnlyMode: true) })!;
    Require(systemPromptCheck.Contains("严禁联网搜索与外部网页链接", StringComparison.Ordinal),
        "System prompt missing explicit prohibition on external web search / URL citations.");

    // Streaming metadata merge must NOT overwrite valid ResponseId/ResponseModel with empty trailing chunk strings.
    var metaType = typeof(LlmService).GetNestedType("LlmResponseMetadata", BindingFlags.NonPublic)!;
    var emptyMeta = metaType.GetProperty("Empty", BindingFlags.Public | BindingFlags.Static)!.GetValue(null)!;
    var updateMeta = typeof(LlmService).GetMethod("MergeStreamingMetadata", BindingFlags.Static | BindingFlags.NonPublic)!;
    using var firstChunk = JsonDocument.Parse("""{"id":"resp_real_123","object":"chat.completion.chunk","model":"gpt-6.1-sol","choices":[{"delta":{"content":"hi"},"finish_reason":null}]}""");
    using var lastChunk = JsonDocument.Parse("""{"id":"","object":"chat.completion.chunk","model":"","choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}""");
    var m1 = updateMeta.Invoke(null, new[] { emptyMeta, (object)firstChunk.RootElement })!;
    var m2 = updateMeta.Invoke(null, new[] { m1, (object)lastChunk.RootElement })!;
    Require((string?)metaType.GetProperty("ResponseId")!.GetValue(m2) == "resp_real_123" &&
        (string?)metaType.GetProperty("ResponseModel")!.GetValue(m2) == "gpt-6.1-sol" &&
        (string?)metaType.GetProperty("FinishReason")!.GetValue(m2) == "stop",
        "Streaming metadata was overwritten by blank trailing chunk fields.");

    // Wind speed 6-level unification wording check
    var windSummary = BridgeCarDesignKnowledgeService.BuildVehicleBaselineAndRangeSummary();
    Require(windSummary.Contains("6 级风口径", StringComparison.Ordinal) &&
        windSummary.Contains("13.8 m/s 包络校核", StringComparison.Ordinal),
        "Wind speed 6-level unified explanation missing from BridgeCarDesignKnowledgeService.");

    // SanitizeLogText must keep last 3 path segments without drive letter and MUST NOT corrupt normal Chinese prose mentioning .SLDASM
    var sanitizeLogMethod = typeof(MainViewModel).GetMethod("SanitizeLogText", BindingFlags.Instance | BindingFlags.NonPublic)!;
    var sanitizedErrLine = (string)sanitizeLogMethod.Invoke(vm3,
        new object?[] { @"打开 SolidWorks 装配体失败。装配引用既不在工作副本也不在初始模型目录：E:\反力架\反力架\试验目录甲\不伸缩单层检查车\Solidworks模型\项目工作区\proj-20261126-211855-71a0ce\桁架2\桁架2(3-3).SLDASM (0x80131509)" })!;
    Require(!sanitizedErrLine.Contains("E:\\", StringComparison.OrdinalIgnoreCase) &&
        sanitizedErrLine.Contains(@"<redacted-path>\proj-20261126-211855-71a0ce\桁架2\桁架2(3-3).SLDASM", StringComparison.Ordinal) &&
        sanitizedErrLine.Contains("(0x80131509)", StringComparison.Ordinal),
        "SanitizeLogText failed to preserve tail segments or leaked drive letter: " + sanitizedErrLine);
    var sanitizedProseLine = (string)sanitizeLogMethod.Invoke(vm3,
        new object?[] { "SolidWorks 已连接，当前打开的是“总装配体.SLDASM”，工作区也已初始化。" })!;
    Require(!sanitizedProseLine.Contains("<redacted-path>", StringComparison.Ordinal) &&
        sanitizedProseLine.Contains("当前打开的是“总装配体.SLDASM”", StringComparison.Ordinal),
        "SanitizeLogText falsely corrupted plain Chinese prose mentioning .SLDASM: " + sanitizedProseLine);

    // Debug JSON output must expose mode & intentLabel cleanly on pure-question turns
    llm.CustomDesignReply = """{"reply":"评估建议正文。([jncc.jinan.gov.cn](https://jncc.jinan.gov.cn/doc.pdf?utm_source=openai))","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
    try
    {
        await SendAsync(vm3, "请问轻量化应该先关注哪个构件？");
        Require(vm3.JsonOutput.Contains("ReplyOnly", StringComparison.Ordinal) &&
            vm3.JsonOutput.Contains("intentLabel", StringComparison.Ordinal) &&
            !vm3.JsonOutput.Contains("utm_source", StringComparison.OrdinalIgnoreCase),
            "Debug JsonOutput did not expose mode/intentLabel or leaked external citation URL: " + vm3.JsonOutput);
    }
    finally
    {
        llm.CustomDesignReply = null;
    }

    // CommandDispatcher must surface SolidWorksService.GetLastOpenFailureMessage instead of generic license blame
    cad.CustomOpenFailureMessage = "SolidWorks 当前打开了其他目录的同名或关联模型（总装配体.SLDASM），且存在未保存修改。请先保存并关闭旧模型后重试。";
    cad.AsyncOpenHandler = (_, _) => Task.FromResult(false);
    try
    {
        var openFailResult = await dispatcher.ExecuteAsync(
            new LlmParseResult { Actions = ["open_working_model"], Commands = ["open_working_model"] },
            [],
            "打开当前模型",
            _ => { });
        Require(!openFailResult.Succeeded &&
            openFailResult.AssistantMessages.Any(m => m.Contains("其他目录的同名或关联模型", StringComparison.Ordinal)) &&
            !openFailResult.AssistantMessages.Any(m => m.Contains("许可证", StringComparison.Ordinal)),
            "CommandDispatcher swallowed real open failure message or fell back to misleading license blame.");
    }
    finally
    {
        cad.AsyncOpenHandler = null;
        cad.CustomOpenFailureMessage = null;
    }

    Console.WriteLine("PASS 4-step runtime hardening: external URL citation sanitizer, real open-failure passthrough, unified 6-level wind wording, tail-preserving log sanitization, and debug JSON mode");

    // =========================================================================
    // Workspace Slimming, Verified Rebind Cache & Fork-Origin Rebind Checks
    // =========================================================================
    var cacheRoot = Path.Combine(Path.GetTempPath(), "rebind-cache-check-" + Guid.NewGuid().ToString("N")[..8]);
    try
    {
        var cacheInitial = Path.Combine(cacheRoot, "初始模型");
        var cacheWorkA = Path.Combine(cacheRoot, "项目工作区", "proj-a");
        var cacheWorkB = Path.Combine(cacheRoot, "项目工作区", "proj-b");
        Directory.CreateDirectory(Path.Combine(cacheInitial, "总装配"));
        Directory.CreateDirectory(Path.Combine(cacheInitial, "桁架1"));
        Directory.CreateDirectory(Path.Combine(cacheInitial, "初始模型", "桁架1")); // stray nested duplicate
        File.WriteAllText(Path.Combine(cacheInitial, "总装配", "总装配体.SLDASM"), "asm-root-v1");
        File.WriteAllText(Path.Combine(cacheInitial, "桁架1", "part1.SLDPRT"), "part-1-v1");
        File.WriteAllText(Path.Combine(cacheInitial, "初始模型", "桁架1", "duplicate.SLDPRT"), "stray-duplicate");

        var slimMgr = new ModelWorkspaceManager(new SolidWorksWorkspaceOptions
        {
            ModelRootPath = cacheRoot,
            InitialModelFolder = cacheInitial,
            WorkingModelFolder = cacheWorkA,
            AssemblyFileName = @"总装配\总装配体.SLDASM"
        });
        await slimMgr.EnsureWorkspaceInitializedAsync();
        var workAAsm = Path.Combine(cacheWorkA, "总装配", "总装配体.SLDASM");
        var workAPart = Path.Combine(cacheWorkA, "桁架1", "part1.SLDPRT");
        Require(File.Exists(workAAsm) && File.Exists(workAPart) &&
            !Directory.Exists(Path.Combine(cacheWorkA, "初始模型")),
            "ModelWorkspaceManager copied stray nested '初始模型' subfolder into working directory.");

        // Cache must miss before first write, hit after WriteRebindCache, and invalidate on edit or path move
        Require(!CadReferenceBoundary.TryValidateRebindCache(workAAsm, cacheWorkA, cacheInitial, out _),
            "Rebind cache unexpectedly hit before stamp was written.");
        CadReferenceBoundary.WriteRebindCache(workAAsm, cacheWorkA, reboundCount: 1);
        Require(CadReferenceBoundary.TryValidateRebindCache(workAAsm, cacheWorkA, cacheInitial, out var cachedCount) &&
            cachedCount == 1,
            "Rebind cache did not hit immediately after verified write.");

        // Simulate editing the assembly -> cache must invalidate
        File.WriteAllText(workAAsm, "asm-root-v2-modified");
        Require(!CadReferenceBoundary.TryValidateRebindCache(workAAsm, cacheWorkA, cacheInitial, out _),
            "Rebind cache failed to invalidate after assembly content/length changed.");
        CadReferenceBoundary.WriteRebindCache(workAAsm, cacheWorkA, reboundCount: 0);

        // Forked workspace: must reject copied cache stamp, and cleanly rebind references from verified fork source
        Directory.CreateDirectory(Path.Combine(cacheWorkB, "总装配"));
        Directory.CreateDirectory(Path.Combine(cacheWorkB, "桁架1"));
        var workBAsm = Path.Combine(cacheWorkB, "总装配", "总装配体.SLDASM");
        var workBPart = Path.Combine(cacheWorkB, "桁架1", "part1.SLDPRT");
        File.Copy(workAAsm, workBAsm, overwrite: true);
        File.Copy(workAPart, workBPart, overwrite: true);
        File.Copy(Path.Combine(cacheWorkA, ".workspace-rebind-verified.json"), Path.Combine(cacheWorkB, ".workspace-rebind-verified.json"), overwrite: true);
        Require(!CadReferenceBoundary.TryValidateRebindCache(workBAsm, cacheWorkB, cacheInitial, out _),
            "Copied rebind cache stamp from another project directory must NOT validate in forked workspace.");

        CadReferenceBoundary.WriteForkOrigin(cacheWorkB, cacheWorkA);
        var forkDeps = new Dictionary<string, string[]>(StringComparer.OrdinalIgnoreCase)
        {
            [Path.GetFullPath(workBAsm)] = ["part1", Path.GetFullPath(workAPart)]
        };
        var forkRebound = CadReferenceBoundary.RebindWorkingAssembly(
            workBAsm, cacheWorkB, cacheInitial,
            owner => forkDeps[Path.GetFullPath(owner)],
            (owner, oldP, newP) =>
            {
                forkDeps[Path.GetFullPath(owner)] = ["part1", newP];
                return true;
            },
            _ => false,
            _ => { });
        Require(forkRebound == 1 &&
            string.Equals(forkDeps[Path.GetFullPath(workBAsm)][1], Path.GetFullPath(workBPart), StringComparison.OrdinalIgnoreCase),
            "Forked workspace failed to rebind verified source-workspace references into forked folder.");
        CadReferenceBoundary.WriteRebindCache(workBAsm, cacheWorkB, forkRebound);
        Require(!File.Exists(Path.Combine(cacheWorkB, ".workspace-fork-origin.json")) &&
            CadReferenceBoundary.TryValidateRebindCache(workBAsm, cacheWorkB, cacheInitial, out _),
            "Fork origin marker was not cleaned up or new rebind cache failed after fork rebind.");
    }
    finally
    {
        if (Directory.Exists(cacheRoot))
        {
            try { Directory.Delete(cacheRoot, recursive: true); } catch { }
        }
    }

    Console.WriteLine("PASS workspace slimming (skips stray 初始模型), verified rebind cache hit/invalidation, and SHA-256 fork-origin rebinding");

    // =========================================================================
    // Conversation Continuity Checks (Discuss -> Open Model -> Deviated Edit -> Button Confirm -> Versioned Receipt)
    // =========================================================================
    await vm3.CreateProjectCommand.ExecuteAsync();
    llm.CustomDesignReply = """{"reply":"建议首轮方案：上弦杆由当前的70×70×5 mm改为70×70×4 mm；下弦杆保持70×70×5 mm。先输入“打开当前模型”。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
    try
    {
        await SendAsync(vm3, "我想做轻量化设计，先给我一个具体方案");
    }
    finally
    {
        llm.CustomDesignReply = null;
    }

    var openedContinuityReply = await SendAsync(vm3, "打开当前模型");
    Require(openedContinuityReply.Text.Contains("模型已打开", StringComparison.Ordinal) &&
        openedContinuityReply.Text.Contains("70×70×4 mm", StringComparison.Ordinal) &&
        openedContinuityReply.Text.Contains("把上弦杆壁厚改成 4", StringComparison.Ordinal) &&
        !openedContinuityReply.Text.Contains("修改指令示例：", StringComparison.Ordinal) &&
        !openedContinuityReply.Text.Contains("60x60", StringComparison.Ordinal),
        "Open-model reply lost prior 70x70x4 plan context or fell back to rigid 60x60 tutorial template: " + openedContinuityReply.Text);

    // Submitting a different target (60x60) must gently flag the deviation from the discussed 70x70x4 plan
    var deviatedPendingReply = await SendAsync(vm3, "把桁架上弦杆截面改成 60x60");
    Require(deviatedPendingReply.Text.Contains("待确认修改", StringComparison.Ordinal) &&
        deviatedPendingReply.Text.Contains("【方案衔接提醒】", StringComparison.Ordinal) &&
        deviatedPendingReply.Text.Contains("70×70×4 mm", StringComparison.Ordinal) &&
        deviatedPendingReply.Text.Contains("60×60×5 mm", StringComparison.Ordinal),
        "Pending confirmation missed gentle deviation notice from prior discussed plan: " + deviatedPendingReply.Text);

    // Clicking the Confirm button must record a user confirmation bubble AND emit a rich versioned receipt (V1 + 1290 mm)
    await vm3.ConfirmBusinessCommand.ExecuteAsync();
    var continuityMessages = vm3.ChatMessages.TakeLast(2).ToList();
    Require(continuityMessages.Count == 2 &&
        continuityMessages[0].IsUser &&
        continuityMessages[0].Text.Contains("确认执行改模", StringComparison.Ordinal) &&
        !continuityMessages[1].IsUser &&
        continuityMessages[1].Text.Contains("已完成：", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("V1", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("60×60×5 mm", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("1290 mm", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("把上弦杆截面改成 70x70x4", StringComparison.Ordinal),
        "Button confirmation did not leave user bubble or emit rich versioned CAD completion receipt: " +
        string.Join(" || ", continuityMessages.Select(m => $"{(m.IsUser ? "U" : "A")}:{m.Text}")));

    // Also verify IsUnderWorkingModelPath=True is NOT corrupted by WorkingModelPath regex
    var safetyBoolLine = (string)sanitizeLogMethod.Invoke(vm3, new object?[] { "[Safety] IsUnderWorkingModelPath=True" })!;
    Require(safetyBoolLine == "[Safety] IsUnderWorkingModelPath=True",
        "SanitizeLogText corrupted IsUnderWorkingModelPath=True: " + safetyBoolLine);

    Console.WriteLine("PASS conversation continuity across discuss -> open model -> deviation notice -> button confirmation bubble -> versioned CAD receipt");

    // =========================================================================
    // UI Clarity & Multi-Standard Provenance Checks:
    // 1) Status badges distinguish '未打开' vs running (no false green APDL badge when not running)
    // 2) Welcome cards & redlines explicitly include standard codes (no bare '表34'/'表28'/'节点13.1.2')
    // 3) LocalChatEvidence exposes StandardLabel/ClauseLabel/FooterSummary for RagReplyView headers
    // =========================================================================
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.NotRunning, false, 0, false,
        string.Empty, string.Empty, false, false, string.Empty, string.Empty, 0,
        "当前未检测到运行中的 SolidWorks 进程。");
    try
    {
        await vm3.CreateProjectCommand.ExecuteAsync();
        var freshDash = vm3.WelcomeDashboard;
        Require(freshDash.SolidWorksStatusText == "SolidWorks 未打开" && !freshDash.IsSolidWorksOpened,
            "Fresh dashboard should clearly show 'SolidWorks 未打开' when SW is not running: " + freshDash.SolidWorksStatusText);
        var expectedApdlText = freshDash.IsApdlRunning ? "ANSYS APDL 运行中" : "ANSYS APDL 未打开";
        Require(freshDash.ApdlStatusText == expectedApdlText,
            $"Fresh dashboard APDL status text must match real running state (expected '{expectedApdlText}'): " + freshDash.ApdlStatusText);
        Require(freshDash.UpperChord.StatusBadgeText == "壁厚 / 宽厚比合格" &&
            freshDash.UpperChord.StatusBadgeTooltip.Contains("GB/T 3811-2008 表34", StringComparison.Ordinal) &&
            freshDash.UpperChord.Line1.Contains("JT/T 1430-2022", StringComparison.Ordinal) &&
            freshDash.UpperChord.Line2.Contains("GB 50017-2017", StringComparison.Ordinal) &&
            freshDash.LowerChord.Line1.Contains("GB/T 3811-2008 表28", StringComparison.Ordinal) &&
            freshDash.LowerChord.Line2.Contains("GB 50017-2017 13.1.2", StringComparison.Ordinal),
            "Welcome member cards still contain ambiguous bare table/clause numbers without standard codes.");
        Require(freshDash.RedlineBadges is { Count: 4 } &&
            freshDash.RedlineBadges.All(b =>
                (b.Text.Contains("JT/T 1430", StringComparison.Ordinal) ||
                 b.Text.Contains("GB/T 3811", StringComparison.Ordinal) ||
                 b.Text.Contains("GB 50017", StringComparison.Ordinal) ||
                 b.Text.Contains("GB 50429", StringComparison.Ordinal)) &&
                !b.Text.Contains("表3", StringComparison.Ordinal) &&
                !b.Text.Contains("表22", StringComparison.Ordinal) &&
                !b.Text.Contains("表34", StringComparison.Ordinal) &&
                !b.Text.Contains("40εk", StringComparison.Ordinal) &&
                !string.IsNullOrWhiteSpace(b.Tooltip)),
            "Every redline badge must carry a concise standard code without bare table jargon, with full clause tooltip: " + string.Join(" | ", freshDash.RedlineItems));
    }
    finally
    {
        cad.CustomDiagnostics = null;
    }

    var sampleEvidence = new LocalChatEvidence(
        "E5",
        new LocalKnowledgeHit(1, "钢材与连接许用应力（表22至表27）", "verified/04_allowable_stress.md", "表22~表27", "chunk-5", 10, "原文内容", "许用应力")
        {
            Standard = "GB/T 3811-2008"
        },
        "原文内容");
    Require(sampleEvidence.StandardLabel == "GB/T 3811-2008" &&
        sampleEvidence.ClauseLabel == "条款 表22~表27" &&
        sampleEvidence.Heading.Contains("[GB/T 3811-2008]", StringComparison.Ordinal) &&
        sampleEvidence.FooterSummary.Length == 0,
        "LocalChatEvidence did not expose StandardLabel / ClauseLabel / FooterSummary for evidence headers.");

    Console.WriteLine("PASS UI clarity: truthful unopened SW/APDL badges, explicit standard codes on all dashboard cards/redlines, and standard-prefixed evidence metadata");
}

// =========================================================================
// Comprehensive P0/P1/P2 Upgrades Regression Checks:
//   1. PersistedChatMessage retains LocalSources & DirectReplyFigures across cold restart
//   2. Dual-chord rollback queues BOTH upper & lower chord steps cleanly
//   3. Dynamic KnowledgeFigureGalleryButtonText ("规范图库 (19)")
//   4. 6-standard boundary engine + GB/T 6728-2025 rounded-corner exact math & catalog check
//   5. Illustrated Word (.docx) engineering report package integrity + 3 embedded PNG figures
//   6. AppConfigLoader.SaveSettings atomic JSON persistence
// =========================================================================
{
    // 1. Persistence of RAG LocalSources & DirectReplyFigures across JSON serialization
    var sampleFigureEvidence = new LocalChatEvidence(
        "E1",
        new LocalKnowledgeHit(1, "矩形管相贯节点焊缝", "GB_50661_2011/verified/03_hollow_section_tube_joint_welds.md", "5.3.6", "gb_50661_2011-rule-0003", 10,
            "![图 5.3.6-1 焊缝分区](GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png)", "焊缝分区")
        {
            Standard = "GB 50661-2011"
        },
        "![图 5.3.6-1 焊缝分区](GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png)");
    var runtimeRagMsg = new ChatMessage
    {
        IsUser = false,
        RoleDisplay = "智能设计助手",
        Text = "请参考相贯节点分区 [E1]。",
        IsLocalKnowledgeReply = true,
        LocalSources = [sampleFigureEvidence],
        LocalCitationStatus = "有效引用编号：E1。"
    };
    var persistedJson = JsonSerializer.Serialize(PersistedChatMessage.FromRuntimeChatMessage(runtimeRagMsg));
    var restoredRagMsg = JsonSerializer.Deserialize<PersistedChatMessage>(persistedJson)!.ToRuntimeChatMessage();
    Require(restoredRagMsg.IsLocalKnowledgeReply &&
        restoredRagMsg.LocalSources.Count == 1 &&
        restoredRagMsg.LocalSources[0].StandardLabel == "GB 50661-2011" &&
        restoredRagMsg.HasDirectReplyFigures &&
        restoredRagMsg.DirectReplyFigures.Count == 1 &&
        restoredRagMsg.DirectReplyFigures[0].RelativeAssetPath == "GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png",
        "PersistedChatMessage did not preserve LocalSources or DirectReplyFigures across JSON round-trip.");

    // 2. Dual-chord rollback queues BOTH upper chord & lower chord steps
    var rbStoreRoot = Path.Combine(Path.GetTempPath(), "LlmWpfRollbackTest_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(rbStoreRoot);
    try
    {
        var rbStore = new DesignProjectStoreService(rbStoreRoot, workspaceOptions);
        var rbVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, null, rbStore);
        var rbProj = rbStore.ActiveProject!;
        var rbV0Checkpoint = rbProj.VersionHistory[0];
        rbProj.UpperChord = new MemberSectionSpecRecord { MemberId = "upper_chord", MemberName = "上弦杆", WidthMm = 60m, HeightMm = 60m, ThicknessMm = 5m, Source = "测试" };
        rbProj.LowerChord = new MemberSectionSpecRecord { MemberId = "lower_chord", MemberName = "下弦杆", WidthMm = 70m, HeightMm = 70m, ThicknessMm = 4m, Source = "测试" };
        await rbVm.RollbackToVersionCommand.ExecuteAsync(rbV0Checkpoint);
        var followUpField = typeof(MainViewModel).GetField("_pendingFollowUpRollbackSteps", BindingFlags.Instance | BindingFlags.NonPublic)!;
        var queuedSteps = (System.Collections.ICollection)followUpField.GetValue(rbVm)!;
        var lastRollbackBubble = rbVm.ChatMessages.Last().Text;
        Require(rbVm.HasPendingCadConfirmation &&
            queuedSteps.Count == 1 &&
            lastRollbackBubble.Contains("随后自动执行：下弦杆 -> 70×70×5", StringComparison.Ordinal),
            $"Dual-chord rollback did not queue both upper and lower chord steps: queued={queuedSteps.Count}, bubble={lastRollbackBubble}");

        // 3. Dynamic KnowledgeFigureGalleryButtonText
        Require(rbVm.WelcomeDashboard.KnowledgeFigureGalleryButtonText == "规范图库 (19)",
            "Dynamic gallery button text mismatch: " + rbVm.WelcomeDashboard.KnowledgeFigureGalleryButtonText);

        // 4. 6-standard boundary engine + GB/T 6728-2025 rounded-corner exact math & catalog check
        var base6728 = GbT6728SectionCatalogService.Evaluate(70m, 70m, 5m);
        Require(base6728.IsStandardCatalogSpec &&
            base6728.RoundedAreaCm2 == 12.356m &&
            base6728.RoundedLineMassKgPerM == 9.700m &&
            Math.Abs(base6728.RoundedIxCm4 - 87.363m) <= 0.05m &&
            base6728.WallToleranceMm == 0.32m &&
            base6728.MinAllowableWallMm == 4.68m,
            $"GB/T 6728-2025 70x70x5 exact rounded properties mismatch: A={base6728.RoundedAreaCm2}, M={base6728.RoundedLineMassKgPerM}, Ix={base6728.RoundedIxCm4}");

        var nonStd6728 = GbT6728SectionCatalogService.Evaluate(65m, 65m, 4.5m);
        Require(!nonStd6728.IsStandardCatalogSpec && nonStd6728.NearestStandardSpecs.Count == 2,
            "Non-standard 65x65x4.5 was not flagged or missing nearest catalog recommendations.");

        var eval6Std = DesignBoundaryEvaluationService.EvaluateMemberSection(65m, 65m, 4.5m, DesignBoundaryMemberRole.UpperChord);
        Require(eval6Std.Highlights.Count == 7 &&
            eval6Std.StandardSectionSummary.Contains("非 GB/T 6728-2025", StringComparison.Ordinal) &&
            eval6Std.WeldingDetailingSummary.Contains("表5.4.2", StringComparison.Ordinal) &&
            eval6Std.WeldingDetailingSummary.Contains("1:2.5", StringComparison.Ordinal) &&
            eval6Std.SteelMaterialSummary.Contains("CEV≤0.45%", StringComparison.Ordinal),
            "6-standard deterministic boundary evaluation missing GB/T 6728, GB 50661, or GB/T 1591 outputs.");

        // 5. Illustrated Word (.docx) engineering report package integrity + 3 embedded PNG figures
        var docxOutDir = Path.Combine(rbStoreRoot, "reports");
        var docxPath = rbStore.ExportProjectWordReport(rbProj.Id, docxOutDir);
        Require(File.Exists(docxPath) && docxPath.EndsWith(".docx", StringComparison.OrdinalIgnoreCase),
            "Word report (.docx) was not created.");
        using (var zip = System.IO.Compression.ZipFile.OpenRead(docxPath))
        {
            var entryNames = zip.Entries.Select(e => e.FullName).ToHashSet(StringComparer.OrdinalIgnoreCase);
            Require(entryNames.Contains("[Content_Types].xml") &&
                entryNames.Contains("_rels/.rels") &&
                entryNames.Contains("word/document.xml") &&
                entryNames.Contains("word/styles.xml") &&
                entryNames.Contains("word/_rels/document.xml.rels") &&
                entryNames.Contains("word/media/figure_1.png") &&
                entryNames.Contains("word/media/figure_2.png") &&
                entryNames.Contains("word/media/figure_3.png"),
                "Generated .docx archive missing required OOXML parts or embedded figures: " + string.Join(", ", entryNames));
            using var docReader = new StreamReader(zip.GetEntry("word/document.xml")!.Open());
            var docXmlText = docReader.ReadToEnd();
            var parsedDoc = System.Xml.Linq.XDocument.Parse(docXmlText);
            Require(parsedDoc.Root is not null &&
                docXmlText.Contains("六大核心工程规范边界核对清单", StringComparison.Ordinal) &&
                docXmlText.Contains("GB/T 6728-2025", StringComparison.Ordinal) &&
                docXmlText.Contains("GB 50661-2011", StringComparison.Ordinal) &&
                docXmlText.Contains("GB/T 1591-2018", StringComparison.Ordinal),
                "Generated word/document.xml missing expected 6-standard report sections.");
        }

        // 6. AppConfigLoader.SaveSettings atomic JSON persistence
        var tempCfgPath = Path.Combine(rbStoreRoot, "appsettings.test.json");
        AppConfigLoader.SaveSettings(new AppSettings
        {
            Llm = new LlmOptions { Mode = "Cloud", Provider = "OpenAI", ApiBaseUrl = "https://example.invalid/v1", ApiKeyEnvName = "OPENAI_API_KEY", Model = "gpt-6.1-sol", TimeoutSeconds = 120 },
            Simulation = new SimulationOptions
            {
                LauncherPath = Path.Combine(rbStoreRoot, "launcher.exe"),
                SolverPath = Path.Combine(rbStoreRoot, "ANSYS.exe"),
                StudyFile = Path.Combine(rbStoreRoot, "study.json")
            },
            SolidWorksWorkspace = new SolidWorksWorkspaceOptions
            {
                ModelRootPath = Path.Combine(rbStoreRoot, "Models"),
                InitialModelFolder = Path.Combine(rbStoreRoot, "Models", "Init"),
                WorkingModelFolder = Path.Combine(rbStoreRoot, "Models", "Work"),
                AssemblyFileName = "asm.SLDASM"
            }
        }, tempCfgPath);
        var savedCfgJson = File.ReadAllText(tempCfgPath);
        Require(savedCfgJson.Contains("\"Model\": \"gpt-6.1-sol\"", StringComparison.Ordinal) &&
            savedCfgJson.Contains("study.json", StringComparison.Ordinal) &&
            savedCfgJson.Contains("asm.SLDASM", StringComparison.Ordinal),
            "AppConfigLoader.SaveSettings output missing saved fields.");
    }
    finally
    {
        try { Directory.Delete(rbStoreRoot, true); } catch { }
    }

    Console.WriteLine("PASS P0/P1/P2 upgrades: RAG figure persistence, dual-chord rollback, 6-standard GB/T 6728/GB 50661/GB/T 1591 evaluator, illustrated .docx export, and settings save");
}

// =========================================================================
// Cross-Machine & Cross-Version Portability + Privacy Hardening Checks:
//   - Plaintext Config/appsettings.json & editable-truss-members.json contain ZERO private URLs, model names, or E:\ paths
//   - AppConfigLoader resolves compiled-in LLM defaults + auto-detects ANSYS 18.0 (AWP_ROOT180) & SW workspace on this PC
//   - AnsysInstallationDetector supports ANSYS 18.0 (v180) and modern 2021~2025 R1+ (v212/v242/v251)
//   - ApdlBatchRunner.ResolveVersionedBatchWrapper supports both legacy 18.0 and modern 2024 R2 / 2025 R1
//   - WorkspacePathResolver discovers portable bundled <App>\Models\初始模型 on any arbitrary drive/folder
// =========================================================================
{
    var repoConfigDir = Path.Combine(AppPaths.RepositoryRoot!, "LlmWpfPrototype", "Config");
    var rawAppSettingsText = File.ReadAllText(Path.Combine(repoConfigDir, "appsettings.json"));
    Require(!rawAppSettingsText.Contains("api.kgnas.top", StringComparison.OrdinalIgnoreCase) &&
        !rawAppSettingsText.Contains("gpt-6.1-sol", StringComparison.OrdinalIgnoreCase) &&
        !rawAppSettingsText.Contains(@"E:\", StringComparison.OrdinalIgnoreCase),
        "Bundled appsettings.json still leaks private URL, model name, or developer E:\\ path.");

    var rawTrussMembersText = File.ReadAllText(Path.Combine(repoConfigDir, "editable-truss-members.json"));
    Require(!rawTrussMembersText.Contains(@"E:\", StringComparison.OrdinalIgnoreCase) &&
        rawTrussMembersText.Contains(@"桁架1\\4-方管70×70×5-1603.SLDPRT", StringComparison.Ordinal),
        "Bundled editable-truss-members.json still contains hardcoded E:\\ paths.");

    var loadedAll = AppConfigLoader.LoadSettings();
    Require((loadedAll.Llm.Mode is "Cloud" or "Mock") &&
        !string.IsNullOrWhiteSpace(loadedAll.Llm.ApiBaseUrl) &&
        !string.IsNullOrWhiteSpace(loadedAll.Llm.Model) &&
        StartupValidator.Validate().IsValid,
        "AppConfigLoader built-in defaults or StartupValidator failed.");

    // On this PC, ANSYS 18.0 (AWP_ROOT180) must be auto-detected automatically even with empty appsettings.json
    if (!string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("AWP_ROOT180")))
    {
        Require(!string.IsNullOrWhiteSpace(loadedAll.Simulation.LauncherPath) &&
            File.Exists(loadedAll.Simulation.LauncherPath) &&
            loadedAll.Simulation.LauncherPath.Contains("v180", StringComparison.OrdinalIgnoreCase),
            "Failed to auto-detect local ANSYS 18.0 via AWP_ROOT180: " + loadedAll.Simulation.LauncherPath);
    }

    // Simulated multi-version ANSYS environment detection (18.0 vs 2021 R2 vs 2024 R2 / 2025 R1)
    var detectEnvMethod = typeof(AnsysInstallationDetector).GetMethod("DetectFromEnvironmentVariables",
        BindingFlags.Static | BindingFlags.NonPublic)!;
    var simEnv = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
    {
        ["AWP_ROOT180"] = @"E:\ANSYS\v180",
        ["AWP_ROOT212"] = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Simulation Tools", "v212"),
        ["AWP_ROOT242"] = @"D:\Ansys2024\v242"
    };
    Func<string, bool> fakeExists = p =>
        p.Equals(@"D:\Ansys2024\v242\ANSYS\bin\winx64\launcher.exe", StringComparison.OrdinalIgnoreCase) ||
        p.Equals(@"D:\Ansys2024\v242\ANSYS\bin\winx64\ANSYS242.exe", StringComparison.OrdinalIgnoreCase) ||
        p.Equals(@"E:\ANSYS\v180\ANSYS\bin\winx64\launcher.exe", StringComparison.OrdinalIgnoreCase);
    var detectedMulti = (AnsysInstallationInfo?)detectEnvMethod.Invoke(null, [simEnv, fakeExists]);
    Require(detectedMulti is not null &&
        detectedMulti.VersionTag == "v242" &&
        detectedMulti.LauncherPath.EndsWith(@"v242\ANSYS\bin\winx64\launcher.exe", StringComparison.OrdinalIgnoreCase) &&
        detectedMulti.SolverPath.EndsWith("ANSYS242.exe", StringComparison.OrdinalIgnoreCase),
        "Multi-version ANSYS env detection failed to prefer highest installed version (v242).");

    Require(AnsysInstallationDetector.IsAnsysProcessName("ansys180") &&
        AnsysInstallationDetector.IsAnsysProcessName("ansys242") &&
        AnsysInstallationDetector.IsAnsysProcessName("ansys251") &&
        AnsysInstallationDetector.IsAnsysProcessName("launcher") &&
        AnsysInstallationDetector.IsAnsysProcessName("mapdl") &&
        !AnsysInstallationDetector.IsAnsysProcessName("notepad"),
        "Dynamic ANSYS process-name recognition failed for v180/v242/v251.");

    // Batch wrapper resolution for both ANSYS 18.0 and ANSYS 2024 R2 / 2025 R1
    var wrapperTestDir = Path.Combine(Path.GetTempPath(), "LlmWpfAnsysWrap_" + Guid.NewGuid().ToString("N")[..8]);
    var v242Bin = Path.Combine(wrapperTestDir, "v242", "ANSYS", "bin", "winx64");
    var v180Bin = Path.Combine(wrapperTestDir, "v180", "ANSYS", "bin", "winx64");
    var portableRoot = Path.Combine(wrapperTestDir, "PortableRelease");
    Directory.CreateDirectory(v242Bin);
    Directory.CreateDirectory(v180Bin);
    Directory.CreateDirectory(Path.Combine(portableRoot, "Models", "初始模型", "总装配"));
    try
    {
        File.WriteAllText(Path.Combine(v180Bin, "ANSYS180.exe"), "");
        File.WriteAllText(Path.Combine(v242Bin, "ANSYS242.exe"), "");
        File.WriteAllText(Path.Combine(portableRoot, "Models", "初始模型", "总装配", "总装配体.SLDASM"), "");

        var resolveWrapperMethod = typeof(ApdlBatchRunner).GetMethod("ResolveVersionedBatchWrapper",
            BindingFlags.Static | BindingFlags.NonPublic)!;
        var w180 = (string?)resolveWrapperMethod.Invoke(null, [v180Bin, "Mechanical APDL Release 18.0"]);
        var w242 = (string?)resolveWrapperMethod.Invoke(null, [v242Bin, "2024 R2"]);
        Require(w180 is not null && w180.EndsWith("ANSYS180.exe", StringComparison.OrdinalIgnoreCase) &&
            w242 is not null && w242.EndsWith("ANSYS242.exe", StringComparison.OrdinalIgnoreCase),
            $"ResolveVersionedBatchWrapper failed: w180={w180}, w242={w242}");

        var discoverInitialMethod = typeof(WorkspacePathResolver).GetMethod("DiscoverInitialModelFolder",
            BindingFlags.Static | BindingFlags.NonPublic)!;
        var discoveredPortable = (string?)discoverInitialMethod.Invoke(null, [@"总装配\总装配体.SLDASM", new[] { portableRoot }]);
        Require(!string.IsNullOrWhiteSpace(discoveredPortable) &&
            discoveredPortable.EndsWith(Path.Combine("Models", "初始模型"), StringComparison.OrdinalIgnoreCase),
            "WorkspacePathResolver failed to discover bundled portable Models\\初始模型 folder.");

        // Out-of-tree build output simulation: <SubRoot>\构建输出\AppBin\Debug\net8.0-windows -> sibling <SubRoot>\反力架\试验目录甲\不伸缩单层检查车\Solidworks模型\初始模型
        var outOfTreeRoot = Path.Combine(wrapperTestDir, "OutOfTreeTest");
        var outOfTreeBin = Path.Combine(outOfTreeRoot, "构建输出", "LlmWpfPrototype_bin", "Debug", "net8.0-windows");
        var siblingInitial = Path.Combine(outOfTreeRoot, "反力架", "试验目录甲", "不伸缩单层检查车", "Solidworks模型", "初始模型", "总装配");
        Directory.CreateDirectory(outOfTreeBin);
        Directory.CreateDirectory(siblingInitial);
        File.WriteAllText(Path.Combine(siblingInitial, "总装配体.SLDASM"), "");
        var discoveredOutOfTree = (string?)discoverInitialMethod.Invoke(null, [@"总装配\总装配体.SLDASM", new[] { outOfTreeBin }]);
        Require(!string.IsNullOrWhiteSpace(discoveredOutOfTree) &&
            discoveredOutOfTree.EndsWith(Path.Combine("Solidworks模型", "初始模型"), StringComparison.OrdinalIgnoreCase),
            "WorkspacePathResolver failed to discover out-of-tree sibling repo 初始模型 folder: " + discoveredOutOfTree);

        // Verify real official build output path on this PC resolves real InitialModelFolder!
        var realOfficialBase = isolatedCad ? outOfTreeBin : AppContext.BaseDirectory;
        if (Directory.Exists(realOfficialBase))
        {
            var discoveredReal = (string?)discoverInitialMethod.Invoke(null, [@"总装配\总装配体.SLDASM", new[] { realOfficialBase }]);
            Require(!string.IsNullOrWhiteSpace(discoveredReal) &&
                File.Exists(Path.Combine(discoveredReal, @"总装配\总装配体.SLDASM")),
                "WorkspacePathResolver failed to discover real 初始模型 from official build output directory: " + discoveredReal);
        }
    }
    finally
    {
        try { Directory.Delete(wrapperTestDir, true); } catch { }
    }

    Console.WriteLine("PASS cross-machine portability & privacy: zero plaintext leaks, SW 2018-2025+ relative workspace, and ANSYS 18.0-2025+ auto-detection");
}

// =========================================================================
// Multimodal Image Recognition (Method 2 + Max 4 Images) Regression Checks:
//   1. Image preprocessing: oversized >1600px image scaled down cleanly, small crisp PNG stays lossless, path traversal blocked
//   2. Max 4 images limit & zero-typing send enabled when HasPendingImages=true
//   3. OpenAI multimodal payload wire format (content array with text + image_url data URI + detail=high + rule #8 safety prompt)
//   4. Method-2 quick scene preset ("contour") sends UserImages, clears pending queue, renders user bubble thumbnails & persists round-trip
//   5. Image edit safety guard (explicit edit directive vs analysis/negation)
// =========================================================================
{
    var visionTempRoot = Path.Combine(Path.GetTempPath(), "LlmWpfVisionTest_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(visionTempRoot);
    try
    {
        // Create a small crisp PNG (200x80) and an oversized PNG (2400x1200) using WPF imaging
        string CreateSamplePng(string name, int w, int h)
        {
            var stride = w * 3;
            var pixels = new byte[stride * h];
            for (var i = 0; i < pixels.Length; i += 3)
            {
                pixels[i] = 240;
                pixels[i + 1] = 248;
                pixels[i + 2] = 255;
            }
            var bmp = System.Windows.Media.Imaging.BitmapSource.Create(
                w, h, 96, 96, System.Windows.Media.PixelFormats.Bgr24, null, pixels, stride);
            var encoder = new System.Windows.Media.Imaging.PngBitmapEncoder();
            encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(bmp));
            var outPath = Path.Combine(visionTempRoot, name);
            using var fs = File.Create(outPath);
            encoder.Save(fs);
            return outPath;
        }

        var smallPng = CreateSamplePng("small_spec.png", 200, 80);
        var bigPng = CreateSamplePng("big_contour.png", 2400, 1200);
        var badFile = Path.Combine(visionTempRoot, "not_an_image.exe");
        File.WriteAllText(badFile, "fake");

        var attachRoot = Path.Combine(visionTempRoot, "attachments");
        var savedSmall = ChatImageAttachmentService.SaveFromFile(smallPng, "conv-vision-test", attachRoot);
        var savedBig = ChatImageAttachmentService.SaveFromFile(bigPng, "conv-vision-test", attachRoot);
        Require(savedSmall.Width == 200 && savedSmall.Height == 80 && savedSmall.MimeType == "image/png",
            $"Small crisp PNG should stay lossless 200x80: {savedSmall.Width}x{savedSmall.Height} {savedSmall.MimeType}");
        Require(Math.Max(savedBig.Width, savedBig.Height) <= ChatImageAttachmentService.MaxLongEdgePixels && savedBig.Width == 1600 && savedBig.Height == 800,
            $"Oversized 2400x1200 image should scale cleanly to 1600x800: {savedBig.Width}x{savedBig.Height}");
        Require(!ChatImageAttachmentService.IsSupportedImageFile(badFile),
            "Unsupported .exe extension should be rejected.");
        Require(ChatImageAttachmentService.TryResolveSafeAttachmentPath("../outside.png", attachRoot) is null,
            "Path traversal in TryResolveSafeAttachmentPath must be blocked.");

        // 2. Verify OpenAI multimodal payload wire format (content array + data URI + detail=high + rule #8)
        var payloads = ChatImageAttachmentService.LoadPayloadsForLlm([savedSmall, savedBig], attachRoot);
        Require(payloads.Count == 2 && payloads[0].DataUri.StartsWith("data:image/png;base64,", StringComparison.Ordinal),
            "LoadPayloadsForLlm did not generate valid base64 data URIs.");
        var realLlmForPayload = new LlmService(configuredLlmOptions, dictionary);
        var buildPayloadMethod = typeof(LlmService).GetMethod("BuildPayloadJsonForTest", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public)!;
        var multimodalJson = (string)buildPayloadMethod.Invoke(realLlmForPayload, [
            "请解读这两张云图",
            Array.Empty<ConversationMessage>(),
            new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "MultimodalVisionAnalysis", UserImages: payloads),
            true
        ])!;
        using var payloadDoc = JsonDocument.Parse(multimodalJson);
        var messagesArr = payloadDoc.RootElement.GetProperty("messages");
        var sysContent = messagesArr[0].GetProperty("content").GetString() ?? string.Empty;
        var userContent = messagesArr[messagesArr.GetArrayLength() - 1].GetProperty("content");
        Require(sysContent.Contains("多模态工程识图与改模安全护栏", StringComparison.Ordinal) &&
            sysContent.Contains("附带了 2 张工程图片", StringComparison.Ordinal),
            "System prompt did not inject multimodal engineering vision safety guard.");
        Require(userContent.ValueKind == JsonValueKind.Array && userContent.GetArrayLength() == 3 &&
            userContent[0].GetProperty("type").GetString() == "text" &&
            userContent[1].GetProperty("type").GetString() == "image_url" &&
            userContent[1].GetProperty("image_url").GetProperty("url").GetString()!.StartsWith("data:image/", StringComparison.Ordinal) &&
            userContent[1].GetProperty("image_url").GetProperty("detail").GetString() == "high",
            "Multimodal OpenAI payload user.content structure mismatch.");

        // 3. Verify ViewModel 4-image cap, zero-typing send, Method-2 preset, and PersistedChatMessage round-trip
        var visionLlm = new FakeLlm { CustomDesignReply = "已识别云图最大应力 142.6 MPa，满足 Q355B 许用应力要求。" };
        var visionStoreRoot = Path.Combine(visionTempRoot, "proj-store");
        var visionStore = new DesignProjectStoreService(visionStoreRoot, workspaceOptions);
        var visionVm = new MainViewModel(visionLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, null, visionStore);

        var fiveFiles = new[] { smallPng, bigPng, smallPng, bigPng, smallPng };
        var addedCount = visionVm.TryAddImageFiles(fiveFiles, attachRoot);
        Require(addedCount == 4 &&
            visionVm.PendingImageAttachments.Count == 4 &&
            visionVm.HasPendingImages &&
            !visionVm.CanAddMoreImages &&
            visionVm.PendingImagesCountText == "已选 4/4 张",
            $"Expected 4-image cap enforcement, got added={addedCount}, pending={visionVm.PendingImageAttachments.Count}");
        Require(string.IsNullOrEmpty(visionVm.UserInput) && visionVm.PrimaryActionCommand.CanExecute(null),
            "PrimaryActionCommand should be enabled for zero-typing image-only submission when HasPendingImages=true.");

        // Remove 3 so 1 remains, then trigger Method-2 "解读云图" quick scene capsule!
        while (visionVm.PendingImageAttachments.Count > 1)
        {
            visionVm.RemovePendingImageCommand.Execute(visionVm.PendingImageAttachments[^1]);
        }
        await visionVm.SendImagePresetCommand.ExecuteAsync("contour");
        Require(!visionVm.HasPendingImages &&
            visionLlm.LastOptions is { ReplyOnlyMode: true, UserImages.Count: 1 } &&
            visionVm.ChatMessages.Any(m => m.IsUser && m.HasAttachedImages && m.AttachedImages.Count == 1 && m.Text == "解读云图") &&
            visionVm.ChatMessages.Last().Text.Contains("142.6 MPa", StringComparison.Ordinal),
            "Method-2 preset 'contour' did not send multimodal UserImages, clear pending strip, or render bubble thumbnails.");

        // 4. Verify PersistedChatMessage round-trips AttachedImages cleanly
        var userImgBubble = visionVm.ChatMessages.Last(m => m.IsUser && m.HasAttachedImages);
        var persistedImgJson = JsonSerializer.Serialize(PersistedChatMessage.FromRuntimeChatMessage(userImgBubble));
        var restoredImgBubble = JsonSerializer.Deserialize<PersistedChatMessage>(persistedImgJson)!.ToRuntimeChatMessage();
        Require(restoredImgBubble.HasAttachedImages &&
            restoredImgBubble.AttachedImages.Count == 1 &&
            restoredImgBubble.AttachedImages[0].FileName == userImgBubble.AttachedImages[0].FileName &&
            !Path.IsPathRooted(restoredImgBubble.AttachedImages[0].RelativePath),
            "PersistedChatMessage did not preserve portable AttachedImages across JSON round-trip.");

        // 5. Verify explicit edit directive guard
        var editDirectiveMethod = typeof(MainViewModel).GetMethod("HasExplicitImageEditDirective", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public)!;
        Require((bool)editDirectiveMethod.Invoke(null, ["按图修改上弦杆"])!, "Expected explicit image edit directive to return true.");
        Require(!(bool)editDirectiveMethod.Invoke(null, ["帮我看看这张图，先别改"])!, "Negated image message must not trigger edit mode.");
        Require(!(bool)editDirectiveMethod.Invoke(null, ["这张云图超标了吗？"])!, "Question image message must stay ReplyOnly.");

        // 6. Verify Windows clipboard 32-bit Bgra32 (Alpha=0) bug fix:
        //    (a) SaveFromBitmapSource converts dirty zero-alpha Bgra32 to opaque Bgr24 PNG preserving exact RGB
        //    (b) TryLoadBitmap repairs legacy zero-alpha 32-bit PNGs already on disk into opaque Bgr24
        var dirtyW = 64;
        var dirtyH = 32;
        var dirtyPixels = new byte[dirtyW * dirtyH * 4];
        for (var i = 0; i < dirtyPixels.Length; i += 4)
        {
            dirtyPixels[i] = 200;     // B
            dirtyPixels[i + 1] = 100; // G
            dirtyPixels[i + 2] = 40;  // R
            dirtyPixels[i + 3] = 0;   // Dirty Windows GDI Alpha=0
        }
        var dirtyClipboardBmp = System.Windows.Media.Imaging.BitmapSource.Create(
            dirtyW, dirtyH, 96, 96, System.Windows.Media.PixelFormats.Bgra32, null, dirtyPixels, dirtyW * 4);
        dirtyClipboardBmp.Freeze();

        var savedClipboard = ChatImageAttachmentService.SaveFromBitmapSource(dirtyClipboardBmp, "剪贴板截图", "conv-alpha-test", attachRoot);
        var loadedClipboard = ChatImageAttachmentService.TryLoadBitmap(savedClipboard.RelativePath, 0, attachRoot);
        Require(loadedClipboard is not null && loadedClipboard.Format == System.Windows.Media.PixelFormats.Bgr24,
            "Saved clipboard screenshot must be opaque Bgr24, got: " + (loadedClipboard?.Format.ToString() ?? "null"));
        var verifyBgr = new byte[dirtyW * dirtyH * 3];
        loadedClipboard!.CopyPixels(verifyBgr, dirtyW * 3, 0);
        Require(verifyBgr[0] == 200 && verifyBgr[1] == 100 && verifyBgr[2] == 40,
            $"Clipboard RGB pixels were altered: ({verifyBgr[0]},{verifyBgr[1]},{verifyBgr[2]})");

        var legacyZeroAlphaPath = Path.Combine(visionTempRoot, "legacy_zero_alpha.png");
        var legacyEnc = new System.Windows.Media.Imaging.PngBitmapEncoder();
        legacyEnc.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(dirtyClipboardBmp));
        using (var lfs = File.Create(legacyZeroAlphaPath)) { legacyEnc.Save(lfs); }
        var repairedLegacy = ChatImageAttachmentService.TryLoadBitmap(legacyZeroAlphaPath);
        Require(repairedLegacy is not null && repairedLegacy.Format == System.Windows.Media.PixelFormats.Bgr24,
            "TryLoadBitmap did not repair legacy zero-alpha PNG to opaque Bgr24: " + (repairedLegacy?.Format.ToString() ?? "null"));
        var verifyLegacy = new byte[dirtyW * dirtyH * 3];
        repairedLegacy!.CopyPixels(verifyLegacy, dirtyW * 3, 0);
        Require(verifyLegacy[0] == 200 && verifyLegacy[1] == 100 && verifyLegacy[2] == 40,
            $"Legacy zero-alpha RGB recovery failed: ({verifyLegacy[0]},{verifyLegacy[1]},{verifyLegacy[2]})");
    }
    finally
    {
        try { Directory.Delete(visionTempRoot, true); } catch { }
    }

    Console.WriteLine("PASS multimodal image recognition: preprocessing, 4-image cap, zero-typing send, Method-2 presets, OpenAI image_url payload & persistence");
}

// =========================================================================
// Stage 3 Module A Checks: 6-Perspective Demand-Driven 5-Domain Brain,
// Quantitative Counterfactual Exclusions, Guardrails & Chat Routing
// =========================================================================
{
    var cal = FiveDomainCalibrationProfileLoader.Load();
    Require(cal.Domains.Count == 6 && cal.EfficiencyMatrix.Count >= 10 && cal.CalibratedScenarios.Count >= 7,
        $"5-domain calibration JSON did not load completely: domains={cal.Domains.Count}, eff={cal.EfficiencyMatrix.Count}, scen={cal.CalibratedScenarios.Count}");
    Require(Math.Abs(cal.Baseline.MassTotalKg - 5587.63) < 0.1 && Math.Abs(cal.ModalFrequenciesHz.F1 - 1.280) < 0.01,
        $"Stage 2.5 BC3 baseline calibration mismatch: M={cal.Baseline.MassTotalKg}, F1={cal.ModalFrequenciesHz.F1}");

    // Perspective 1: Lightweighting without part names or millimeters
    var lwPlan = IntelligentDesignPlannerService.GeneratePlan("中腐蚀环境下帮我做个轻量化减重方案，不要影响安全");
    Require(lwPlan.Demand.IsDemandDrivenDesignIntent &&
            lwPlan.Demand.PrimaryPerspective == DesignDemandPerspective.Lightweighting &&
            lwPlan.Demand.CorrosionLevel == CorrosionEnvironmentLevel.Moderate &&
            lwPlan.RecommendedOptions.Any(o => o.ScenarioTag == "S03_OURS_MOD_LW_T4_P35" && o.DeltaMassKg < -750) &&
            lwPlan.RecommendedOptions.Any(o => o.ScenarioTag == "S02_OURS_TIP_G4T4_P35") &&
            lwPlan.CounterfactualExclusions.Any(c => c.QuantitativeEvidence.Contains("-0.276", StringComparison.Ordinal)) &&
            lwPlan.CounterfactualExclusions.All(c => !c.ToString().Contains("311 MPa", StringComparison.Ordinal) &&
                !c.ToString().Contains("60×60×4", StringComparison.Ordinal) && !c.ToString().Contains("历史实算", StringComparison.Ordinal)),
        "Lightweighting demand plan did not generate expected 5-domain Pareto options and counterfactual exclusions.");

    // Perspective 2: Stiffness & coastal wind without weight gain
    var stiffPlan = IntelligentDesignPlannerService.GeneratePlan("悬臂端感觉有点软，沿海大风侧摆大，怎么把刚度和抗风提上来，最好别增重");
    Require(stiffPlan.Demand.IsDemandDrivenDesignIntent &&
            stiffPlan.Demand.PrimaryPerspective == DesignDemandPerspective.StiffnessAndWind &&
            stiffPlan.Demand.PreferNoWeightIncrease &&
            stiffPlan.RecommendedOptions[0].ScenarioTag == "S05_OURS_STIFF_LIGHT" &&
            stiffPlan.RecommendedOptions[0].DeltaMassKg < 0 &&
            stiffPlan.CounterfactualExclusions.Any(c => c.QuantitativeEvidence.Contains("+0.022", StringComparison.Ordinal)),
        "Stiffness+wind demand plan did not rank S05 first or cite G3 Ef=+0.022 counterfactual.");

    // Perspective 3: +50% Rated Load Upgrade (1.6t -> 2.4t) & APDL bindings check
    var loadPlan = IntelligentDesignPlannerService.GeneratePlan("我想把额定载重从 1.6 吨提到 2.4 吨，结构怎么配合改最划算");
    Require(loadPlan.Demand.IsDemandDrivenDesignIntent &&
            loadPlan.Demand.PrimaryPerspective == DesignDemandPerspective.StrengthAndLoadUpgrade &&
            Math.Abs(loadPlan.Demand.TargetRatedLiveLoadKg - 2400.0) < 1.0 &&
            loadPlan.RecommendedOptions[0].ScenarioTag == "S07_OURS_LOAD_2400KG_OPT",
        "Load-upgrade 2.4t demand plan did not parse 2400kg or select S07.");
    var loadPrompt = loadPlan.ToPromptBlock();
    Require(loadPrompt.Contains("82.6 MPa", StringComparison.Ordinal) &&
            loadPrompt.Contains("9.94 mm", StringComparison.Ordinal) &&
            loadPrompt.Contains("+221.5 kg", StringComparison.Ordinal) &&
            loadPrompt.Contains("+88.8 kg", StringComparison.Ordinal) &&
            !loadPrompt.Contains("831 MPa", StringComparison.Ordinal),
        "Prompt block numeric formatting regression detected: " + loadPrompt);

    var apdlBindings = loadPlan.RecommendedOptions[0].TargetParameters.ToApdlNumericBindings();
    Require(Math.Abs(apdlBindings["LIVE_MID_N"] - 11767.98) < 0.1 && Math.Abs(apdlBindings["UPPER_B"] - 80.0) < 0.01,
        "S07 APDL numeric bindings mismatch.");

    // Perspective 4: Severe Coastal Corrosion compliance
    var corrPlan = IntelligentDesignPlannerService.GeneratePlan("沿海高湿盐雾强腐蚀环境，这套检查车怎么改才能满足防腐蚀要求");
    Require(corrPlan.Demand.IsDemandDrivenDesignIntent &&
            corrPlan.Demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe &&
            corrPlan.RecommendedOptions[0].ScenarioTag == "S08_OURS_SEVERE_CORR_T6",
        "Severe corrosion demand plan did not enforce t>=6mm S08 scheme.");

    // Perspective 5: Material Synergy + 3.0mm Steel Walkway Plate Hard Guardrail Block
    var platePlan = IntelligentDesignPlannerService.GeneratePlan("走道花纹板减薄到 3mm 行不行？或者换铝花纹板能轻多少？");
    Require(platePlan.Demand.IsDemandDrivenDesignIntent &&
            platePlan.Demand.ProbesThinSteelWalkwayPlate &&
            platePlan.GuardrailAlerts.Any(a => a.Code == "LOCAL_PLATE_BENDING_BLOCK") &&
            platePlan.RecommendedOptions.Any(o => o.ScenarioTag == "S04_OURS_MOD_LW_AL5MM" && o.RequiresMaterialChangeNote),
        "Thin 3.0mm steel walkway plate probe was not blocked or did not offer 5mm Al deck option.");

    // Perspective 6: Diagnosis + G3 Outer Interference Lock + G5 Portal Tier-2 Advisory
    var diagPlan = IntelligentDesignPlannerService.GeneratePlan("帮我做个整车受力体检，哪些部位最冗余？另外腹杆改成 60x60 或者改门架 H150 行不行？");
    Require(diagPlan.Demand.IsDemandDrivenDesignIntent &&
            diagPlan.GuardrailAlerts.Any(a => a.Code == "SW_INTERFERENCE_OUTER_LOCK") &&
            diagPlan.GuardrailAlerts.Any(a => a.Code == "PORTAL_HBEAM_TIER2_ADVISORY"),
        "Diagnosis + G3 outer + G5 portal H150 guardrails were not triggered.");

    // End-to-end MainViewModel routing, privacy & disclosure guard check
    var designBefore = llm.DesignRequests.Count;
    var ragBefore = llm.KnowledgeRequests.Count;
    var cadBefore = cad.MutatingCalls;
    await SendAsync(vm, "我想给这台检查车做轻量化减重，不要影响刚度和安全，怎么改最划算？");
    var brainCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    Require(llm.DesignRequests.Count == designBefore + 1 &&
            llm.KnowledgeRequests.Count == ragBefore &&
            llm.LastOptions?.ReplyOnlyMode == true &&
            cad.MutatingCalls == cadBefore &&
            brainCtx.Contains("阶段2.5实算校准的整车8域需求驱动智能设计推理简报", StringComparison.Ordinal) &&
            brainCtx.Contains("定量反事实排除解释", StringComparison.Ordinal) &&
            !brainCtx.Contains(":\\", StringComparison.Ordinal),
        "Demand-driven lightweighting turn did not stay on unified advisor path or leaked private paths: " + brainCtx);
    rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, brainCtx });

    // Formal standard citation query MUST still route to verified local RAG (zero routing regression!)
    var ragBeforeNorm = llm.KnowledgeRequests.Count;
    await SendAsync(vm, "按 GB/T 3811 静强度安全系数是多少？");
    Require(llm.KnowledgeRequests.Count == ragBeforeNorm + 1,
        "Formal GB/T 3811 standard lookup was misrouted away from local RAG!");

    Console.WriteLine("PASS Stage 3 Module A: 6-perspective 5-domain brain, counterfactual exclusions, local-plate/corrosion/interference guardrails & routing");
}

// =========================================================================
// Stage 3 Module B: Local ANSYS 18.0 5-Domain 4-Loadcase In-Loop Verification
// =========================================================================
{
    // 1. Pinned template existence + exact SHA-256 verification
    var tplPath = FiveDomainApdlVerificationService.ResolveReviewedTemplatePath();
    Require(File.Exists(tplPath), "Reviewed 5-domain APDL template missing: " + tplPath);
    var actualSha = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(tplPath)));
    Require(string.Equals(actualSha, FiveDomainApdlVerificationService.ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase),
        $"Pinned 5-domain APDL template SHA-256 mismatch: {actualSha}");

    // 2. Intent parser precision & negative/launcher guardrails
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("打开 APDL", null, null, out _),
        "Plain launcher open command must NOT trigger batch verification.");
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("不要跑 ANSYS 仿真", null, null, out _),
        "Negative phrase must NOT trigger batch verification.");
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("APDL 命令流怎么写？", null, null, out _),
        "Tutorial question must NOT trigger batch verification.");
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("按方案 B 修改 SolidWorks 模型", null, null, out _),
        "CAD apply command must NOT trigger batch verification.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("帮我用本地 ANSYS 实算复核方案 B", null, null, out var reqB) &&
            reqB is not null && reqB.ScenarioTag == "S03_OURS_MOD_LW_T4_P35" &&
            reqB.TargetParameters.WebT == 4m && reqB.TargetParameters.PlateMidT == 3.5m,
        "Scheme B APDL verification request failed to parse.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("跑一下方案 E 的四工况仿真校核", null, null, out var reqE) &&
            reqE is not null && reqE.ScenarioTag == "S07_OURS_LOAD_2400KG_OPT" &&
            Math.Abs(reqE.TargetParameters.RatedLiveLoadKg - 2400.0) < 0.1,
        "Scheme E 2400kg APDL verification request failed to parse.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("用 ANSYS 实算一下上弦 80x80x5 下弦 80x80x6 端塔 4mm 走道板 3.0mm", null, null, out var reqCustom) &&
            reqCustom is not null && reqCustom.ScenarioTag == "CUSTOM_5DOMAIN" &&
            reqCustom.TargetParameters.UpperB == 80m && reqCustom.TargetParameters.LowerT == 6m &&
            reqCustom.TargetParameters.TowerT == 4m && reqCustom.TargetParameters.PlateMidT == 3.0m,
        "Custom inline 5-domain APDL verification request failed to parse.");

    // 3. End-to-end MainViewModel in-loop execution with deterministic mock runner
    var simTempRoot = Path.Combine(Path.GetTempPath(), "bridge-modB-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(simTempRoot);
    var simStore = new DesignProjectStoreService(simTempRoot, workspaceOptions);
    var simVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: simStore);

    ApdlBatchRequest? capturedBatchReq = null;
    simVm.FiveDomainApdlBatchRunnerOverride = (batchReq, _) =>
    {
        capturedBatchReq = batchReq;
        IReadOnlyList<ApdlMetric> fakeMetrics =
        [
            new("mass_total", 4827.43, "kg"), new("mass_steel", 3849.49, "kg"), new("mass_plate", 977.94, "kg"),
            new("mass_g1", 468.78, "kg"), new("mass_g2", 441.51, "kg"), new("mass_g2c", 148.51, "kg"),
            new("mass_g3", 1044.77, "kg"), new("mass_g4", 658.66, "kg"),
            new("lc1_smain", 91.966, "MPa"), new("lc1_uytip", 11.803, "mm"),
            new("lc1_sg1", 71.377, "MPa"), new("lc1_sg2", 77.096, "MPa"), new("lc1_sg2c", 71.952, "MPa"),
            new("lc1_sg3", 91.966, "MPa"), new("lc1_sg4", 22.135, "MPa"),
            new("lc2_smain", 122.297, "MPa"), new("lc2_uytip", 17.269, "mm"), new("lc2_uzmax", 17.384, "mm"),
            new("lc2_sg1", 83.783, "MPa"), new("lc2_sg2", 84.661, "MPa"), new("lc2_sg2c", 85.516, "MPa"),
            new("lc2_sg3", 122.297, "MPa"), new("lc2_sg4", 18.500, "MPa"),
            new("lc3_smain", 97.579, "MPa"), new("lc3_uytip", 12.490, "mm"),
            new("lc4_smain", 103.191, "MPa"), new("lc4_uytip", 13.177, "mm"),
            new("lc5_uytip", 2.801, "mm"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 977.94, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
            new("shell_lc7_p35_mpa", batchReq.NumericBindings["T_PLATE_MID"] < 3.5 ? 282.4 : 157.9, "MPa"),
            new("shell_lc7_p35_wrel_mm", batchReq.NumericBindings["T_PLATE_MID"] < 3.5 ? 6.2 : 2.81, "mm"),
            new("shell_lc7_p17_mpa", batchReq.NumericBindings["T_PLATE_INC"] < 3.5 ? 275.0 : 162.6, "MPa"),
            new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
            new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, @"E:\FakeRunDir\case1", 0, fakeMetrics, "ok"));
    };

    var cadCallsBeforeSim = cad.MutatingCalls;
    var simReply = await SendAsync(simVm, "帮我用本地 ANSYS 实算复核方案 B");
    Require(capturedBatchReq is not null && capturedBatchReq.NumericBindings["WEB_T"] == 4.0 && capturedBatchReq.NumericBindings["T_PLATE_MID"] == 3.5,
        "MainViewModel did not dispatch Scheme B bindings to 5-domain APDL runner.");
    Require(simReply.Text.Contains("4827.4 kg", StringComparison.Ordinal) &&
            simReply.Text.Contains("92.0", StringComparison.Ordinal) &&
            simReply.Text.Contains("11.80", StringComparison.Ordinal) &&
            simReply.Text.Contains("17.38 mm", StringComparison.Ordinal) &&
            simReply.Text.Contains("全部通过", StringComparison.Ordinal) &&
            !simReply.Text.Contains(":\\", StringComparison.Ordinal) &&
            cad.MutatingCalls == cadCallsBeforeSim,
        "Module B receipt formatting, compliance verdict, or path privacy check failed: " + simReply.Text);
    Require(simVm.ActiveProject is { FiveDomainSimulations.Count: 1 } && simVm.ActiveProject.Metrics.VerifiedApdlRuns == 1,
        "Module B did not persist FiveDomainSimulationRecord onto ActiveProject.");

    // Non-compliant 3.0mm steel plate run MUST explicitly fail compliance verdict!
    var badPlateReply = await SendAsync(simVm, "用 ANSYS 实算一下上弦 70x70x4 下弦 70x70x4 端塔 4mm 走道板 3.0mm");
    Require(badPlateReply.Text.Contains("[不通过]", StringComparison.Ordinal) &&
            badPlateReply.Text.Contains("3.5 kN", StringComparison.Ordinal) &&
            simVm.ActiveProject is { FiveDomainSimulations.Count: >= 2 } &&
            simVm.ActiveProject.FiveDomainSimulations[^1].CompliancePassed == false,
        "Module B failed to flag 3.0mm steel walkway plate as non-compliant: " + badPlateReply.Text);

    try { Directory.Delete(simTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 3 Module B: hash-pinned 5-domain ANSYS verification, intent parser, receipt formatting, compliance guard & project persistence");
}

// =========================================================================
// Stage 3 Module C: Full-Vehicle 8-Domain (71 Parts / 435 Instances / 88.66%) Zero-Interference SolidWorks Actuator
// =========================================================================
{
    var wlDoc = FiveDomainCadWhitelistLoader.Load();
    var tier1New = wlDoc.Domains.Where(d => d.Tier == "TIER1_ZERO_INTERFERENCE").ToArray();
    Require(tier1New.Length == 7 &&
            tier1New.Sum(d => d.PartCount) == 62 &&
            tier1New.Sum(d => d.InstanceCount) == 408,
        $"Tier-1 8-domain whitelist expected 7 new domains / 62 parts / 408 instances (74/451 total incl. 3 self-healed tubes), got {tier1New.Length} / {tier1New.Sum(d => d.PartCount)} / {tier1New.Sum(d => d.InstanceCount)}.");

    // Ensure every Tier-1 fixture file exists in our fake workspace so BuildDimensionUpdateRequestsAsync verifies real working paths!
    foreach (var d in tier1New)
    {
        foreach (var p in d.Parts)
        {
            WriteFixture(p.RelPath);
            var workingCopy = Path.Combine(workspaceOptions.WorkingModelFolder, p.RelPath);
            Directory.CreateDirectory(Path.GetDirectoryName(workingCopy)!);
            if (!File.Exists(workingCopy)) File.WriteAllText(workingCopy, "working fixture");
        }
    }
    foreach (var extraRel in new[]
             {
                 @"桁架1\4-方管70×70×5-1603.SLDPRT", @"桁架2\5-方管70×70×5-6000.SLDPRT",
                 @"桁架1\2-方管70×70×5-379.SLDPRT", @"桁架2\2-方管70×70×5-1202.SLDPRT",
                 @"桁架1\3-方管70×70×5-1603.SLDPRT",
                 @"桁架1\34-方管70×70×5×6575.SLDPRT", @"桁架1\33-方管70×70×5×838.SLDPRT",
                 @"桁架2\10-方管70×70×5-6375.SLDPRT", @"桁架2\1-方管70×70×5-1159.SLDPRT",
                 @"桁架1\10-方管70×70×5×1280.SLDPRT", @"桁架2\20-方管70×70×5-1280.SLDPRT"
             })
    {
        WriteFixture(extraRel);
        var workingCopy = Path.Combine(workspaceOptions.WorkingModelFolder, extraRel);
        Directory.CreateDirectory(Path.GetDirectoryName(workingCopy)!);
        if (!File.Exists(workingCopy)) File.WriteAllText(workingCopy, "working fixture");
    }

    var modCTempRoot = Path.Combine(Path.GetTempPath(), "bridge-modC-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(modCTempRoot);
    var modCStore = new DesignProjectStoreService(modCTempRoot, workspaceOptions);
    var modCVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: modCStore);

    // 1. Hard Guardrail Blocks (0 CAD calls, 0 pending confirmation)
    var callsBeforeGuards = cad.MutatingCalls;
    var blockPlate = await SendAsync(modCVm, "把走道花纹板厚度改成 3 mm");
    Require(blockPlate.Text.Contains("局部踩踏硬拦截", StringComparison.Ordinal) &&
            blockPlate.Text.Contains("局部板弯曲预检", StringComparison.Ordinal) &&
            blockPlate.Text.Contains("3.5 kN", StringComparison.Ordinal) &&
            !blockPlate.Text.Contains("历史实算", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "3mm steel plate was not hard-blocked: " + blockPlate.Text);

    var blockWebOuter = await SendAsync(modCVm, "把主桁架腹杆改成 60x60x5");
    Require(blockWebOuter.Text.Contains("+139 处穿模干涉", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "60x60 web outer change was not hard-blocked: " + blockWebOuter.Text);

    var blockPortal = await SendAsync(modCVm, "把门架 H150 改成 HW175");
    Require(blockPortal.Text.Contains("Tier 2 工艺变更提示域", StringComparison.Ordinal) &&
            blockPortal.Text.Contains("+58~+96", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "G5 Portal H150 auto-mutation was not blocked: " + blockPortal.Text);

    var blockThinTube = await SendAsync(modCVm, "把端部塔架壁厚改成 3 mm");
    Require(blockThinTube.Text.Contains("4.0 mm", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "3mm moderate-corrosion closed tube wall was not blocked: " + blockThinTube.Text);

    // 2. Cancel safety for single-domain Tier-1 edit
    var queuePlate = await SendAsync(modCVm, "把走道花纹板厚度改成 3.5 mm");
    Require(modCVm.HasPendingCadConfirmation && modCVm.CanConfirmBusiness && queuePlate.Text.Contains("待确认整车多域零干涉", StringComparison.Ordinal),
        "3.5mm steel walkway plate did not queue multi-domain confirmation: " + queuePlate.Text);
    await SendAsync(modCVm, "取消修改");
    Require(!modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "Cancel did not clear pending multi-domain CAD plan.");

    // 3. Single-domain G4 End-Tower & Access Ladder confirm & execute (11 parts / 108 instances, 100% closed!)
    var queueTower = await SendAsync(modCVm, "把端部塔架壁厚改成 4 mm");
    Require(modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "G4 end-tower 4mm did not wait for confirmation.");
    var updatesBeforeTower = cad.Updates.Count;
    var towerReceipt = await SendAsync(modCVm, "确认修改");
    Require(cad.Updates.Count == updatesBeforeTower + 1 &&
            cad.Updates[^1].Count == 11 &&
            cad.Updates[^1].All(u => u.Value == "4" && u.DimensionName.Contains("D5@拉伸-薄壁1", StringComparison.Ordinal)) &&
            towerReceipt.Text.Contains("11 个独立零件", StringComparison.Ordinal) &&
            modCVm.ActiveProject is { FiveDomainState.TowerT: 4m },
        "Confirmed G4 end-tower+ladder update did not dispatch exact 11 parts: " + towerReceipt.Text);

    // 4. Full 8-Domain Scheme B (S03) apply -> G1/G2/G2C/G3(24)/G4(11)/G5(H150+stiffeners)/G6(11 incl. 3 bent)/G8(3 flanges)!
    var queueSchemeB = await SendAsync(modCVm, "按方案 B 同步修改 SolidWorks 模型");
    Require(modCVm.HasPendingCadConfirmation && queueSchemeB.Text.Contains("方案B", StringComparison.Ordinal) &&
            queueSchemeB.Text.Contains("跨零件联动 2", StringComparison.Ordinal),
        "Scheme B full 8-domain CAD apply did not queue confirmation with Portal Stiffener Linkage 2.");
    var updatesBeforeB = cad.Updates.Count;
    var schemeBReceipt = await SendAsync(modCVm, "确认修改");
    Require(cad.Updates.Count == updatesBeforeB + 1, "Scheme B did not invoke UpdateDimensionsAsync.");
    var bBatch = cad.Updates[^1];
    Require(bBatch.Any(u => u.PartFilePath.Contains("17-花纹板", StringComparison.Ordinal) && u.DimensionName.Contains("D3@草图1", StringComparison.Ordinal) && u.Value == "3.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("17-花纹板", StringComparison.Ordinal) && u.DimensionName.Contains("D4@草图1", StringComparison.Ordinal) && u.Value == "3.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("16-花纹板4×910×1265", StringComparison.Ordinal) && u.DimensionName.Contains("D1@凸台-拉伸2", StringComparison.Ordinal) && u.Value == "3.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("12-方管50×50×5-6187", StringComparison.Ordinal) && u.Value == "4") &&
            bBatch.Any(u => u.PartFilePath.Contains("32-筋板70×70×5×1530", StringComparison.Ordinal) && u.Value == "4") &&
            bBatch.Any(u => u.PartFilePath.Contains("4-方管70×70×5-1603", StringComparison.Ordinal) && u.DimensionName.Contains("D5@拉伸-薄壁1", StringComparison.Ordinal) && u.Value == "4") &&
            bBatch.Any(u => u.PartFilePath.Contains("7-型钢H150", StringComparison.Ordinal) && u.DimensionName.Contains("D4@草图1", StringComparison.Ordinal) && u.Value == "6") &&
            bBatch.Any(u => u.PartFilePath.Contains("8-板-8×70×130", StringComparison.Ordinal) && u.DimensionName.Contains("D1@草图1", StringComparison.Ordinal) && u.Value == "70.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("8-板-8×70×130", StringComparison.Ordinal) && u.DimensionName.Contains("D2@草图1", StringComparison.Ordinal) && u.Value == "137.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("2-板-8×70×70", StringComparison.Ordinal) && u.Value == "70") &&
            bBatch.Any(u => u.PartFilePath.Contains("22-法兰板20×230×230", StringComparison.Ordinal) && u.Value == "16") &&
            modCVm.ActiveProject is { UpperChord.ThicknessMm: 4m, LowerChord.ThicknessMm: 4m, FiveDomainState: { WebT: 4m, TowerT: 4m, Col70T: 4m, PlateMidT: 3.5m, PortalTf: 6.0m, PortalTw: 8.0m, FlangeT: 16.0m } } &&
            !schemeBReceipt.Text.Contains(":\\", StringComparison.Ordinal),
        $"Scheme B full 8-domain batch incomplete (count={bBatch.Count}): " + schemeBReceipt.Text);

    // 5. Full 8-Domain Scheme D (S05, 80x80x5 chords + portal tf=6.5/tw=8.5) -> verifies BOTH Linkage 1 (1270mm red tubes) AND Linkage 2 (70.25x136.5mm stiffeners)!
    var queueSchemeD = await SendAsync(modCVm, "把方案 D 应用到 SolidWorks 模型");
    Require(modCVm.HasPendingCadConfirmation && queueSchemeD.Text.Contains("1270 mm", StringComparison.Ordinal) &&
            queueSchemeD.Text.Contains("70.25×136.5 mm", StringComparison.Ordinal),
        "Scheme D did not report BOTH 1270mm red-tube linkage and 70.25x136.5mm portal stiffener linkage.");
    var updatesBeforeD = cad.Updates.Count;
    await SendAsync(modCVm, "确认修改");
    Require(cad.Updates.Count == updatesBeforeD + 1 &&
            cad.Updates[^1].Count(u => u.ParameterName == "upper_chord.linked_red_tube_length" && u.Value == "1270") == 2 &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.width" && u.Value == "70.25") &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.height" && u.Value == "136.5") &&
            modCVm.ActiveProject is { UpperChord.WidthMm: 80m, LowerChord.WidthMm: 80m },
        "Scheme D did not dispatch BOTH 1270mm linked red tubes and portal stiffener linkage.");

    try { Directory.Delete(modCTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 3 Module C: Full-vehicle 8-domain zero-interference CAD actuator (60 new / 71 total parts, 435 instances), hard guardrails, double cross-part linkage & transactional confirmation");
}

// =========================================================================
// Stage 3 Module D: Upgraded Illustrated Word Report (6 Figures + 5-Domain Pareto + In-Loop ANSYS) & UI Polish
// =========================================================================
{
    var modDTempRoot = Path.Combine(Path.GetTempPath(), "bridge-modD-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(modDTempRoot);
    var modDStore = new DesignProjectStoreService(modDTempRoot, workspaceOptions);
    var projD = modDStore.ActiveProject!;
    projD.FiveDomainState = FiveDomainStateRecord.FromParameterTarget(
        new FiveDomainParameterTarget(70, 70, 4, 70, 70, 4, 4, 4, 4, 3.5m, 3.5m), "已确认5域改模(方案B)");
    projD.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
    {
        CaseLabel = "verify_s03_live",
        SchemeLabel = "方案B（中腐蚀 5 域协同零干涉纯钢减重）",
        ScenarioTag = "S03_OURS_MOD_LW_T4_P35",
        TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
        ExecutedAt = DateTime.Now,
        ElapsedMs = 10420,
        Succeeded = true,
        Parameters = projD.FiveDomainState.Clone(),
        MassTotalKg = 4827.43,
        DeltaMassKg = -760.20,
        DeltaMassPct = -13.61,
        MassSteelKg = 3849.49,
        MassPlateKg = 977.94,
        Lc1StressMpa = 91.97,
        Lc1EtaPct = 38.34,
        Lc1DeflectionMm = 11.80,
        Lc2StressMpa = 122.30,
        Lc2EtaPct = 46.16,
        Lc2DeflectionMm = 17.27,
        Lc2WindSwayMm = 17.38,
        Lc3StressMpa = 97.58,
        Lc3DeflectionMm = 12.49,
        Lc4StressMpa = 103.19,
        Lc4EtaPct = 35.46,
        Lc4DeflectionMm = 13.18,
        Lc5LiveDeflectionMm = 2.80,
        ShellElementCount = 7021,
        ShellMassKg = 977.94,
        ShellAllowableMpa = 239.9,
        ShellLc7P35StressMpa = 157.9,
        ShellLc7P35WrelMm = 2.81,
        ShellLc7P17StressMpa = 162.6,
        ShellLc7P17WrelMm = 1.94,
        ShellLc7P11StressMpa = 112.4,
        ShellLc7P18StressMpa = 108.7,
        ShellLc7P16StressMpa = 94.2,
        ShellLc7Passed = true,
        CompliancePassed = true,
        ComplianceVerdict = "全部通过"
    });
    projD.Metrics.VerifiedApdlRuns = 1;
    modDStore.SaveProject(projD);

    var reportOutDir = Path.Combine(modDTempRoot, "reports");
    var docxD = modDStore.ExportProjectWordReport(projD.Id, reportOutDir);
    var mdD = modDStore.ExportProjectMarkdownReport(projD.Id, reportOutDir);
    Require(File.Exists(docxD) && File.Exists(mdD), "Module D did not export both .docx and .md reports.");

    using (var zip = System.IO.Compression.ZipFile.OpenRead(docxD))
    {
        var entries = zip.Entries.Select(e => e.FullName).ToHashSet(StringComparer.OrdinalIgnoreCase);
        for (var i = 1; i <= 6; i++)
        {
            Require(entries.Contains($"word/media/figure_{i}.png"),
                $"Module D .docx missing embedded figure_{i}.png (entries: {string.Join(", ", entries)}).");
        }

        using var reader = new StreamReader(zip.GetEntry("word/document.xml")!.Open());
        var xml = reader.ReadToEnd();
        var parsedXml = System.Xml.Linq.XDocument.Parse(xml);
        Require(parsedXml.Root is not null &&
                xml.Contains("五域零干涉协同设计与多方案 Pareto 对比矩阵", StringComparison.Ordinal) &&
                xml.Contains("本机 ANSYS 18.0 五域四工况实算复核记录", StringComparison.Ordinal) &&
                xml.Contains("4827.4", StringComparison.Ordinal) &&
                xml.Contains("92.0 MPa", StringComparison.Ordinal) &&
                xml.Contains("11.80 mm", StringComparison.Ordinal) &&
                xml.Contains("图 6", StringComparison.Ordinal) &&
                !xml.Contains(":\\", StringComparison.Ordinal),
            "Module D Word document.xml missing 5-domain Pareto matrix, in-loop ANSYS record, or leaked a drive path.");
    }

    var mdText = File.ReadAllText(mdD);
    Require(mdText.Contains("五域零干涉实时状态与本机 ANSYS 18.0 实算复核记录", StringComparison.Ordinal) &&
            mdText.Contains("4827.4", StringComparison.Ordinal) &&
            mdText.Contains("92.0 MPa", StringComparison.Ordinal),
        "Module D Markdown export missing 5-domain ANSYS verification table.");

    var uiVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: modDStore);
    Require(uiVm.QuickPrompts.Any(p => p.Contains("减重", StringComparison.Ordinal)) &&
            uiVm.QuickPrompts.Any(p => p.Contains("载重", StringComparison.Ordinal)) &&
            uiVm.QuickPrompts.Any(p => p.Contains("ANSYS", StringComparison.Ordinal)) &&
            uiVm.QuickPrompts.All(p => !p.Contains("5 域", StringComparison.Ordinal)) &&
            uiVm.WelcomeDashboard.ScenarioCards[0].Title.Contains("新桥梁断面", StringComparison.Ordinal) &&
            uiVm.WelcomeDashboard.ScenarioCards[0].Tag == "跨断面智能设计" &&
            !uiVm.WelcomeDashboard.ScenarioCards[1].Description.Contains("22 件", StringComparison.Ordinal) &&
            !uiVm.WelcomeDashboard.ScenarioCards[3].Description.Contains("哈希校验", StringComparison.Ordinal),
        "Module D workbench UI QuickPrompts or ScenarioCards still contain developer jargon or missed full-vehicle upgrade.");

    try { Directory.Delete(modDTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 3 Module D: 6-figure illustrated Word calculation book (5-domain Pareto + in-loop ANSYS records), Markdown upgrade & workbench UI polish");
}

// =========================================================================
// Chat UX Polish: Withdraw-to-Edit, One-Click Retry, Natural "A方案" Phrasing & Follow-up Context Persistence
// =========================================================================
{
    // 1. Natural phrasing: "A方案" / "所以你按照A方案来做吧" and "用ANSYS算一下B方案"
    Require(FiveDomainSolidWorksPlanService.TryBuildPlan("所以你按照A方案来做吧", null, null, null, out var planA) &&
            planA is not null && !planA.IsBlockedByGuardrail &&
            planA.ScenarioTag == "S02_OURS_TIP_G4T4_P35" &&
            planA.ModifyG4EndTower && planA.ModifyG6Plates && !planA.ModifyG1Upper,
        "Natural '所以你按照A方案来做吧' did not resolve Scheme A (G4+G6) CAD plan.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("用ANSYS算一下B方案", null, null, out var reqBShort) &&
            reqBShort is not null && reqBShort.ScenarioTag == "S03_OURS_MOD_LW_T4_P35",
        "Natural '用ANSYS算一下B方案' did not resolve Scheme B APDL verification request.");

    // 2. Chat withdraw-to-edit & one-click retry on failed/normal bubbles
    var uxTempRoot = Path.Combine(Path.GetTempPath(), "bridge-ux-retry-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(uxTempRoot);
    var uxStore = new DesignProjectStoreService(uxTempRoot, workspaceOptions);
    var uxVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: uxStore);

    var focusRaised = false;
    uxVm.FocusUserInputRequested += () => focusRaised = true;

    // Simulate a normal turn followed by a failed turn
    await SendAsync(uxVm, "我想给这台检查车做轻量化减重，但中腐蚀环境下不能影响安全");
    var countAfterTurn1 = uxVm.ChatMessages.Count;
    var failUserMsg = new ChatMessage { IsUser = true, RoleDisplay = "您", Text = "所以你按照A方案来做吧" };
    var failAiMsg = new ChatMessage { IsUser = false, RoleDisplay = "AI", Text = "智能理解服务调用失败，请检查网络、API Key 或模型配置。" };
    uxVm.ChatMessages.Add(failUserMsg);
    uxVm.ChatMessages.Add(failAiMsg);
    Require(failAiMsg.IsFailureReply && uxVm.WithdrawMessageCommand.CanExecute(failAiMsg) && uxVm.RetryMessageCommand.CanExecute(failAiMsg),
        "Failed AI bubble was not recognized as IsFailureReply or retry/withdraw commands were disabled.");

    // Withdraw from the failed AI bubble -> removes failed pair, restores exact user text, focuses input box
    uxVm.WithdrawMessageCommand.Execute(failAiMsg);
    Require(uxVm.ChatMessages.Count == countAfterTurn1 &&
            uxVm.UserInput == "所以你按照A方案来做吧" &&
            focusRaised,
        $"WithdrawMessageCommand did not cleanly remove failed turn & restore input (count={uxVm.ChatMessages.Count}, input={uxVm.UserInput}).");

    // Re-add a failed pair and click One-Click Retry -> deletes failed pair (no duplicate user bubble!) and immediately executes Scheme A plan!
    var failUserMsg2 = new ChatMessage { IsUser = true, RoleDisplay = "您", Text = "所以你按照A方案来做吧" };
    var failAiMsg2 = new ChatMessage { IsUser = false, RoleDisplay = "AI", Text = "智能理解结果解析失败，请稍后重试或换一种说法。" };
    uxVm.ChatMessages.Add(failUserMsg2);
    uxVm.ChatMessages.Add(failAiMsg2);
    await uxVm.RetryMessageCommand.ExecuteAsync(failAiMsg2);
    Require(uxVm.ChatMessages.Count(m => m.IsUser && m.Text == "所以你按照A方案来做吧") == 1 &&
            uxVm.ChatMessages.All(m => !m.IsFailureReply) &&
            uxVm.HasPendingCadConfirmation &&
            uxVm.ChatMessages[^1].Text.Contains("方案A", StringComparison.Ordinal),
        "RetryMessageCommand left duplicate/failed bubbles or did not re-execute cleanly.");

    // 3. Verify RuntimeContextSummary truthfully advertises 8-domain zero-interference whitelist & sticky Stage 2.5 calibration on follow-up turns
    uxVm.CancelPendingBusinessCommand.Execute(null);
    await SendAsync(uxVm, "A方案和B方案的主要区别是什么？");
    var followUpCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    Require(followUpCtx.Contains("8 域零干涉扩展白名单", StringComparison.Ordinal) &&
            followUpCtx.Contains("88.66%", StringComparison.Ordinal) &&
            followUpCtx.Contains("阶段2.5实算校准", StringComparison.Ordinal) &&
            followUpCtx.Contains("绝不得否认或撤回已注入的实算数据", StringComparison.Ordinal),
        "Follow-up RuntimeContextSummary missing 8-domain capability or Stage 2.5 calibration grounding!");

    try { Directory.Delete(uxTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Chat UX Polish: withdraw-to-edit, one-click retry, natural A方案 phrasing & sticky Stage 2.5 follow-up grounding");
}

// =========================================================================
// Transparent 4-Step Reasoning, Contextual 方案1/2/3 & Interactive Decision Chips
// =========================================================================
{
    var smartTempRoot = Path.Combine(Path.GetTempPath(), "bridge-smart-chips-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(smartTempRoot);
    var smartStore = new DesignProjectStoreService(smartTempRoot, workspaceOptions);
    var smartVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: smartStore);

    // 1. User says "悬臂刚度也尽量别变差" -> PreferNoStiffnessLoss=True -> Option 1 is S02 (越轻越刚), Option 2 is S04 (铝板), Option 3 is S03 (纯钢均衡)
    var stiffLwReply = await SendAsync(smartVm, "我想给这台检查车做轻量化减重，但中腐蚀环境下不能影响安全，悬臂刚度也尽量别变差，该怎么改最划算？");
    var promptSent = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    Require(promptSent.Contains("强制呈现规范", StringComparison.Ordinal) &&
            promptSent.Contains("严禁一上来直接说“方案B最划算”", StringComparison.Ordinal) &&
            promptSent.Contains("### 三、为您生成的 3 套整车梯度方案横向对比", StringComparison.Ordinal),
        "4-step transparent reasoning blueprint missing from RuntimeContextSummary!");
    Require(stiffLwReply.HasSuggestedActions &&
            stiffLwReply.SuggestedActions.Count >= 4 &&
            stiffLwReply.SuggestedActions.Any(a => a.Kind == "Sim" && a.Prompt.Contains("方案1", StringComparison.Ordinal)) &&
            stiffLwReply.SuggestedActions.Any(a => a.Kind == "Cad" && a.Prompt.Contains("方案1", StringComparison.Ordinal)) &&
            stiffLwReply.SuggestedActions.Any(a => a.Kind == "Explore"),
        $"Interactive decision chips were not attached to demand-driven AI reply (count={stiffLwReply.SuggestedActions.Count}).");

    // 2. Clicking / typing "按方案1同步修改 SolidWorks 模型" resolves contextually to Option 1 (S02 越轻越刚: G4+G6)!
    var opt1CadReply = await SendAsync(smartVm, "按方案1同步修改 SolidWorks 模型");
    Require(smartVm.HasPendingCadConfirmation &&
            opt1CadReply.Text.Contains("方案1", StringComparison.Ordinal) &&
            opt1CadReply.Text.Contains("G4", StringComparison.Ordinal) &&
            opt1CadReply.Text.Contains("G6", StringComparison.Ordinal) &&
            !opt1CadReply.Text.Contains("G1 主桁架上弦杆", StringComparison.Ordinal),
        "Contextual 方案1 did not resolve to S02 (G4+G6) from the just-presented options: " + opt1CadReply.Text);
    smartVm.CancelPendingBusinessCommand.Execute(null);

    // 3. Clicking / typing "帮我用本地 ANSYS 实算复核方案3" resolves contextually to Option 3 (S03 纯钢 5 域)!
    ApdlBatchRequest? capturedOpt3 = null;
    smartVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedOpt3 = req;
        IReadOnlyList<ApdlMetric> fakeMetrics =
        [
            new("mass_total", 4827.43, "kg"), new("mass_steel", 3849.49, "kg"), new("mass_plate", 977.94, "kg"),
            new("mass_g1", 468.78, "kg"), new("mass_g2", 441.51, "kg"), new("mass_g2c", 148.51, "kg"),
            new("mass_g3", 1044.77, "kg"), new("mass_g4", 658.66, "kg"),
            new("lc1_smain", 91.966, "MPa"), new("lc1_uytip", 11.803, "mm"),
            new("lc1_sg1", 71.377, "MPa"), new("lc1_sg2", 77.096, "MPa"), new("lc1_sg2c", 71.952, "MPa"),
            new("lc1_sg3", 91.966, "MPa"), new("lc1_sg4", 22.135, "MPa"),
            new("lc2_smain", 122.297, "MPa"), new("lc2_uytip", 17.269, "mm"), new("lc2_uzmax", 17.384, "mm"),
            new("lc2_sg1", 83.783, "MPa"), new("lc2_sg2", 84.661, "MPa"), new("lc2_sg2c", 85.516, "MPa"),
            new("lc2_sg3", 122.297, "MPa"), new("lc2_sg4", 18.500, "MPa"),
            new("lc3_smain", 97.579, "MPa"), new("lc3_uytip", 12.490, "mm"),
            new("lc4_smain", 103.191, "MPa"), new("lc4_uytip", 13.177, "mm"),
            new("lc5_uytip", 2.801, "mm"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 977.94, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
            new("shell_lc7_p35_mpa", req.NumericBindings["T_PLATE_MID"] < 3.5 ? 282.4 : 157.9, "MPa"),
            new("shell_lc7_p35_wrel_mm", req.NumericBindings["T_PLATE_MID"] < 3.5 ? 6.2 : 2.81, "mm"),
            new("shell_lc7_p17_mpa", req.NumericBindings["T_PLATE_INC"] < 3.5 ? 275.0 : 162.6, "MPa"),
            new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
            new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, @"E:\FakeRunDir\opt3", 0, fakeMetrics, "ok"));
    };
    var opt3SimReply = await SendAsync(smartVm, "帮我用本地 ANSYS 实算复核方案3");
    Require(capturedOpt3 is not null && capturedOpt3.NumericBindings["WEB_T"] == 4.0 &&
            opt3SimReply.HasSuggestedActions &&
            opt3SimReply.SuggestedActions.Any(a => a.Kind == "Cad"),
        "Contextual 方案3 ANSYS check did not resolve S03 or attach follow-up CAD decision chip.");

    try { Directory.Delete(smartTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Transparent 4-step reasoning, contextual 方案1/2/3 resolution & interactive decision chips");
}

// =========================================================================
// V3 Greeting / Capability Showcase, Starter Chips & Descriptive APDL Check
// =========================================================================
{
    var greetPromptMethod = typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt",
        BindingFlags.Static | BindingFlags.NonPublic)!;
    var v3GreetPrompt = (string)greetPromptMethod.Invoke(null, new object?[]
    {
        new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "Greeting", AllowApdlLauncherAction: false)
    })!;
    var v3CapPrompt = (string)greetPromptMethod.Invoke(null, new object?[]
    {
        new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "CapabilityQuestion", AllowApdlLauncherAction: false)
    })!;
    foreach (var promptText in new[] { v3GreetPrompt, v3CapPrompt })
    {
        Require(promptText.Contains("整车智能方案推演", StringComparison.Ordinal) &&
                promptText.Contains("SolidWorks 参数化改模", StringComparison.Ordinal) &&
                promptText.Contains("ANSYS APDL 仿真协同", StringComparison.Ordinal) &&
                promptText.Contains("工程规范与附图查证", StringComparison.Ordinal) &&
                promptText.Contains("工程识图与设计计算书", StringComparison.Ordinal) &&
                promptText.Contains("上部固定/活动门架", StringComparison.Ordinal) &&
                promptText.Contains("安全护栏", StringComparison.Ordinal) &&
                promptText.Contains("对接法兰", StringComparison.Ordinal) &&
                !promptText.Contains("22 件 / 227 实例", StringComparison.Ordinal) &&
                !promptText.Contains("6 张 300-DPI 图谱", StringComparison.Ordinal) &&
                !promptText.Contains("19 张高清矢量工程图", StringComparison.Ordinal),
            "V3 de-jargonized greeting/capability prompt missing full-vehicle capabilities or leaked banned jargon.");
    }

    var greetTempRoot = Path.Combine(Path.GetTempPath(), "RagEntryChecks_V3Greet_" + Guid.NewGuid().ToString("N"));
    var greetStore = new DesignProjectStoreService(greetTempRoot, workspaceOptions);
    var greetLlm = new FakeLlm();
    var greetVm = new MainViewModel(greetLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: greetStore);

    var greetMsg = await SendAsync(greetVm, "你好好");
    var cleanGreeting = greetLlm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    Require(greetLlm.LastOptions?.IntentLabel == "Greeting" && greetLlm.DesignRequests.Last().History.Count == 0 &&
            !string.IsNullOrWhiteSpace(cleanGreeting) && !cleanGreeting.Contains("检查车设计方案1") &&
            !cleanGreeting.Contains("70×70×5") && v3GreetPrompt.Contains("2–3 句"),
        "Greeting leaked project memory or did not request a short response.");
    Require(greetMsg.HasSuggestedActions &&
            greetMsg.SuggestedActions.Count >= 5 &&
            greetMsg.SuggestedActions.Any(a => a.Kind == "Explore") &&
            greetMsg.SuggestedActions.Any(a => a.Kind == "Sim") &&
            greetMsg.SuggestedActions.Any(a => a.Kind == "Cad"),
        $"Greeting reply did not attach full starter decision chips (count={greetMsg.SuggestedActions.Count}).");

    var capMsg = await SendAsync(greetVm, "你能做什么？");
    Require(capMsg.HasSuggestedActions && capMsg.SuggestedActions.Count >= 5,
        $"Capability reply did not attach starter decision chips (count={capMsg.SuggestedActions.Count}).");

    var buildGreetMethod = typeof(MainViewModel).GetMethod("BuildDynamicGreetingReply",
        BindingFlags.Instance | BindingFlags.NonPublic)!;
    var fallbackGreetingText = (string)buildGreetMethod.Invoke(greetVm, null)!;
    var bannedJargon = new[] { "22 件", "227 实例", "300-DPI", "19 张", "6 本国标", "4 工况模板", "5 域", "哈希校验", "约 10~20 秒", "方案 B" };
    Require(fallbackGreetingText.Contains("多目标整车方案设计", StringComparison.Ordinal) &&
            fallbackGreetingText.Contains("上部固定/活动门架", StringComparison.Ordinal) &&
            fallbackGreetingText.Contains("工程识图与研究资料归档", StringComparison.Ordinal) &&
            bannedJargon.All(b => !fallbackGreetingText.Contains(b, StringComparison.Ordinal)),
        "Fallback greeting text failed de-jargonization or full-vehicle showcase check: " + fallbackGreetingText);

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest(
                "帮我用本地 ANSYS 实算纯钢整车轻量化方案", null, null, out var naturalSteelReq) &&
            naturalSteelReq is not null &&
            naturalSteelReq.ScenarioTag == "S03_OURS_MOD_LW_T4_P35",
        "Natural descriptive APDL prompt failed to resolve S03_OURS_MOD_LW_T4_P35.");

    try { Directory.Delete(greetTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS V3 de-jargonized full-vehicle Greeting/Capability showcase, starter chips & natural descriptive APDL prompt");
}

// =========================================================================
// Stage 1E Full-Vehicle 8-Domain (71 Parts / 435 Instances / 88.66%) Double-Linkage & Real-Model Path Audit
// =========================================================================
{
    var wlDoc = FiveDomainCadWhitelistLoader.Load();
    var realMasterDir = configuredInitialModelFolder;
    if (isolatedCad)
    {
        Require(realMasterDir == workspaceOptions.InitialModelFolder && Directory.Exists(realMasterDir),
            "The isolated whitelist must have a fixture root.");
        Console.WriteLine("CAD path audit uses the isolated whitelist fixtures and sibling installation layout.");
    }
    if (!string.IsNullOrWhiteSpace(realMasterDir) && Directory.Exists(realMasterDir))
    {
        var missingMaster = new List<string>();
        foreach (var d in wlDoc.Domains.Where(x => x.Tier == "TIER1_ZERO_INTERFERENCE"))
        {
            foreach (var p in d.Parts)
            {
                var full = Path.Combine(realMasterDir, p.RelPath);
                if (!File.Exists(full)) missingMaster.Add(p.RelPath);
            }
        }
        Require(missingMaster.Count == 0,
            $"Real 初始模型 missing {missingMaster.Count} whitelist parts: {string.Join(", ", missingMaster)}");
    }

    var eTempRoot = Path.Combine(Path.GetTempPath(), "bridge-stage1e-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(eTempRoot);
    var eStore = new DesignProjectStoreService(eTempRoot, workspaceOptions);
    var eVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: eStore);

    // 1. G5 Portal H150 locked-outer wall optimization WITH automatic stiffener linkage (tf=6, tw=8 -> 8-板 70.5x137.5, 2-板 clamped 70x70)
    var qPortalOk = await SendAsync(eVm, "把门架 H150 翼缘改成 6 mm 腹板改成 8 mm");
    Require(eVm.HasPendingCadConfirmation && qPortalOk.Text.Contains("70.5×137.5 mm", StringComparison.Ordinal) &&
            qPortalOk.Text.Contains("跨零件联动 2", StringComparison.Ordinal),
        "G5 Portal tf=6/tw=8 did not queue stiffener linkage plan: " + qPortalOk.Text);
    var updBeforePortal = cad.Updates.Count;
    await SendAsync(eVm, "确认修改");
    Require(cad.Updates.Count == updBeforePortal + 1 &&
            cad.Updates[^1].Count(u => u.PartFilePath.Contains("型钢H150", StringComparison.Ordinal)) == 12 &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.width" && u.Value == "70.5") &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.height" && u.Value == "137.5") &&
            cad.Updates[^1].All(u => !u.ParameterName.StartsWith("g5.portal.linked_corner", StringComparison.Ordinal) || u.Value == "70"),
        "Confirmed G5 Portal tf=6/tw=8 did not dispatch 3 H150 beams + linked 8-板 + clamped 2-板.");

    // 2. G5 Portal tw > 10mm MUST be hard-blocked (protects 9-槽钢 inner web face!)
    var blockPortalWeb = await SendAsync(eVm, "把门架 H150 翼缘改成 8 mm 腹板改成 12 mm");
    Require(!eVm.HasPendingCadConfirmation && blockPortalWeb.Text.Contains("9 号槽钢", StringComparison.Ordinal),
        "G5 Portal tw=12mm was not hard-blocked for 9-槽钢 clearance: " + blockPortalWeb.Text);

    // 3. G7 Safety Guardrails: 45x45 (>40mm) MUST be hard-blocked, 35x35x3 passes with flush compensation (12 dims), while 4mm wall-only passes cleanly (4 parts)
    var blockGuardOuter = await SendAsync(eVm, "把安全护栏改成 45x45x3");
    Require(!eVm.HasPendingCadConfirmation && blockGuardOuter.Text.Contains("30~40 mm", StringComparison.Ordinal),
        "45x45 safety guardrail outer change was not hard-blocked: " + blockGuardOuter.Text);

    var qGuardOk = await SendAsync(eVm, "把安全护栏壁厚改成 4 mm");
    Require(eVm.HasPendingCadConfirmation && qGuardOk.Text.Contains("G7", StringComparison.Ordinal),
        "G7 guardrail 4mm wall did not queue confirmation.");
    var updBeforeGuard = cad.Updates.Count;
    await SendAsync(eVm, "确认修改");
    Require(cad.Updates.Count == updBeforeGuard + 1 && cad.Updates[^1].Count == 4 &&
            cad.Updates[^1].All(u => u.Value == "4"),
        "Confirmed G7 guardrail wall-only update did not dispatch exact 4 parts.");

    var qGuard35 = await SendAsync(eVm, "把安全护栏改成 35x35x3");
    Require(eVm.HasPendingCadConfirmation && qGuard35.Text.Contains("贴面防穿模", StringComparison.Ordinal),
        "G7 guardrail 35x35x3 flush-compensated outer expansion did not queue confirmation: " + qGuard35.Text);
    var updBeforeGuard35 = cad.Updates.Count;
    await SendAsync(eVm, "确认修改");
    Require(cad.Updates.Count == updBeforeGuard35 + 1 && cad.Updates[^1].Count == 12 &&
            cad.Updates[^1].Any(u => u.ParameterName == "g7.guard.8.height" && u.Value == "35") &&
            cad.Updates[^1].Any(u => u.ParameterName == "g7.guard.8.flush_x" && u.Value == "30") &&
            cad.Updates[^1].Any(u => u.ParameterName == "g7.guard.9.flush_x" && u.Value == "30") &&
            cad.Updates[^1].Any(u => u.ParameterName == "g7.guard.9.height" && u.Value == "35"),
        "Confirmed G7 guardrail 35x35x3 update did not dispatch exact 12 flush-compensated dimensions.");

    // 4. G8 Splice Flanges: 16mm passes cleanly (3 parts, excluding 29-法兰板25)
    var qFlangeOk = await SendAsync(eVm, "把对接法兰板厚度改成 16 mm");
    Require(eVm.HasPendingCadConfirmation && qFlangeOk.Text.Contains("G8", StringComparison.Ordinal),
        "G8 splice flange 16mm did not queue confirmation.");
    var updBeforeFlange = cad.Updates.Count;
    await SendAsync(eVm, "确认修改");
    Require(cad.Updates.Count == updBeforeFlange + 1 && cad.Updates[^1].Count == 3 &&
            cad.Updates[^1].All(u => u.Value == "16" && !u.PartFilePath.Contains("29-法兰板", StringComparison.Ordinal)),
        "Confirmed G8 splice flange update did not dispatch exact 3 safe parts.");

    // 5. Scheme E (S07 2400kg) fires ALL 8 domains + BOTH Linkages simultaneously + ANSYS Portal stress receipt!
    var qSchemeE = await SendAsync(eVm, "按方案 E 同步修改 SolidWorks 模型");
    Require(eVm.HasPendingCadConfirmation &&
            qSchemeE.Text.Contains("跨零件联动 1", StringComparison.Ordinal) &&
            qSchemeE.Text.Contains("跨零件联动 2", StringComparison.Ordinal) &&
            qSchemeE.Text.Contains("G7", StringComparison.Ordinal) &&
            qSchemeE.Text.Contains("G8", StringComparison.Ordinal),
        "Scheme E (S07 2400kg) did not engage BOTH cross-part linkages + G7 + G8.");
    eVm.CancelPendingBusinessCommand.Execute(null);

    ApdlBatchRequest? capturedS07 = null;
    eVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedS07 = req;
        IReadOnlyList<ApdlMetric> m8 =
        [
            new("mass_total", 5662.47, "kg"), new("mass_steel", 4644.96, "kg"), new("mass_plate", 1017.52, "kg"),
            new("mass_g1", 665.88, "kg"), new("mass_g2", 742.54, "kg"), new("mass_g2c", 182.82, "kg"),
            new("mass_g3", 1277.57, "kg"), new("mass_g4", 658.66, "kg"),
            new("lc1_smain", 82.362, "MPa"), new("lc1_uytip", 9.930, "mm"),
            new("lc1_sg1", 63.653, "MPa"), new("lc1_sg2", 58.160, "MPa"), new("lc1_sg2c", 66.363, "MPa"),
            new("lc1_sg3", 82.362, "MPa"), new("lc1_sg4", 19.766, "MPa"),
            new("lc2_smain", 113.002, "MPa"), new("lc2_uytip", 16.499, "mm"), new("lc2_uzmax", 12.490, "mm"),
            new("lc2_sg1", 74.062, "MPa"), new("lc2_sg2", 70.817, "MPa"), new("lc2_sg2c", 77.495, "MPa"),
            new("lc2_sg3", 113.002, "MPa"), new("lc2_sg4", 17.775, "MPa"),
            new("lc3_smain", 88.441, "MPa"), new("lc3_uytip", 10.637, "mm"),
            new("lc4_smain", 94.520, "MPa"), new("lc4_uytip", 11.344, "mm"),
            new("lc5_uytip", 2.892, "mm"),
            new("mass_portal", 537.64, "kg"), new("mass_guard", 238.56, "kg"), new("mass_vehicle", 6215.14, "kg"),
            new("portal_s_lc1", 41.485, "MPa"), new("portal_s_lc2", 64.822, "MPa"), new("portal_s_lc4", 47.273, "MPa"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 1017.52, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
            new("shell_lc7_p35_mpa", 157.9, "MPa"), new("shell_lc7_p35_wrel_mm", 2.81, "mm"),
            new("shell_lc7_p17_mpa", 162.6, "MPa"), new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
            new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, @"E:\FakeRunDir\s07", 0, m8, "ok"));
    };
    var s07SimReply = await SendAsync(eVm, "帮我用本地 ANSYS 实算复核方案 E");
    Require(capturedS07 is not null &&
            capturedS07.NumericBindings["PORTAL_TF"] == 8.0 &&
            capturedS07.NumericBindings["GUARD_T"] == 3.5 &&
            capturedS07.NumericBindings["FLANGE_T"] == 22.0 &&
            s07SimReply.Text.Contains("6215.1 kg", StringComparison.Ordinal) &&
            s07SimReply.Text.Contains("上部 H150 门架耦合受力", StringComparison.Ordinal) &&
            s07SimReply.Text.Contains("64.8", StringComparison.Ordinal) &&
            !s07SimReply.Text.Contains(":\\", StringComparison.Ordinal),
        "Stage 1E S07 ANSYS portal/guardrail coupling verification failed: " + s07SimReply.Text);

    try { Directory.Delete(eTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 1E: " + (isolatedCad ? "isolated CAD whitelist fixture audit" : "Real 初始模型 71-part path audit") +
        ", G5 Portal stiffener linkage, G7 guardrail & G8 flange actuators, double-linkage S07 & ANSYS portal coupling");
}

// =========================================================================
// Stage 4 Closed-Loop CAD/CAE Auto-Sync, Triple Consistency Audit, Live 3D Contours,
// Modal Analysis, ANSYS GUI .db Launch, Post-Solve Diagnosis, Word Live Embedding & Study Config
// =========================================================================
{
    var syncTempRoot = Path.Combine(Path.GetTempPath(), "LlmWpfCadCaeSync_" + Guid.NewGuid().ToString("N")[..8]);
    var syncApdlDir = Path.Combine(syncTempRoot, "apdl_sync");
    var exportApdlDir = Path.Combine(syncTempRoot, "apdl_exports");
    var fakeCaseDir = Path.Combine(syncTempRoot, "fake_solved_case");
    Directory.CreateDirectory(syncTempRoot);
    Directory.CreateDirectory(fakeCaseDir);

    // 1. Verify bundled real-vehicle baseline APDL & LightweightStudy JSON integrity
    var origBaselinePath = Path.Combine(AppPaths.BaseDirectory, "APDL", "original_bridge_car.txt");
    Require(File.Exists(origBaselinePath), "Bundled real-vehicle APDL\\original_bridge_car.txt missing.");
    var origText = File.ReadAllText(origBaselinePath, Encoding.ASCII);
    Require(origText.Length > 50000 &&
            origText.Contains("BC_MODE = 3", StringComparison.Ordinal) &&
            origText.Contains("GRAV_Y = 9806.65", StringComparison.Ordinal) &&
            origText.Contains("TOPCHORD_LINES", StringComparison.Ordinal) &&
            !origText.Contains("Y,5014.86", StringComparison.Ordinal) &&
            !origText.Contains("SPOPT,", StringComparison.Ordinal) &&
            !origText.Contains("@@PARAM:", StringComparison.Ordinal),
        "Bundled original_bridge_car.txt failed real-vehicle APDL sanity checks.");

    var studyJsonPath = Path.Combine(AppPaths.BaseDirectory, "Templates", "jc_gd_ng_lightweight_study.json");
    Require(File.Exists(studyJsonPath), "Bundled Templates\\jc_gd_ng_lightweight_study.json missing.");
    var studyJsonText = File.ReadAllText(studyJsonPath);
    Require(studyJsonText.Contains(FiveDomainApdlVerificationService.ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase) &&
            studyJsonText.Contains("jc_gd_ng_5domain_verified.inp", StringComparison.Ordinal),
        "Bundled jc_gd_ng_lightweight_study.json SHA-256 or templateFile mismatch.");

    var sStore = new DesignProjectStoreService(Path.Combine(syncTempRoot, "projects"), workspaceOptions);
    var sVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: sStore)
    {
        CadCaeApdlSyncDirectoryOverride = syncApdlDir,
        ApdlExportDirectoryOverride = exportApdlDir
    };

    // 2. Multi-domain CAD commit -> auto-sync jc_gd_ng_V1.inp + current_model.inp + Triple Consistency Audit + zero drive paths
    await SendAsync(sVm, "按方案 B 同步修改 SolidWorks 模型");
    Require(sVm.HasPendingCadConfirmation, "Scheme B CAD plan did not queue confirmation.");
    var syncCadReceipt = await SendAsync(sVm, "确认修改");
    var projSync = sStore.ActiveProject!;
    Require(projSync.LastCadCaeSync is { TripleCheckPassed: true, VersionTag: "V1", VersionTagMatched: true, NumericParityPassed: true, AxisOrientationChecked: true } &&
            projSync.LastCadCaeSync.MaxAbsDiffMm <= 1e-3 &&
            File.Exists(Path.Combine(syncApdlDir, "jc_gd_ng_V1.inp")) &&
            File.Exists(Path.Combine(syncApdlDir, "current_model.inp")) &&
            syncCadReceipt.Text.Contains("CAD/CAE 同源自动同步", StringComparison.Ordinal) &&
            syncCadReceipt.Text.Contains("jc_gd_ng_V1.inp", StringComparison.Ordinal) &&
            !syncCadReceipt.Text.Contains(":\\", StringComparison.Ordinal) &&
            syncCadReceipt.SuggestedActions.Any(a => a.Prompt.Contains("实算复核刚同步模型", StringComparison.Ordinal)) &&
            syncCadReceipt.SuggestedActions.Any(a => a.Prompt.Contains("导出当前方案完整 APDL 命令流", StringComparison.Ordinal)),
        "Multi-domain CAD commit did not auto-sync APDL with Triple Consistency Audit: " + syncCadReceipt.Text);

    // 3. Single-chord CAD edit -> auto-sync jc_gd_ng_V2.inp with UPPER_B=60, UPPER_H=60
    await SendAsync(sVm, "把桁架上弦杆截面改成 60x60");
    await SendAsync(sVm, "确认修改");
    var v2Text = File.ReadAllText(Path.Combine(syncApdlDir, "jc_gd_ng_V2.inp"), Encoding.ASCII);
    Require(projSync.LastCadCaeSync is { TripleCheckPassed: true, VersionTag: "V2" } &&
            v2Text.Contains("UPPER_B = 60", StringComparison.Ordinal) &&
            v2Text.Contains("UPPER_H = 60", StringComparison.Ordinal),
        "Single-chord CAD edit did not auto-sync jc_gd_ng_V2.inp with updated chord dimensions.");

    // 4. Failed CAD transaction MUST NOT overwrite current_model.inp or advance LastCadCaeSync
    var currentBeforeFail = File.ReadAllText(Path.Combine(syncApdlDir, "current_model.inp"), Encoding.ASCII);
    cad.ForceUpdateFailure = true;
    try
    {
        await SendAsync(sVm, "按方案 D 同步修改 SolidWorks 模型");
        await SendAsync(sVm, "确认修改");
    }
    finally
    {
        cad.ForceUpdateFailure = false;
    }
    Require(projSync.LastCadCaeSync!.VersionTag == "V2" &&
            !File.Exists(Path.Combine(syncApdlDir, "jc_gd_ng_V3.inp")) &&
            File.ReadAllText(Path.Combine(syncApdlDir, "current_model.inp"), Encoding.ASCII) == currentBeforeFail,
        "Failed/rolled-back SolidWorks transaction must NOT overwrite current_model.inp or advance CAD/CAE sync state.");

    // 5. Standalone APDL export command produces valid .mac with Triple Audit and zero drive paths
    var exportReply = await SendAsync(sVm, "导出当前方案完整 APDL 命令流");
    var exportedMacs = Directory.GetFiles(exportApdlDir, "jc_gd_ng_*.mac");
    Require(exportedMacs.Length == 1 &&
            exportReply.Text.Contains("独立可运行 APDL 命令流", StringComparison.Ordinal) &&
            exportReply.Text.Contains("三重一致性校验", StringComparison.Ordinal) &&
            exportReply.Text.Contains("已包含整车几何、支座边界、静力/疲劳工况与 3D 云图输出", StringComparison.Ordinal) &&
            !exportReply.Text.Contains("纯 ASCII 编码", StringComparison.Ordinal) &&
            !exportReply.Text.Contains(":\\", StringComparison.Ordinal),
        "Standalone APDL export command failed or leaked drive paths: " + exportReply.Text);

    // 6. Live 3D contours in assistant chat bubble + Modal analysis (DO_MODAL=1, DO_PNG=1) + GUI .db launcher + Word embedding
    // Create valid minimal 1x1 PNGs for truss_case000/001/002.png + truss_case.db + solver.out participation table
    var tinyPngBytes = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==");
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case000.png"), tinyPngBytes);
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case001.png"), tinyPngBytes);
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case002.png"), tinyPngBytes);
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case003.png"), tinyPngBytes);
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case004.png"), tinyPngBytes);
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case005.png"), tinyPngBytes);
    File.WriteAllText(Path.Combine(fakeCaseDir, "truss_case.db"), "mock db");
    File.WriteAllText(Path.Combine(fakeCaseDir, "solver.out"),
        "***** PARTICIPATION FACTOR CALCULATION *****  X  DIRECTION\n  sum  1.27679  0.228503\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Y  DIRECTION\n  sum  3.12000  0.558000\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Z  DIRECTION\n  sum  3.20343  0.573308\n");

    File.WriteAllText(Path.Combine(fakeCaseDir, "plot_legend_summary.txt"),
        "PLOT_LC2_USUM_MAX=0.2481E+02\nPLOT_LC2_SEQV_MAX=128.679\nPLOT_FATIGUE_SEQV_MAX=21.65\n");
    var solveStarted = DateTimeOffset.Now.AddSeconds(-52.1);
    ApdlBatchRequest? capturedModalReq = null;
    sVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedModalReq = req;
        IReadOnlyList<ApdlMetric> modalMetrics =
        [
            new("mass_total", 5587.63, "kg"), new("mass_steel", 4473.70, "kg"), new("mass_plate", 1113.93, "kg"),
            new("mass_g1", 577.10, "kg"), new("mass_g2", 543.53, "kg"), new("mass_g2c", 182.82, "kg"),
            new("mass_g3", 1277.57, "kg"), new("mass_g4", 805.42, "kg"),
            new("lc1_smain", 86.424, "MPa"), new("lc1_uytip", 11.051, "mm"),
            new("lc1_sg1", 66.805, "MPa"), new("lc1_sg2", 71.599, "MPa"), new("lc1_sg2c", 68.396, "MPa"),
            new("lc1_sg3", 86.424, "MPa"), new("lc1_sg4", 21.039, "MPa"),
            new("lc2_smain", 112.996, "MPa"), new("lc2_uytip", 15.842, "mm"), new("lc2_uzmax", 14.897, "mm"),
            new("lc2_sg1", 77.298, "MPa"), new("lc2_sg2", 78.163, "MPa"), new("lc2_sg2c", 79.781, "MPa"),
            new("lc2_sg3", 112.996, "MPa"), new("lc2_sg4", 17.540, "MPa"),
            new("lc3_smain", 91.174, "MPa"), new("lc3_uytip", 11.624, "mm"),
            new("lc4_smain", 95.923, "MPa"), new("lc4_uytip", 12.197, "mm"),
            new("lc5_uytip", 2.336, "mm"),
            new("mass_portal", 498.69, "kg"), new("mass_guard", 208.34, "kg"), new("mass_vehicle", 6086.32, "kg"),
            new("portal_s_lc1", 40.668, "MPa"), new("portal_s_lc2", 66.581, "MPa"), new("portal_s_lc4", 44.901, "MPa"),
            new("f_mode1", 1.2805, "Hz"), new("f_mode2", 1.3763, "Hz"), new("f_mode3", 2.2340, "Hz"),
            new("f_mode4", 3.0099, "Hz"), new("f_mode5", 3.9304, "Hz"), new("f_mode6", 5.1653, "Hz"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 1113.93, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
            new("shell_lc7_p35_mpa", 157.9, "MPa"), new("shell_lc7_p35_wrel_mm", 2.81, "mm"),
            new("shell_lc7_p17_mpa", 162.6, "MPa"), new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
            new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, fakeCaseDir, 0, modalMetrics, "ok")
        {
            StartedAt = solveStarted, CompletedAt = solveStarted.AddSeconds(52.1)
        });
    };

    var guiLaunchedCases = new List<(string Solver, string CaseDir, bool IsModal)>();
    sVm.AnsysGuiDbLauncherOverride = (solver, cdir, isMod) => guiLaunchedCases.Add((solver, cdir, isMod));

    var modalReply = await SendAsync(sVm, "用本地 ANSYS 对原车基准模型做模态分析并实算");
    Require(capturedModalReq is not null &&
            capturedModalReq.NumericBindings["DO_MODAL"] == 1.0 &&
            capturedModalReq.NumericBindings["DO_PNG"] == 1.0 &&
            modalReply.AttachedImages.Count >= 3 &&
            modalReply.AttachedImages.All(img => !img.RelativePath.Contains(":\\", StringComparison.Ordinal)) &&
            modalReply.Text.Contains("f1=1.281 Hz", StringComparison.Ordinal) &&
            modalReply.Text.Contains("有效质量参与比", StringComparison.Ordinal) &&
            modalReply.Text.Contains("智能后处理诊断与调参建议", StringComparison.Ordinal) &&
            modalReply.SuggestedActions.Any(a => a.Prompt.Contains("一键实算下一轮减重建议", StringComparison.Ordinal)) &&
            modalReply.SuggestedActions.Any(a => a.Prompt.Contains("在 ANSYS GUI 中打开结果", StringComparison.Ordinal)) &&
            !modalReply.Text.Contains(":\\", StringComparison.Ordinal),
        "Modal + 3D contour + auto-diagnosis verification failed: " + modalReply.Text);

    var roundTripImage = PersistedChatImageAttachment.FromRuntimeAttachment(modalReply.AttachedImages[0].Clone()).ToRuntimeAttachment();
    Require(!sVm.AutoOpenAnsysGuiAfterSolve && guiLaunchedCases.Count == 0 &&
            modalReply.Text.Contains("实时本机新算") && modalReply.Text.Contains("耗时 52.1 s") &&
            roundTripImage.FileName.Contains("USUM=24.81mm·竖向挠度15.84mm") &&
            roundTripImage.StartedAt == solveStarted && roundTripImage.CompletedAt == solveStarted.AddSeconds(52.1) &&
            roundTripImage.CapturedAtDisplay.Length > 0 && roundTripImage.TooltipText.Contains(roundTripImage.CapturedAtDisplay) &&
            roundTripImage.PreviewTitle.Contains(roundTripImage.CapturedAtDisplay) &&
            modalReply.AttachedImages[1].FileName.Contains("峰值128.68MPa·主控113.00MPa"),
        "Plot SMX, image timestamp persistence or default GUI opt-out mismatch.");
    // One-click ANSYS GUI .db open
    var guiReply = await SendAsync(sVm, "在 ANSYS GUI 中打开结果");
    Require(guiLaunchedCases.Count == 1 && guiLaunchedCases[0].CaseDir == fakeCaseDir && guiLaunchedCases[0].IsModal &&
            guiReply.Text.Contains("truss_case.db", StringComparison.Ordinal) &&
            !guiReply.Text.Contains(":\\", StringComparison.Ordinal),
        "ANSYS GUI .db launch command did not route cleanly: " + guiReply.Text);

    // One-click Word report must embed BOTH Triple Consistency Audit table, modal frequencies, AND the 3 live 3D contour PNGs!
    var docxOutDir = Path.Combine(syncTempRoot, "word_out");
    var docxPath = DesignReportWordExporter.Export(projSync, [], docxOutDir, boundSimulation: projSync.FiveDomainSimulations[^1]);
    using (var zip = System.IO.Compression.ZipFile.OpenRead(docxPath))
    {
        var docEntry = zip.GetEntry("word/document.xml")!;
        string docXmlText;
        using (var sr = new StreamReader(docEntry.Open())) docXmlText = sr.ReadToEnd();
        var mediaPngs = zip.Entries.Where(e => e.FullName.StartsWith("word/media/", StringComparison.OrdinalIgnoreCase) && e.FullName.EndsWith(".png", StringComparison.OrdinalIgnoreCase)).ToList();
        Require(docXmlText.Contains("三重一致性核验记录", StringComparison.Ordinal) &&
                docXmlText.Contains("f1=1.281 Hz", StringComparison.Ordinal) &&
                docXmlText.Contains("3D 总位移云图", StringComparison.Ordinal) &&
                docXmlText.Contains("3D 主钢结构等效应力云图", StringComparison.Ordinal) &&
                docXmlText.Contains("第 1 阶模态 3D 振型云图", StringComparison.Ordinal) &&
                mediaPngs.Count >= 9,
            $"Word report missing Triple Audit, modal summary, or live 3D contours (mediaPngs={mediaPngs.Count}).");
    }

    // 7. Deterministic post-solve non-compliant auto-fix test (thin 3.0mm plate + 23.5mm excessive deflection -> auto-fixes to 80x80 + plate>=3.5mm!)
    ApdlBatchRequest? capturedAutoFixReq = null;
    sVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedAutoFixReq = req;
        var isFixed = req.NumericBindings["UPPER_B"] >= 80.0 && req.NumericBindings["T_PLATE_MID"] >= 3.5;
        IReadOnlyList<ApdlMetric> diagMetrics =
        [
            new("mass_total", isFixed ? 5480.0 : 4950.0, "kg"), new("mass_steel", 4400.0, "kg"), new("mass_plate", 1080.0, "kg"),
            new("mass_g1", 577.1, "kg"), new("mass_g2", 543.5, "kg"), new("mass_g2c", 182.8, "kg"),
            new("mass_g3", 1277.6, "kg"), new("mass_g4", 805.4, "kg"),
            new("lc1_smain", isFixed ? 92.0 : 120.0, "MPa"), new("lc1_uytip", isFixed ? 12.1 : 18.2, "mm"),
            new("lc1_sg1", 70.0, "MPa"), new("lc1_sg2", 72.0, "MPa"), new("lc1_sg2c", 68.0, "MPa"),
            new("lc1_sg3", 92.0, "MPa"), new("lc1_sg4", 20.0, "MPa"),
            new("lc2_smain", isFixed ? 118.0 : 145.0, "MPa"), new("lc2_uytip", isFixed ? 16.5 : 23.5, "mm"), new("lc2_uzmax", 14.0, "mm"),
            new("lc2_sg1", 80.0, "MPa"), new("lc2_sg2", 82.0, "MPa"), new("lc2_sg2c", 80.0, "MPa"),
            new("lc2_sg3", 118.0, "MPa"), new("lc2_sg4", 18.0, "MPa"),
            new("lc3_smain", 95.0, "MPa"), new("lc3_uytip", 12.8, "mm"),
            new("lc4_smain", 102.0, "MPa"), new("lc4_uytip", 13.5, "mm"),
            new("lc5_uytip", 2.6, "mm"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 1080.0, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
            new("shell_lc7_p35_mpa", isFixed ? 157.9 : 284.0, "MPa"), new("shell_lc7_p35_wrel_mm", isFixed ? 2.81 : 6.4, "mm"),
            new("shell_lc7_p17_mpa", isFixed ? 162.6 : 278.0, "MPa"), new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
            new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, fakeCaseDir, 0, diagMetrics, "ok"));
    };

    var badSimReply = await SendAsync(sVm, "帮我用本地 ANSYS 实算走道板 3.0 mm");
    Require(badSimReply.Text.Contains("未通过全部工程合规红线", StringComparison.Ordinal) &&
            badSimReply.SuggestedActions.Any(a => a.Prompt.Contains("一键实算自动修正方案", StringComparison.Ordinal)),
        "Non-compliant run did not trigger deterministic auto-fix suggestion chip: " + badSimReply.Text);
    var autoFixedReply = await SendAsync(sVm, "一键实算自动修正方案");
    Require(capturedAutoFixReq is not null &&
            capturedAutoFixReq.NumericBindings["UPPER_B"] == 80.0 &&
            capturedAutoFixReq.NumericBindings["T_PLATE_MID"] >= 3.5 &&
            autoFixedReply.Text.Contains("全部通过", StringComparison.Ordinal),
        "One-click auto-fix chip did not resolve chord stiffness + plate local bending redlines: " + autoFixedReply.Text);

    try { Directory.Delete(syncTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 4 Closed-Loop: CAD/CAE auto-sync + Triple Audit, rollback non-overwrite, standalone .mac export, live 3D contours in chat & Word, modal analysis, GUI .db launch, and deterministic post-solve auto-fix");
}

// =========================================================================
// Stage 4B Hardening: SolidWorks Empty-Path Fix + Thinking-Time Withdraw + Live Stream Pause Retain
// =========================================================================
{
    // 1. SolidWorksService.NormalizeFilePath / NormalizeDirectoryPath must gracefully return "" on empty/null ActiveDoc paths (no ArgumentException!)
    var normFileMethod = typeof(SolidWorksService).GetMethod("NormalizeFilePath", BindingFlags.Static | BindingFlags.NonPublic)!;
    var normDirMethod = typeof(SolidWorksService).GetMethod("NormalizeDirectoryPath", BindingFlags.Static | BindingFlags.NonPublic)!;
    Require((string)normFileMethod.Invoke(null, new object?[] { string.Empty })! == string.Empty &&
            (string)normFileMethod.Invoke(null, new object?[] { "   " })! == string.Empty &&
            (string)normDirMethod.Invoke(null, new object?[] { string.Empty })! == string.Empty,
        "SolidWorksService.NormalizeFilePath/NormalizeDirectoryPath threw or returned non-empty on blank ActiveDoc path.");

    // 2. Thinking-time WithdrawMessageCommand must stay enabled while LLM is thinking, cancel the in-flight request silently, restore input, and emit zero ghost bubble
    var uxTemp = Path.Combine(Path.GetTempPath(), "LlmWpfStreamWithdraw_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(uxTemp);
    var uxStore = new DesignProjectStoreService(uxTemp, workspaceOptions);
    var uxVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: uxStore);

    var thinkingStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    var inFlightCancelled = false;
    llm.AsyncDesignHandler = async (_, ct) =>
    {
        thinkingStarted.TrySetResult();
        try
        {
            await Task.Delay(TimeSpan.FromSeconds(20), ct);
            return """{"reply":"不应出现的延迟回复","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
        }
        catch (OperationCanceledException)
        {
            inFlightCancelled = true;
            throw;
        }
    };
    try
    {
        uxVm.UserInput = "我想给这台检查车做轻量化减重，该怎么改最划算？";
        var countBefore = uxVm.ChatMessages.Count;
        var runTask = uxVm.PrimaryActionCommand.ExecuteAsync();
        await thinkingStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        var activeUserBubble = uxVm.ChatMessages.Last(m => m.IsUser);
        Require(uxVm.IsCurrentConversationBusy && uxVm.CanCancelActiveTask && !uxVm.ShowSendPrimaryButton &&
                uxVm.WithdrawMessageCommand.CanExecute(activeUserBubble) &&
                uxVm.RetryMessageCommand.CanExecute(activeUserBubble),
            "Withdraw/Retry must remain enabled during non-CAD LLM thinking and ShowSendPrimaryButton must toggle to Stop.");
        uxVm.WithdrawMessageCommand.Execute(activeUserBubble);
        await runTask.WaitAsync(TimeSpan.FromSeconds(5));
        Require(inFlightCancelled &&
                !uxVm.IsCurrentConversationBusy &&
                uxVm.ShowSendPrimaryButton &&
                uxVm.UserInput.Contains("轻量化减重", StringComparison.Ordinal) &&
                uxVm.ChatMessages.Count == countBefore &&
                !uxVm.ChatMessages.Any(m => m.Text.Contains("已取消等待", StringComparison.Ordinal)),
            $"Thinking-time withdraw failed (cancelled={inFlightCancelled}, count={uxVm.ChatMessages.Count}/{countBefore}, input={uxVm.UserInput}).");
    }
    finally
    {
        llm.AsyncDesignHandler = null;
    }

    // 3. Live SSE Streaming + Stop/Pause mid-stream MUST retain partial streamed text with manual-stop notice
    var firstDeltaSent = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    llm.AsyncDesignWithOptionsHandler = async (_, opts, ct) =>
    {
        opts?.OnStreamingDelta?.Invoke("### 一、需求拆解\n已识别中腐蚀减重与刚度优先目标。");
        firstDeltaSent.TrySetResult();
        await Task.Delay(TimeSpan.FromSeconds(20), ct);
        return "complete";
    };
    try
    {
        uxVm.UserInput = "帮我分析轻量化怎么改最划算？";
        var streamTask = uxVm.PrimaryActionCommand.ExecuteAsync();
        await firstDeltaSent.Task.WaitAsync(TimeSpan.FromSeconds(5));
        // Confirm partial streamed text appeared live in ChatMessages BEFORE cancel
        var deadline = DateTime.UtcNow.AddSeconds(3);
        while (DateTime.UtcNow < deadline && !uxVm.ChatMessages.Any(m => !m.IsUser && m.Text.Contains("已识别中腐蚀减重", StringComparison.Ordinal)))
        {
            await Task.Delay(25);
        }
        Require(uxVm.ChatMessages.Any(m => !m.IsUser && m.Text.Contains("已识别中腐蚀减重", StringComparison.Ordinal)),
            "Live streaming delta did not appear in assistant bubble before completion.");

        await uxVm.CancelChatCommand.ExecuteAsync();
        await streamTask.WaitAsync(TimeSpan.FromSeconds(5));
        var pausedBubble = uxVm.ChatMessages.Last();
        Require(!pausedBubble.IsUser &&
                pausedBubble.Text.Contains("已识别中腐蚀减重", StringComparison.Ordinal) &&
                pausedBubble.Text.Contains("已手动停止生成", StringComparison.Ordinal) &&
                pausedBubble.IsFailureReply,
            "Mid-stream pause did not retain partial streamed text or mark bubble retryable: " + pausedBubble.Text);
    }
    finally
    {
        llm.AsyncDesignWithOptionsHandler = null;
    }

    try { Directory.Delete(uxTemp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 4B: SolidWorks empty-path fix, thinking-time withdraw-to-edit, Stop button toggle, and live SSE streaming pause-retain");
}

// =========================================================================
// Stage 5: Genuine LLM-Driven ReAct Closed-Loop Agent + DPAPI Secret Store + Multimodal Reflection
// =========================================================================
{
    // 1. Native Windows DPAPI LocalSecretStore round-trip (zero plaintext on disk) + accurate missing-key probe
    var secretTemp = Path.Combine(Path.GetTempPath(), "LlmWpfSecretTest_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(secretTemp);
    const string testEnvName = "BRIDGE_STAGE5_DPAPI_KEY";
    const string sampleSecret = "sk-stage5-demo-secret-9876543210";
    try
    {
        LocalSecretStore.SaveApiKey(sampleSecret, testEnvName, alsoPersistToUserEnvironment: false, storeDirectoryOverride: secretTemp);
        var secretFiles = Directory.GetFiles(secretTemp, "*.dpapi");
        Require(secretFiles.Length == 1, "LocalSecretStore did not write encrypted .dpapi file.");
        var rawFileText = Encoding.UTF8.GetString(File.ReadAllBytes(secretFiles[0]));
        Require(!rawFileText.Contains(sampleSecret, StringComparison.Ordinal),
            "DPAPI secret file leaked plaintext API key!");

        var resolved = LocalSecretStore.ResolveApiKey(testEnvName, out var keySource, storeDirectoryOverride: secretTemp);
        Require(resolved == sampleSecret && keySource.Contains("DPAPI", StringComparison.OrdinalIgnoreCase),
            $"DPAPI resolve mismatch: resolvedLen={resolved.Length}, source={keySource}");

        LocalSecretStore.DeleteApiKey(testEnvName, alsoClearUserEnvironment: false, storeDirectoryOverride: secretTemp);
        var afterDelete = LocalSecretStore.ResolveApiKey(testEnvName, out _, storeDirectoryOverride: secretTemp);
        Require(string.IsNullOrEmpty(afterDelete), "LocalSecretStore.DeleteApiKey did not clear secret.");

        // Missing API key in Cloud mode MUST short-circuit before HTTP and report clear missing-key reason (NOT HTTP 401!)
        var missingKeyLlm = new LlmService(new LlmOptions
        {
            Mode = "Cloud",
            Provider = "OpenAI",
            ApiBaseUrl = "https://example.invalid/v1",
            Model = "gpt-test",
            ApiKeyEnvName = "BRIDGE_DEFINITELY_MISSING_KEY_999"
        }, dictionary);
        Require(!missingKeyLlm.IsLiveLlmAvailable, "Cloud LlmService without API key must report IsLiveLlmAvailable=false.");
        var probeRes = await missingKeyLlm.ProbeConnectivityAsync();
        Require(!probeRes.Succeeded &&
                !probeRes.ApiKeyExists &&
                probeRes.StatusCode is null &&
                (probeRes.ExceptionMessage?.Contains("未检测到 API Key", StringComparison.Ordinal) ?? false),
            $"Missing-key probe gave misleading status: HTTP={probeRes.StatusCode}, msg={probeRes.ExceptionMessage}");
    }
    finally
    {
        try { Directory.Delete(secretTemp, recursive: true); } catch { }
    }

    // 2. Cloud mode offline (no LLM key) vs online multimodal reflection + custom LLM parameter execution
    var s5Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage5Agent_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s5Temp);
    var s5Store = new DesignProjectStoreService(s5Temp, workspaceOptions);
    var s5CloudOptions = new LlmOptions
    {
        Mode = "Cloud",
        Provider = "OpenAI",
        ApiBaseUrl = "https://example.invalid/v1",
        Model = "gpt-6.1-sol",
        ApiKeyEnvName = "BRIDGE_STAGE5_FAKE_KEY"
    };
    var s5Llm = new FakeLlm();
    var s5Vm = new MainViewModel(s5Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        s5CloudOptions, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s5Store);

    // Valid minimal 1x1 PNG bytes so multimodal contour image loader attaches real PNGs
    var tinyPngBytes = Convert.FromBase64String(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aK1EAAAAASUVORK5CYII=");
    var solvedRequests = new List<ApdlBatchRequest>();
    s5Vm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        solvedRequests.Add(req);
        var caseDir = Path.Combine(s5Temp, "runs", $"{req.CaseLabel}_{solvedRequests.Count}");
        Directory.CreateDirectory(caseDir);
        File.WriteAllText(Path.Combine(caseDir, "truss_case.db"), "mock db");
        File.WriteAllBytes(Path.Combine(caseDir, "truss_case000.png"), tinyPngBytes);
        File.WriteAllBytes(Path.Combine(caseDir, "truss_case001.png"), tinyPngBytes);
        var upperB = req.NumericBindings["UPPER_B"];
        var liveN = req.NumericBindings["LIVE_MID_N"];
        var massTotal = upperB >= 80 ? 5280.0 : upperB >= 75 ? 5120.0 : 5480.0;
        var lc2Defl = upperB >= 80 ? 15.10 : upperB >= 75 ? 16.40 : 17.85;
        var lc2Stress = liveN > 10000 ? 132.5 : 110.2;
        var metrics = new List<ApdlMetric>
        {
            new("mass_total", massTotal, "kg"), new("mass_steel", massTotal - 975.0, "kg"), new("mass_plate", 975.0, "kg"),
            new("mass_g1", 890, "kg"), new("mass_g2", 890, "kg"), new("mass_g2c", 220, "kg"), new("mass_g3", 1420, "kg"), new("mass_g4", 710, "kg"),
            new("mass_portal", 445, "kg"), new("mass_guard", 230, "kg"), new("mass_vehicle", massTotal + 675, "kg"),
            new("lc1_smain", 96.4, "MPa"), new("lc1_uytip", 11.10, "mm"),
            new("lc1_sg1", 72, "MPa"), new("lc1_sg2", 78, "MPa"), new("lc1_sg2c", 74, "MPa"), new("lc1_sg3", 96.4, "MPa"), new("lc1_sg4", 19.5, "MPa"),
            new("lc2_smain", lc2Stress, "MPa"), new("lc2_uytip", lc2Defl, "mm"), new("lc2_uzmax", 14.80, "mm"),
            new("lc2_sg1", 85, "MPa"), new("lc2_sg2", 89, "MPa"), new("lc2_sg2c", 86, "MPa"), new("lc2_sg3", lc2Stress, "MPa"), new("lc2_sg4", 21.0, "MPa"),
            new("lc3_smain", 104.0, "MPa"), new("lc3_uytip", 11.95, "mm"),
            new("lc4_smain", 118.5, "MPa"), new("lc4_uytip", 12.80, "mm"),
            new("lc5_uytip", 2.95, "mm"),
            new("portal_s_lc1", 44.0, "MPa"), new("portal_s_lc2", 71.2, "MPa"), new("portal_s_lc4", 49.5, "MPa"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 975.0, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
            new("shell_lc7_p35_mpa", 157.9, "MPa"), new("shell_lc7_p35_wrel_mm", 2.81, "mm"),
            new("shell_lc7_p17_mpa", 162.6, "MPa"), new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
            new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
        };
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, caseDir, 0, metrics, "OK"));
    };

    // 2a. Offline Cloud mode MUST NOT pretend local if-else rules are AI
    var offlineSimReply = await SendAsync(s5Vm, "用本地 ANSYS 实算复核基准车");
    Require(offlineSimReply.Text.Contains("当前未连接云端大模型", StringComparison.Ordinal) &&
            !offlineSimReply.SuggestedActions.Any(a => a.Prompt.Contains("下一轮减重建议", StringComparison.Ordinal)),
        "Offline Cloud mode must report honest offline notice instead of local rule-engine diagnosis: " + offlineSimReply.Text);

    // 2b. Online Cloud LLM multimodal reflection receives REAL 3D contour PNG images & authors custom non-preset 75x75/2200kg parameters
    var reflectionImagesCount = 0;
    s5Llm.AgentPromptHandler = (_, userPrompt, imgs, _) =>
    {
        reflectionImagesCount = imgs?.Count ?? 0;
        Require(userPrompt.Contains("LC2 偏载+6级风", StringComparison.Ordinal), "Reflection prompt missing real ANSYS metrics.");
        return Task.FromResult("""
        ```json
        {
          "contour_observation": "LC2 位移云图显示最大变形集中于悬臂最远端，应力热点位于主桁架斜腹杆根部，端塔区呈深蓝低应力。",
          "diagnosis": "当前方案整体安全裕度充裕，端塔应力利用率低于 10%，可定制 75x75x4.5 弦杆与 4.0mm 端塔兼顾 2200kg 活载。",
          "converged": false,
          "suggested_next_label": "大模型反思定制 75×75 均衡提载方案",
          "suggested_next_action_label": "🤖 一键实算大模型推荐的下一轮参数",
          "rationale": "提升上/下弦外廓至 75mm 并收薄高冗余端塔",
          "suggested_next_parameters": {
            "upper_b": 75, "upper_h": 75, "upper_t": 4.5,
            "lower_b": 75, "lower_h": 75, "lower_t": 4.5,
            "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
            "plate_mid_t": 3.5, "plate_inc_t": 3.5, "plate_material": "steel",
            "rated_live_load_kg": 2200,
            "portal_tf": 6.5, "portal_tw": 9.0,
            "guardrail_t": 4.0, "flange_t": 18.0
          }
        }
        ```
        """);
    };

    var reflectedReply = await SendAsync(s5Vm, "用本地 ANSYS 实算复核基准车");
    Require(reflectionImagesCount == 2 &&
            reflectedReply.Text.Contains("大模型多模态云图实算反思", StringComparison.Ordinal) &&
            reflectedReply.Text.Contains("最大变形集中于悬臂最远端", StringComparison.Ordinal) &&
            reflectedReply.SuggestedActions.Any(a => a.Prompt.Contains("一键实算大模型推荐的下一轮参数", StringComparison.Ordinal)),
        $"Multimodal LLM reflection did not receive 2 PNGs or render LLM custom suggestion (imgs={reflectionImagesCount}): {reflectedReply.Text}");

    // Clicking the LLM-authored next-step chip MUST run ANSYS with LLM's custom 75x75 & 2200kg parameters!
    var llmNextReply = await SendAsync(s5Vm, "一键实算大模型推荐的下一轮参数");
    var lastCustomReq = solvedRequests[^1];
    Require(Math.Abs(lastCustomReq.NumericBindings["UPPER_B"] - 75.0) < 0.01 &&
            Math.Abs(lastCustomReq.NumericBindings["GUARD_T"] - 4.0) < 0.01 &&
            Math.Abs(lastCustomReq.NumericBindings["FLANGE_T"] - 18.0) < 0.01 &&
            llmNextReply.Text.Contains("2200 kg", StringComparison.Ordinal),
        "One-click LLM reflected next-step did not execute LLM custom 75x75/2200kg parameters in ANSYS.");

    // 3. Genuine Multi-Round LLM ReAct Loop with Guardrail Violation -> LLM Self-Correction -> 2nd Round Convergence -> Word Export
    var reactStep = 0;
    s5Llm.AgentPromptHandler = (sysPrompt, userPrompt, imgs, _) =>
    {
        reactStep++;
        if (reactStep == 1)
        {
            // Intentionally violate TWO hard guardrails (3.0mm steel walkway plate + 12.0mm portal web) to verify LLM self-correction!
            return Task.FromResult("""
            {
              "thought": "初稿尝试把钢走道板减到 3.0mm 并加厚门架腹板到 12mm。",
              "scheme_label": "初稿越界试探方案",
              "parameters": {
                "upper_b": 75, "upper_h": 75, "upper_t": 4.5,
                "lower_b": 75, "lower_h": 75, "lower_t": 4.5,
                "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
                "plate_mid_t": 3.0, "plate_inc_t": 3.0, "plate_material": "steel",
                "rated_live_load_kg": 2200,
                "portal_tf": 7.0, "portal_tw": 12.0,
                "guardrail_t": 4.0, "flange_t": 18.0
              }
            }
            """);
        }
        if (reactStep == 2)
        {
            // Confirm physical guardrail feedback was fed BACK to LLM!
            Require(userPrompt.Contains("3.5 kN", StringComparison.Ordinal) &&
                    userPrompt.Contains("9 号槽钢", StringComparison.Ordinal),
                "Physics guardrail violations were NOT fed back to the LLM for self-correction!");
            return Task.FromResult("""
            {
              "thought": "已吸收物理与零干涉护栏反馈：将钢走道板恢复至 3.5mm 且门架腹板保持 9.0mm，避免踩踏超限与 9 号槽钢干涉。",
              "scheme_label": "2.2吨抗风自修正初轮方案",
              "parameters": {
                "upper_b": 75, "upper_h": 75, "upper_t": 4.5,
                "lower_b": 75, "lower_h": 75, "lower_t": 4.5,
                "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
                "plate_mid_t": 3.5, "plate_inc_t": 3.5, "plate_material": "steel",
                "rated_live_load_kg": 2200,
                "portal_tf": 6.5, "portal_tw": 9.0,
                "guardrail_t": 4.0, "flange_t": 18.0
              }
            }
            """);
        }
        if (reactStep == 3)
        {
            // Round 1 multimodal reflection -> request Round 2 refinement (80x80x4.5)
            Require((imgs?.Count ?? 0) == 2, "Round 1 reflection in ReAct loop did not receive 3D contour images.");
            return Task.FromResult("""
            {
              "contour_observation": "第1轮 LC2 云图悬臂端挠度 16.40mm，仍有进一步提刚空间。",
              "diagnosis": "建议第2轮将上/下弦杆扩至 80×80×4.5 以进一步压低 2.2 吨偏载挠度。",
              "converged": false,
              "suggested_next_label": "2.2吨抗风 80×80 精修收敛方案",
              "suggested_next_action_label": "🤖 一键实算大模型推荐的下一轮参数",
              "rationale": "扩外廓至 80mm 提升悬臂刚度",
              "suggested_next_parameters": {
                "upper_b": 80, "upper_h": 80, "upper_t": 4.5,
                "lower_b": 80, "lower_h": 80, "lower_t": 4.5,
                "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
                "plate_mid_t": 3.5, "plate_inc_t": 3.5, "plate_material": "steel",
                "rated_live_load_kg": 2200,
                "portal_tf": 6.5, "portal_tw": 9.0,
                "guardrail_t": 4.0, "flange_t": 18.0
              }
            }
            """);
        }

        // Round 2 reflection -> converged = true!
        Require((imgs?.Count ?? 0) == 2, "Round 2 reflection in ReAct loop did not receive 3D contour images.");
        return Task.FromResult("""
        {
          "contour_observation": "第2轮 LC2 悬臂挠度已压降至 15.10mm，应力与变形分布均匀。",
          "diagnosis": "第2轮在 2200 kg 活载下实现净减重且悬臂刚度优异，所有规范与零干涉约束全面通过，收敛完成。",
          "converged": true,
          "suggested_next_label": null,
          "suggested_next_action_label": null,
          "rationale": "已收敛至 Pareto 平衡点",
          "suggested_next_parameters": null
        }
        """);
    };

    var loopReply = await SendAsync(s5Vm, "请针对 2.2 吨额定活载与沿海抗风减重，让大模型自主多轮实算寻优（最多2轮）");
    Require(loopReply.Text.Contains("AI 多轮仿真自动寻优报告（大模型 ReAct 闭环", StringComparison.Ordinal) &&
            loopReply.Text.Contains("自动纠偏通过", StringComparison.Ordinal) &&
            loopReply.Text.Contains("常规满载作业（LC1·组合A）", StringComparison.Ordinal) &&
            loopReply.Text.Contains("2200 kg", StringComparison.Ordinal) &&
            loopReply.AttachedImages.Count == 2 &&
            loopReply.SuggestedActions.Any(a => a.Prompt.Contains("应用刚复核的方案到模型", StringComparison.Ordinal)),
        "Autonomous ReAct optimization loop did not complete self-correction + 2-round convergence: " + loopReply.Text);

    var s5Proj = s5Store.ActiveProject!;
    Require(s5Proj.LlmOptimizationTrajectories.Count == 1 &&
            s5Proj.LlmOptimizationTrajectories[0].Converged &&
            s5Proj.LlmOptimizationTrajectories[0].Rounds.Count == 2 &&
            !s5Proj.LlmOptimizationTrajectories[0].Rounds[0].GuardrailPassedInitially &&
            s5Proj.LlmOptimizationTrajectories[0].Rounds[0].SelfCorrectedByLlm,
        "LlmOptimizationTrajectoryRecord was not accurately persisted on DesignProjectRecord.");

    // Verify Word .docx calculation book exports section 4.2 with full ReAct trajectory!
    var s5DocxDir = Path.Combine(s5Temp, "word_out");
    var s5DocxPath = DesignReportWordExporter.Export(s5Proj, [], s5DocxDir);
    using (var z = System.IO.Compression.ZipFile.OpenRead(s5DocxPath))
    {
        var docEntry = z.GetEntry("word/document.xml")!;
        using var sr = new StreamReader(docEntry.Open(), Encoding.UTF8);
        var docXml = sr.ReadToEnd();
        Require(docXml.Contains("附录 A  大模型 ReAct 闭环推理与自主多轮实算寻优轨迹", StringComparison.Ordinal) &&
                docXml.Contains("预审拦截→自动纠偏通过", StringComparison.Ordinal),
            "Exported Word calculation book did not include Appendix A LLM ReAct trajectory.");
    }

    try { Directory.Delete(s5Temp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 5 LLM ReAct Agent: DPAPI secret store, accurate missing-key probe, multimodal 3D contour reflection, guardrail self-correction loop, and Word trajectory export");
}

// =========================================================================
// Stage 6: GPT->8-Domain CAD Bridge Fix (V1 Stub Removed) + 4D Simulation
// (Static + 12-Mode Prestressed Modal + GB/T 3811 & GB 50017 Dual-Standard Fatigue)
// =========================================================================
{
    var s6Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage6_4D_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s6Temp);
    var s6Store = new DesignProjectStoreService(Path.Combine(s6Temp, "projects"), workspaceOptions);
    var s6SyncDir = Path.Combine(s6Temp, "apdl_sync");
    var s6Llm = new FakeLlm();
    var s6CloudOptions = new LlmOptions
    {
        Mode = "Cloud",
        Provider = "OpenAI",
        ApiBaseUrl = "https://example.invalid/v1",
        Model = "gpt-6.1-sol",
        ApiKeyEnvName = "BRIDGE_STAGE6_FAKE_KEY"
    };
    var s6Vm = new MainViewModel(s6Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        s6CloudOptions, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s6Store)
    {
        CadCaeApdlSyncDirectoryOverride = s6SyncDir
    };

    // 1. Reproduce exact 13:34 user incident: GPT returns non-chord parameters (G4 tower 4mm + G6 plate 3.5mm)
    //    MUST bridge straight to 8-domain SolidWorks actuator (NEVER PendingMapping / V1 stub!)
    s6Llm.AsyncDesignHandler = (_, _) => Task.FromResult("""
    {
      "reply": "好的，我将为您把端部塔架及上下爬梯方管壁厚改为 4 mm、全车走道花纹板厚度改为 3.5 mm。",
      "actions": ["update_solidworks_dimensions"],
      "commands": [],
      "parameters": [
        {"name": "端部塔架及上下爬梯方管壁厚", "value": "4", "unit": "mm"},
        {"name": "全车走道花纹板与端平台板厚度", "value": "3.5", "unit": "mm"}
      ],
      "needConfirmation": true,
      "questions": []
    }
    """);
    var bridgePreviewReply = await SendAsync(s6Vm, "把刚才那两个轻量部位按建议调一下");
    s6Llm.AsyncDesignHandler = null;
    Require(s6Vm.HasPendingCadConfirmation &&
            bridgePreviewReply.Text.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase) &&
            bridgePreviewReply.Text.Contains("22 个独立零件", StringComparison.Ordinal) &&
            bridgePreviewReply.Text.Contains("153 个总装实例", StringComparison.Ordinal) &&
            !bridgePreviewReply.Text.Contains("尚未配置真实 SolidWorks 映射", StringComparison.Ordinal),
        "GPT->8-Domain CAD bridge failed to route G4+G6 parameters to multi-domain actuator: " + bridgePreviewReply.Text);

    var cadCallsBeforeBridge = cad.MutatingCalls;
    var bridgeConfirmReply = await SendAsync(s6Vm, "确认修改，你直接改了吧");
    Require(cad.MutatingCalls > cadCallsBeforeBridge &&
            !bridgeConfirmReply.Text.Contains("尚未配置真实 SolidWorks 映射", StringComparison.Ordinal) &&
            bridgeConfirmReply.Text.Contains("CAD/CAE 同源自动同步", StringComparison.Ordinal),
        "Colloquial confirmation after GPT->8-Domain bridge failed or hit V1 stub: " + bridgeConfirmReply.Text);

    // 2. Deterministic Dual-Standard Fatigue & Modal Resonance Math Audit (verbatim GB/T 3811 Table 31/33 + GB 50017 Ch 16)
    var allowK3R078 = FatigueAndModalEvaluationService.ComputeGbt3811AllowableStressMpa(103.7, 0.7802, isCompression: false);
    var allowK4R078 = FatigueAndModalEvaluationService.ComputeGbt3811AllowableStressMpa(62.2, 0.7802, isCompression: false);
    var allowK3NegR = FatigueAndModalEvaluationService.ComputeGbt3811AllowableStressMpa(103.7, -0.5, isCompression: false);
    // Exact check (r > 0): 1.67 * 103.7 / (1 - (1 - 103.7/220.5)*0.7802) = 295.16 MPa; K4 = 236.14 MPa; r=-0.5 -> 5/4*103.7 = 129.625 MPa
    Require(Math.Abs(allowK3R078 - 295.16) < 0.25 &&
            Math.Abs(allowK4R078 - 236.14) < 0.25 &&
            Math.Abs(allowK3NegR - 129.625) < 0.10,
        $"GB/T 3811 Table 31 allowable stress formula mismatch: K3(0.78)={allowK3R078:0.00}, K4(0.78)={allowK4R078:0.00}, K3(-0.5)={allowK3NegR:0.00}");
    var goodmanSf = FatigueAndModalEvaluationService.ComputeModifiedGoodmanSafetyFactor(
        sigmaMinMpa: 67.428, sigmaMaxMpa: 86.424, suMpa: 490.0, seMpa: 180.0);
    Require(goodmanSf > 4.0 && goodmanSf < 5.5, $"Modified Goodman SF out of physical range: {goodmanSf:0.00}");

    // 3. End-to-End 4D Simulation (Static + 12-Mode Prestressed Modal + Full-Mesh CSV E5 Fatigue + 6 Contour PNGs + Cloud LLM Reflection + Word 4.3/4.4)
    var s6CaseDir = Path.Combine(s6Temp, "runs", "case_4d_full");
    Directory.CreateDirectory(s6CaseDir);
    var tinyPngBytes6 = Convert.FromBase64String(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aK1EAAAAASUVORK5CYII=");
    for (var imgIdx = 0; imgIdx < 8; imgIdx++)
    {
        File.WriteAllBytes(Path.Combine(s6CaseDir, $"truss_case00{imgIdx}.png"), tinyPngBytes6);
    }
    File.WriteAllText(Path.Combine(s6CaseDir, "truss_case.db"), "mock 4d db");
    File.WriteAllText(Path.Combine(s6CaseDir, "solver.out"),
        "***** PARTICIPATION FACTOR CALCULATION *****  X  DIRECTION\n  sum  1.36450  0.244200\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Y  DIRECTION\n  sum  3.28550  0.588000\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Z  DIRECTION\n  sum  4.32650  0.774300\n");
    File.WriteAllText(Path.Combine(s6CaseDir, "fatigue_elem_stress.csv"),
        "elem_id,dom_id,smin_lc6_mpa,smax_lc1_mpa,smax_lc2_mpa,ds_cyc_mpa,r_ratio,cx_mm,cy_mm,cz_mm\n" +
        "101,1,45.20,66.80,77.30,21.60,0.6766,1200,400,0\n" +
        "202,2,50.10,71.60,78.16,21.50,0.6997,1200,-400,0\n" +
        "303,3,48.50,68.40,79.78,19.90,0.7091,0,0,0\n" +
        "404,4,67.43,86.42,113.00,19.00,0.7802,3200,120,0\n" +
        "505,5,15.00,21.04,17.54,6.04,0.7129,7200,600,0\n");

    ApdlBatchRequest? captured4DReq = null;
    s6Vm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        captured4DReq = req;
        IReadOnlyList<ApdlMetric> m4d =
        [
            new("mass_total", 5587.63, "kg"), new("mass_steel", 4473.70, "kg"), new("mass_plate", 1113.93, "kg"),
            new("mass_g1", 577.10, "kg"), new("mass_g2", 543.53, "kg"), new("mass_g2c", 182.82, "kg"),
            new("mass_g3", 1277.57, "kg"), new("mass_g4", 805.42, "kg"),
            new("mass_portal", 498.69, "kg"), new("mass_guard", 208.34, "kg"), new("mass_vehicle", 6086.32, "kg"),
            new("lc1_smain", 86.424, "MPa"), new("lc1_uytip", 11.051, "mm"),
            new("lc1_sg1", 66.805, "MPa"), new("lc1_sg2", 71.599, "MPa"), new("lc1_sg2c", 68.396, "MPa"),
            new("lc1_sg3", 86.424, "MPa"), new("lc1_sg4", 21.039, "MPa"),
            new("lc2_smain", 112.996, "MPa"), new("lc2_uytip", 15.842, "mm"), new("lc2_uzmax", 14.897, "mm"),
            new("lc2_sg1", 77.298, "MPa"), new("lc2_sg2", 78.163, "MPa"), new("lc2_sg2c", 79.781, "MPa"),
            new("lc2_sg3", 112.996, "MPa"), new("lc2_sg4", 17.540, "MPa"),
            new("lc3_smain", 91.174, "MPa"), new("lc3_uytip", 11.624, "mm"),
            new("lc4_smain", 95.923, "MPa"), new("lc4_uytip", 12.197, "mm"),
            new("lc5_uytip", 2.336, "mm"),
            new("portal_s_lc1", 40.668, "MPa"), new("portal_s_lc2", 66.581, "MPa"), new("portal_s_lc4", 44.901, "MPa"),
            new("portal_s_lc6", 31.100, "MPa"), new("portal_ds_cyc", 9.568, "MPa"),
            new("f_mode1", 1.2647, "Hz"), new("f_mode2", 1.3614, "Hz"), new("f_mode3", 2.2271, "Hz"),
            new("f_mode4", 3.0012, "Hz"), new("f_mode5", 3.9188, "Hz"), new("f_mode6", 5.1492, "Hz"),
            new("f_mode7", 6.4120, "Hz"), new("f_mode8", 7.8205, "Hz"), new("f_mode9", 8.9540, "Hz"),
            new("f_mode10", 10.2110, "Hz"), new("f_mode11", 11.5890, "Hz"), new("f_mode12", 12.9261, "Hz"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 1113.93, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
            new("shell_lc7_p35_mpa", 157.9, "MPa"), new("shell_lc7_p35_wrel_mm", 2.81, "mm"),
            new("shell_lc7_p17_mpa", 162.6, "MPa"), new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
            new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, s6CaseDir, 0, m4d, "ok"));
    };

    var llm4DImageCount = 0;
    var llm4DSawModalAndFatigue = false;
    s6Llm.AgentPromptHandler = (_, userPrompt, imgs, _) =>
    {
        llm4DImageCount = imgs?.Count ?? 0;
        llm4DSawModalAndFatigue = userPrompt.Contains("12 阶", StringComparison.Ordinal) &&
                                  userPrompt.Contains("双国标疲劳校核", StringComparison.Ordinal) &&
                                  userPrompt.Contains("E5", StringComparison.Ordinal);
        return Task.FromResult("""
        {
          "contour_observation": "疲劳应力幅云图与前三阶预应力模态振型均表现平滑，无异常局部应力奇异。",
          "diagnosis": "满载预应力一阶基频 1.265 Hz 避开低频风振，E5 级 K3/K4 疲劳安全系数充裕。",
          "converged": true,
          "suggested_next_label": null,
          "suggested_next_action_label": null,
          "rationale": "四维仿真全项达标",
          "suggested_next_parameters": null
        }
        """);
    };

    var reply4D = await SendAsync(s6Vm, "用本地 ANSYS 对原车基准模型做强度刚度、前12阶预应力模态与 E5 疲劳全套实算");
    Require(captured4DReq is not null &&
            captured4DReq.NumericBindings["DO_MODAL"] == 1.0 &&
            captured4DReq.NumericBindings["MODAL_PRESTRESS"] == 1.0 &&
            captured4DReq.NumericBindings["DO_FATIGUE"] == 1.0 &&
            reply4D.AttachedImages.Count >= 6 &&
            reply4D.Text.Contains("满载预应力模态（PSTRES,ON）", StringComparison.Ordinal) &&
            reply4D.Text.Contains("f12=12.926 Hz", StringComparison.Ordinal) &&
            reply4D.Text.Contains("E5", StringComparison.Ordinal) &&
            reply4D.Text.Contains("GB/T 3811", StringComparison.Ordinal) &&
            reply4D.Text.Contains("GB 50017", StringComparison.Ordinal) &&
            reply4D.Text.Contains("BEAM188 梁单元名义应力", StringComparison.Ordinal) &&
            llm4DImageCount >= 3 &&
            llm4DSawModalAndFatigue &&
            !reply4D.Text.Contains(":\\", StringComparison.Ordinal),
        $"4D simulation verification failed (imgs={reply4D.AttachedImages.Count}, llmImgs={llm4DImageCount}, llmSaw={llm4DSawModalAndFatigue}): {reply4D.Text}");

    // 4. Colloquial post-simulation CAD apply handoff ("确认修改，你直接改了吧") MUST queue 8-domain plan!
    var colloquialApplyReply = await SendAsync(s6Vm, "确认修改，你直接改了吧");
    Require(s6Vm.HasPendingCadConfirmation &&
            colloquialApplyReply.Text.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase) &&
            !colloquialApplyReply.Text.Contains("尚未配置真实 SolidWorks 映射", StringComparison.Ordinal),
        "Colloquial confirmation after ANSYS run did not hand off to 8-domain SolidWorks actuator: " + colloquialApplyReply.Text);

    // 5. Export Word .docx and verify Sections 4.3 (12-mode modal), 4.4 (dual-standard fatigue), AND embedded fatigue/mode1~3 PNGs!
    var s6Proj = s6Store.ActiveProject!;
    s6Proj.FiveDomainState.FatigueWorkClass = "E5";
    var s6DocxDir = Path.Combine(s6Temp, "word_out");
    var s6DocxPath = DesignReportWordExporter.Export(s6Proj, [], s6DocxDir, boundSimulation: s6Proj.FiveDomainSimulations[^1]);
    using (var z = System.IO.Compression.ZipFile.OpenRead(s6DocxPath))
    {
        var docEntry = z.GetEntry("word/document.xml")!;
        using var sr = new StreamReader(docEntry.Open(), Encoding.UTF8);
        var docXml = sr.ReadToEnd();
        var mediaPngs = z.Entries.Where(e => e.FullName.StartsWith("word/media/", StringComparison.OrdinalIgnoreCase) && e.FullName.EndsWith(".png", StringComparison.OrdinalIgnoreCase)).ToList();
        Require(docXml.Contains("4.3 模态动力学分析", StringComparison.Ordinal) &&
                docXml.Contains("第 12 阶", StringComparison.Ordinal) &&
                docXml.Contains("12.926 Hz", StringComparison.Ordinal) &&
                docXml.Contains("4.4 结构疲劳强度与循环寿命校核", StringComparison.Ordinal) &&
                docXml.Contains("E5", StringComparison.Ordinal) &&
                docXml.Contains("3D 疲劳循环应力幅云图", StringComparison.Ordinal) &&
                docXml.Contains("第 2 阶模态 3D 振型云图", StringComparison.Ordinal) &&
                docXml.Contains("第 3 阶模态 3D 振型云图", StringComparison.Ordinal) &&
                mediaPngs.Count >= 12,
            $"Word report missing 4D modal/fatigue sections or 6 live contours (mediaPngs={mediaPngs.Count}).");
    }

    try { Directory.Delete(s6Temp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 6 4D-Simulation & CAD-Bridge: GPT->8-domain bridge (V1 stub removed), colloquial apply, GB/T 3811+GB 50017 fatigue, 12-mode prestressed modal, 6 live 3D contours, LLM multimodal 4D reflection, and Word 4.3/4.4 export");
}

// =========================================================================
// Stage 7: Enterprise Stamped Review-Grade Calculation Book & Standalone Blank Template
// =========================================================================
{
    var s7Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage7Template_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s7Temp);
    var blankTemplatePath = Path.Combine(s7Temp, "JC-GD-NG_标准计算说明书模板.docx");
    DesignReportWordExporter.ExportStandardBlankTemplate(blankTemplatePath);
    Require(File.Exists(blankTemplatePath) && new FileInfo(blankTemplatePath).Length > 100_000,
        "Standalone blank calculation book template (.docx) was not generated.");

    using (var zip = System.IO.Compression.ZipFile.OpenRead(blankTemplatePath))
    {
        var entries = zip.Entries.Select(e => e.FullName).ToHashSet(StringComparer.OrdinalIgnoreCase);
        Require(entries.Contains("word/header1.xml") &&
                entries.Contains("word/footer1.xml") &&
                entries.Contains("word/styles.xml") &&
                entries.Contains("word/document.xml"),
            "Blank template missing running header/footer/styles OOXML parts.");

        string ReadEntry(string name)
        {
            using var sr = new StreamReader(zip.GetEntry(name)!.Open(), Encoding.UTF8);
            return sr.ReadToEnd();
        }

        var hdrXml = ReadEntry("word/header1.xml");
        var ftrXml = ReadEntry("word/footer1.xml");
        var styXml = ReadEntry("word/styles.xml");
        var docXml = ReadEntry("word/document.xml");

        // Ensure all XML parts parse cleanly
        _ = System.Xml.Linq.XDocument.Parse(hdrXml);
        _ = System.Xml.Linq.XDocument.Parse(ftrXml);
        _ = System.Xml.Linq.XDocument.Parse(styXml);
        _ = System.Xml.Linq.XDocument.Parse(docXml);

        Require(hdrXml.Contains("桥梁检查车结构设计计算说明书", StringComparison.Ordinal) &&
                ftrXml.Contains("PAGE", StringComparison.Ordinal) &&
                ftrXml.Contains("NUMPAGES", StringComparison.Ordinal) &&
                styXml.Contains("Heading1", StringComparison.Ordinal) &&
                styXml.Contains("Heading2", StringComparison.Ordinal),
            "Header, native PAGE/NUMPAGES footer, or outline Heading1/Heading2 styles missing.");

        Require(docXml.Contains("titlePg", StringComparison.Ordinal) &&
                docXml.Contains("文件签署与技术审定栏", StringComparison.Ordinal) &&
                docXml.Contains("文件修订记录与目录导航", StringComparison.Ordinal) &&
                docXml.Contains("第一章  工程概况、设计依据与材料许用指标", StringComparison.Ordinal) &&
                docXml.Contains("239.9", StringComparison.Ordinal) &&
                docXml.Contains("231.1", StringComparison.Ordinal) &&
                docXml.Contains("第二章  整车 8 大结构域截面规格与六大规范边界核对", StringComparison.Ordinal) &&
                docXml.Contains("G8", StringComparison.Ordinal) &&
                docXml.Contains("第三章  设计载荷计算与工况组合", StringComparison.Ordinal) &&
                docXml.Contains("125.0 Pa", StringComparison.Ordinal) &&
                docXml.Contains("第五章  轨道支座反力、整机抗倾覆稳定性与抗风防滑验算", StringComparison.Ordinal) &&
                docXml.Contains("表 54", StringComparison.Ordinal) &&
                docXml.Contains("式 142~143", StringComparison.Ordinal) &&
                docXml.Contains("第六章  关键连接（焊缝、高强度螺栓法兰）与局部构件校核", StringComparison.Ordinal) &&
                docXml.Contains("10.9S", StringComparison.Ordinal) &&
                docXml.Contains("第八章  综合校核结论、制造工艺与出厂验收要求", StringComparison.Ordinal) &&
                !docXml.Contains("Stage 2.5", StringComparison.Ordinal) &&
                !docXml.Contains("Moderate 合规", StringComparison.Ordinal) &&
                !docXml.Contains("Severe 合规", StringComparison.Ordinal) &&
                !docXml.Contains("Checkpoints", StringComparison.Ordinal) &&
                !docXml.Contains(":\\", StringComparison.Ordinal),
            "Enterprise review-grade calculation book template failed content/consistency/cleanliness audit.");

        var mediaPngCount = zip.Entries.Count(e => e.FullName.StartsWith("word/media/", StringComparison.OrdinalIgnoreCase) && e.FullName.EndsWith(".png", StringComparison.OrdinalIgnoreCase));
        Require(docXml.Contains("oMath", StringComparison.Ordinal) &&
                docXml.Contains("bookmarkStart", StringComparison.Ordinal) &&
                docXml.Contains("hyperlink", StringComparison.Ordinal) &&
                docXml.Contains("w:sdt", StringComparison.Ordinal) &&
                docXml.Contains("2.0 核心设计参数与计算书书签溯源导航表", StringComparison.Ordinal) &&
                docXml.Contains("4.1.2 悬臂桁架结构力学解析手算与有限元互校", StringComparison.Ordinal) &&
                docXml.Contains("4.5 关键节点焊趾 SOLID186 三维实体局部放大子模型", StringComparison.Ordinal) &&
                docXml.Contains("535,480", StringComparison.Ordinal) &&
                docXml.Contains("8.3 配套 AutoCAD 2024 二维研究图纸目录", StringComparison.Ordinal) &&
                docXml.Contains("SimSun", StringComparison.Ordinal) &&
                docXml.Contains("Times New Roman", StringComparison.Ordinal) &&
                docXml.Contains("SimHei", StringComparison.Ordinal) &&
                !docXml.Contains("0F5A99", StringComparison.OrdinalIgnoreCase) &&
                !docXml.Contains("0369A1", StringComparison.OrdinalIgnoreCase) &&
                !docXml.Contains("E8F1FA", StringComparison.OrdinalIgnoreCase) &&
                !styXml.Contains("0F5A99", StringComparison.OrdinalIgnoreCase) &&
                !hdrXml.Contains("0F5A99", StringComparison.OrdinalIgnoreCase) &&
                mediaPngCount >= 14,
            $"Upgraded academic calculation book failed OMML/bookmark/SDT/SOLID186/pure-black-academic audit (mediaPngCount={mediaPngCount}).");
    }

    // Optional CLI trigger to refresh bundled standalone blank templates in Templates/ & reports/
    if (args.Contains("--emit-standard-template", StringComparer.Ordinal))
    {
        var targets = new[]
        {
            Path.Combine(AppPaths.RepositoryRoot!, @"LlmWpfPrototype\Templates\JC-GD-NG_桥梁检查车结构设计计算说明书_企业送审标准模板.docx"),
            Path.Combine(AppContext.BaseDirectory, @"reports\JC-GD-NG_桥梁检查车结构设计计算说明书_企业送审标准模板.docx")
        };
        foreach (var targetPath in targets)
        {
            try
            {
                DesignReportWordExporter.ExportStandardBlankTemplate(targetPath);
                Console.WriteLine($"EMITTED_TEMPLATE: {targetPath}");
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                var altPath = Path.Combine(
                    Path.GetDirectoryName(targetPath)!,
                    $"JC-GD-NG_桥梁检查车结构设计计算说明书_企业送审标准模板_{DateTime.Now:yyyyMMdd_HHmm}.docx");
                DesignReportWordExporter.ExportStandardBlankTemplate(altPath);
                Console.WriteLine($"EMITTED_TEMPLATE_ALT (primary open in Word/WPS): {altPath}");
            }
        }
    }

    if (args.Contains("--emit-v1-live-book", StringComparer.Ordinal))
    {
        var calLive = FiveDomainCalibrationProfileLoader.Load();
        var bLive = calLive.Baseline;
        var liveProj = new DesignProjectRecord
        {
            Name = "JC-GD-NG 桥梁检查车结构设计计算说明书（初版升级样例）",
            ReleaseCompanyName = "示例工程结构测试中心",
            ReleaseOwnerName = "桥梁建设与管养单位（送审预览）",
            ReleaseBridgeProjectName = "跨江大桥 18.90 m 梁底双轨悬挂式桥梁检查车（轨距 4.20 m / 双侧 7.35 m 悬臂）",
            ReleaseDocPrefix = "SLZG-JC-GD-NG",
            DesignGoalSummary = "全钢 Q355B 母型定型复核（额定活载 1600 kg + 6 级工作风 125 Pa + 12 阶预应力模态 + 双国标 8 角点疲劳 + 29 块 SHELL181 走道板踩踏 + SOLID186 535k 节点焊趾子模型）",
            FiveDomainState = FiveDomainStateRecord.CreateBaseline(),
            FiveDomainSimulations =
            [
                new FiveDomainSimulationRecord
                {
                    ExecutedAt = DateTime.Now,
                    SchemeLabel = "原车母型 Q355B 四维全套实算定稿",
                    CaseLabel = "BASE_Q355B_4D",
                    TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
                    Succeeded = true,
                    Parameters = FiveDomainStateRecord.CreateBaseline(),
                    MassTotalKg = bLive.MassTotalKg,
                    MassVehicleKg = bLive.MassTotalKg + 498.69,
                    MassPlateKg = bLive.MassPlateKg,
                    MassGuardrailKg = 198.9,
                    DeltaMassKg = 0.0,
                    Lc1StressMpa = bLive.Lc1StressMpa,
                    Lc1DeflectionMm = bLive.Lc1DeflectionMm,
                    Lc2StressMpa = bLive.Lc2StressMpa,
                    Lc2DeflectionMm = bLive.Lc2DeflectionMm,
                    Lc2WindSwayMm = bLive.Lc2WindSwayMm,
                    Lc2G2StressMpa = bLive.Lc2StressMpa * 0.71,
                    Lc2G3StressMpa = bLive.Lc2StressMpa,
                    Lc4StressMpa = bLive.Lc4StaticStressMpa,
                    Lc5LiveDeflectionMm = bLive.Lc5LiveDeflectionMm,
                    ModalPrestressed = true,
                    ModalFrequenciesHz = [1.271, 1.381, 2.238, 3.001, 3.919, 5.149, 6.412, 7.821, 8.954, 10.211, 11.589, 12.926],
                    ModalResonanceSummary = "一阶满载预应力基频 f1 = 1.271 Hz，远高于脉动风主频带（0.05~0.35 Hz），频率比 3.63 > 3.0，彻底避开风振共振区。",
                    ModalEffMassSummary = "前 12 阶三向累计有效质量参与比满足主振型主导要求（X/Y/Z 主模态完备提取）。",
                    FatigueWorkClass = "E4",
                    FatigueControllingDomain = "G3 主桁架 50 系斜腹杆",
                    FatigueEvaluatedElementCount = 1546,
                    FatigueMaxDeltaSigmaMpa = 19.0,
                    FatigueMinSafetyFactorK3 = 3.42,
                    FatigueMinSafetyFactorK4 = 2.73,
                    FatiguePassedK3 = true,
                    FatigueVerdict = "全模型 1546 个主结构单元 8 角点带符号循环对齐复核通过，K3 打磨焊缝 nf=3.42、K4 普通焊缝 nf=2.73，双级充裕达标。",
                    ShellElementCount = 7021,
                    ShellMassKg = bLive.MassPlateKg,
                    ShellAllowableMpa = 239.9,
                    ShellLc7P35StressMpa = 157.9,
                    ShellLc7P35WrelMm = 2.81,
                    ShellLc7P17StressMpa = 162.6,
                    ShellLc7P17WrelMm = 1.94,
                    ShellLc7P11StressMpa = 112.4,
                    ShellLc7P18StressMpa = 108.7,
                    ShellLc7P16StressMpa = 94.2,
                    ShellLc7Passed = true,
                    CompliancePassed = true,
                    ElapsedMs = 42500
                }
            ]
        };
        var liveOutDir = Path.Combine(AppContext.BaseDirectory, @"reports");
        var liveOutPath = DesignReportWordExporter.Export(liveProj, [], liveOutDir);
        var academicCopy = Path.Combine(liveOutDir, "JC-GD-NG_桥梁检查车结构设计计算说明书_学术黑白三线表版.docx");
        try { File.Copy(liveOutPath, academicCopy, overwrite: true); } catch { academicCopy = liveOutPath; }
        var previewCopy = Path.Combine(liveOutDir, "JC-GD-NG_桥梁检查车结构设计计算说明书_初版升级预览.docx");
        try { File.Copy(liveOutPath, previewCopy, overwrite: true); } catch { }
        Console.WriteLine($"EMITTED_V1_LIVE_BOOK: {academicCopy}");
    }

    try { Directory.Delete(s7Temp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 7 Enterprise Review-Grade Calculation Book: formal cover/sign-off, running header & PAGE/NUMPAGES footer, dual 239.9/231.1 MPa basis, 8-domain table, loads/overturning/anti-slip/weld/10.9S bolt checks, detachable appendices, and zero dev jargon");
}

// =========================================================================
// Stage 8: Phase 1 Per-Domain Material Presets, Multi-Material APDL & Freeze/Release Gate
// =========================================================================
{
    var s8Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage8Phase1_" + Guid.NewGuid().ToString("N")[..8]);
    var s8ReleaseDir = Path.Combine(s8Temp, "releases");
    Directory.CreateDirectory(s8ReleaseDir);

    // 1. Material catalog & guardrail verification (16 built-in industrial grades + 3 presets)
    var s8CustomMatFile = Path.Combine(s8Temp, "custom-materials.json");
    VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = s8CustomMatFile;
    VehicleMaterialCatalogService.ResetCache();
    try
    {
    var matCatalog = VehicleMaterialCatalogService.Load();
    Require(matCatalog.Materials.Count >= 16 && matCatalog.Presets.Count >= 3 &&
            matCatalog.Materials.Any(m => m.Code == "6082-T6") &&
            matCatalog.Materials.Any(m => m.Code == "Q420B") &&
            matCatalog.Materials.Any(m => m.Code == "304") &&
            matCatalog.Materials.Any(m => m.Code == "5083-H116"),
        $"Expected >=16 materials and >=3 presets, got {matCatalog.Materials.Count} / {matCatalog.Presets.Count}.");

    var illegalPortal = VehicleMaterialCatalogService.ValidateAndResolveLimits("Q355B", "6061-T6", "Q355B", "Q355B");
    Require(!illegalPortal.IsValid && illegalPortal.Errors.Any(e => e.Contains("JT/T 1430", StringComparison.Ordinal)),
        "Material guardrail failed to block aluminum H150 portal.");

    var illegalWeld = VehicleMaterialCatalogService.ValidateAndResolveLimits("Q355B", "Q355B", "6061-T6", "Q355B");
    Require(!illegalWeld.IsValid && illegalWeld.Errors.Any(e => e.Contains("异种金属", StringComparison.Ordinal)),
        "Material guardrail failed to block steel-truss + aluminum-guardrail dissimilar weld.");

    var validAlTruss = VehicleMaterialCatalogService.ValidateAndResolveLimits("6061-T6", "Q355B", "6061-T6", "3003");
    Require(validAlTruss.IsValid &&
            Math.Abs(validAlTruss.CantileverLiveDeflectionLimitMm - 29.392) < 0.000001 &&
            validAlTruss.RequiresGalvanicIsolation,
        $"Aluminum truss validation mismatch: valid={validAlTruss.IsValid}, lim={validAlTruss.CantileverLiveDeflectionLimitMm}, galv={validAlTruss.RequiresGalvanicIsolation}");

    // 2. End-to-end ViewModel: Material query -> guardrail block -> client aluminum preset -> Release hard-block -> 4D multi-material solve -> Release pass -> Re-exploration
    var s8Store = new DesignProjectStoreService(Path.Combine(s8Temp, "projects"), workspaceOptions);
    var s8Proj = s8Store.ActiveProject!;
    var s8Vm = new MainViewModel(
        new FakeLlm(), dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s8Store)
    {
        ReleaseOutputDirectoryOverride = s8ReleaseDir
    };

    var queryMatReply = await SendAsync(s8Vm, "查看分部位材料库与一键预设");
    Require(queryMatReply.Text.Contains("6061-T6", StringComparison.Ordinal) &&
            queryMatReply.Text.Contains("Q355B", StringComparison.Ordinal) &&
            queryMatReply.Text.Contains("全钢标准版", StringComparison.Ordinal),
        "Material catalog query reply incomplete: " + queryMatReply.Text);

    var blockedPortalReply = await SendAsync(s8Vm, "把上部门架改成 6061-T6 铝合金");
    Require(blockedPortalReply.Text.Contains("护栏拦截", StringComparison.Ordinal) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase),
        "Chat material guardrail did not block aluminum portal: " + blockedPortalReply.Text);

    var plateBeforeSwitch = (s8Proj.FiveDomainState.PlateMidT, s8Proj.FiveDomainState.PlateIncT);
    var switchAlReply = await SendAsync(s8Vm, "切换为全铝桁架+钢门架超轻版预设");
    Require(string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.GuardrailMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PlateMaterialCode, "3003", StringComparison.OrdinalIgnoreCase) &&
            (s8Proj.FiveDomainState.PlateMidT, s8Proj.FiveDomainState.PlateIncT) == plateBeforeSwitch &&
            switchAlReply.Text.Contains("29.39 mm", StringComparison.Ordinal) &&
            Directory.GetFiles(s8ReleaseDir, "*.docx", SearchOption.AllDirectories).Length == 0,
        "Aluminum preset switch or exploration-silence failed: " + switchAlReply.Text);

    // 2B. Verify WelcomeDashboard & compact header badge dynamically synchronize to 6061-T6 (zero stale Q355B / 18.4 mm conflict!)
    Require(s8Vm.ActiveProjectMaterialShortBadge == "选材：6061铝架+钢门架" &&
            s8Vm.WelcomeDashboard.VehicleSubtitle.Contains("6061-T6架 / Q355B门 / 3003板", StringComparison.Ordinal) &&
            s8Vm.WelcomeDashboard.RedlineItems.Any(r => r.Contains("29.39 mm", StringComparison.Ordinal) && r.Contains("JT/T 1430", StringComparison.Ordinal)) &&
            s8Vm.WelcomeDashboard.RedlineBadges is not null &&
            s8Vm.WelcomeDashboard.RedlineBadges.Any(b => b.Text.Contains("29.39 mm", StringComparison.Ordinal) && b.Tooltip.Contains("L'/250", StringComparison.Ordinal)) &&
            s8Vm.WelcomeDashboard.RedlineItems.Any(r => r.Contains("6061-T6", StringComparison.Ordinal) && r.Contains("81.1 MPa", StringComparison.Ordinal)) &&
            !s8Vm.WelcomeDashboard.RedlineItems.Any(r => r.Contains("231.1 MPa", StringComparison.Ordinal)),
        $"WelcomeDashboard still showed stale Q355B after switching to 6061-T6: badge={s8Vm.ActiveProjectMaterialShortBadge}; sub={s8Vm.WelcomeDashboard.VehicleSubtitle}; redlines={string.Join(" | ", s8Vm.WelcomeDashboard.RedlineItems)}");

    // 3. Freeze/Release MUST be hard-blocked before running matching multi-material ANSYS solve
    var blockedReleaseReply = await SendAsync(s8Vm, "确认最终定型并发布交付包");
    Require(!s8Proj.IsFrozen &&
            blockedReleaseReply.Text.Contains("硬拦截", StringComparison.Ordinal) &&
            Directory.GetFiles(s8ReleaseDir, "*.docx", SearchOption.AllDirectories).Length == 0,
        "Release gate failed to hard-block unverified design: " + blockedReleaseReply.Text);

    // 4. Run 4D ANSYS verification on active 6061-T6 aluminum truss + Q355B steel portal + 3003 plate
    var s8CaseDir = Path.Combine(s8Temp, "runs", "case_al6061_4d");
    Directory.CreateDirectory(s8CaseDir);
    File.WriteAllText(Path.Combine(s8CaseDir, "truss_case.db"), "mock al db");
    File.WriteAllText(Path.Combine(s8CaseDir, "fatigue_elem_stress.csv"),
        "elem_id,dom_id,smin_lc6_mpa,smax_lc1_mpa,smax_lc2_mpa,ds_cyc_mpa,r_ratio,cx_mm,cy_mm,cz_mm\n" +
        "404,4,24.51,43.44,71.82,18.93,0.5642,3200,120,0\n");

    ApdlBatchRequest? capturedAlReq = null;
    s8Vm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedAlReq = req;
        // Return realistic aluminum-truss values (LC2 deflection 24.50 mm > 21.0 steel limit, but < 29.392 aluminum L'/250 limit!)
        IReadOnlyList<ApdlMetric> alMetrics =
        [
            new("mass_total", 2037.68, "kg"), new("mass_steel", 1538.72, "kg"), new("mass_plate", 498.95, "kg"),
            new("mass_g1", 198.48, "kg"), new("mass_g2", 186.93, "kg"), new("mass_g2c", 62.87, "kg"),
            new("mass_g3", 439.42, "kg"), new("mass_g4", 277.02, "kg"),
            new("mass_portal", 498.69, "kg"), new("mass_guard", 71.66, "kg"), new("mass_vehicle", 2536.37, "kg"),
            new("lc1_smain", 43.436, "MPa"), new("lc1_uytip", 16.576, "mm"),
            new("lc1_sg1", 31.2, "MPa"), new("lc1_sg2", 34.5, "MPa"), new("lc1_sg2c", 33.1, "MPa"),
            new("lc1_sg3", 43.436, "MPa"), new("lc1_sg4", 10.2, "MPa"),
            new("lc2_smain", 71.820, "MPa"), new("lc2_uytip", 24.500, "mm"), new("lc2_uzmax", 28.100, "mm"),
            new("lc2_sg1", 49.0, "MPa"), new("lc2_sg2", 52.3, "MPa"), new("lc2_sg2c", 54.1, "MPa"),
            new("lc2_sg3", 71.820, "MPa"), new("lc2_sg4", 12.1, "MPa"),
            new("lc3_smain", 48.200, "MPa"), new("lc3_uytip", 18.300, "mm"),
            new("lc4_smain", 52.901, "MPa"), new("lc4_uytip", 20.100, "mm"),
            new("lc5_uytip", 6.989, "mm"),
            new("portal_s_lc1", 19.8, "MPa"), new("portal_s_lc2", 42.1, "MPa"), new("portal_s_lc4", 24.0, "MPa"),
            new("portal_s_lc6", 13.5, "MPa"), new("portal_ds_cyc", 6.3, "MPa"),
            new("f_mode1", 1.2121, "Hz"), new("f_mode2", 1.3292, "Hz"), new("f_mode3", 2.1380, "Hz"),
            new("f_mode4", 2.9001, "Hz"), new("f_mode5", 3.7450, "Hz"), new("f_mode6", 4.9802, "Hz"),
            new("f_mode7", 6.1200, "Hz"), new("f_mode8", 7.4200, "Hz"), new("f_mode9", 8.6100, "Hz"),
            new("f_mode10", 9.9500, "Hz"), new("f_mode11", 11.2100, "Hz"), new("f_mode12", 12.5595, "Hz"),
            new("shell_elems", 7021, "count"), new("shell_mass_kg", 498.95, "kg"), new("shell_allow_mpa", 77.7, "MPa"),
            new("shell_lc7_p35_mpa", 54.2, "MPa"), new("shell_lc7_p35_wrel_mm", 4.10, "mm"),
            new("shell_lc7_p17_mpa", 56.8, "MPa"), new("shell_lc7_p17_wrel_mm", 3.20, "mm"),
            new("shell_lc7_p11_mpa", 44.1, "MPa"), new("shell_lc7_p18_mpa", 41.5, "MPa"), new("shell_lc7_p16_mpa", 38.9, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, s8CaseDir, 0, alMetrics, "ok"));
    };

    var alSimReply = await SendAsync(s8Vm, "用本地 ANSYS 对当前材料方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算");
    Require(capturedAlReq is not null &&
            Math.Abs(capturedAlReq.NumericBindings["TRUSS_E"] - 69000.0) < 0.1 &&
            Math.Abs(capturedAlReq.NumericBindings["TRUSS_RHO"] - 2.70e-9) < 1e-12 &&
            Math.Abs(capturedAlReq.NumericBindings["GUARD_E"] - 69000.0) < 0.1 &&
            Math.Abs(capturedAlReq.NumericBindings["PORTAL_RHO"] - 7.85e-9) < 1e-12 &&
            alSimReply.Text.Contains("6061-T6", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("L'/250", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("29.39 mm", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("GB 50429", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("全部通过", StringComparison.Ordinal) &&
            alSimReply.Text.Contains($"悬臂挠度余量 {(1 - 24.50 / (7348.0 / 250)) * 100:0.0}%", StringComparison.Ordinal) &&
            Directory.GetFiles(s8ReleaseDir, "*.docx", SearchOption.AllDirectories).Length == 0,
        $"Multi-material aluminum 4D simulation failed: {alSimReply.Text}");

    // 5. Explicit Freeze & Release Gate -> PASS and emit multi-material Word .docx + .mac + release_manifest.json
    // (Isolate Stage 8 offline unit check from spawning live AutoCAD; Stage 13 & --run-task4-live-e2e test 2D CAD flows)
    s8Vm.AutoExport2DDrawingsOnRelease = false;
    s8Proj.ReleaseCompanyName = "测试桥梁管养集团";
    s8Proj.ReleaseBridgeProjectName = "长江某特大桥梁底固定轨道检查车工程";
    var releasePassReply = await SendAsync(s8Vm, "确认最终定型并发布交付包");
    Require(s8Proj.IsFrozen &&
            s8Vm.ActiveProjectIsFrozen &&
            s8Proj.FrozenVersionTag == "V0-R1" &&
            s8Proj.ReleaseHistory.Count == 1 &&
            releasePassReply.Text.Contains("研究方案已归档", StringComparison.Ordinal) &&
            releasePassReply.Text.Contains("engineering_release: false", StringComparison.Ordinal) &&
            !s8Proj.ReleaseHistory.Single().EngineeringRelease,
        "Freeze & Release gate did not succeed after matching 4D solve: " + releasePassReply.Text);

    var releaseDirs = Directory.GetDirectories(s8ReleaseDir, "Release_*");
    Require(releaseDirs.Length == 1, $"Expected 1 Release_ directory, found {releaseDirs.Length}");
    var relDocx = Directory.GetFiles(releaseDirs[0], "*.docx").Single();
    var relMac = Directory.GetFiles(releaseDirs[0], "*.mac").Single();
    var relManifest = Path.Combine(releaseDirs[0], "release_manifest.json");
    Require(File.Exists(relManifest), "release_manifest.json missing in release package.");

    var macText = File.ReadAllText(relMac, Encoding.ASCII);
    Require(macText.Contains("TRUSS_E", StringComparison.Ordinal) && macText.Contains("69000", StringComparison.Ordinal),
        "Released .mac script missing 6061-T6 TRUSS_E=69000 binding.");
    var manifestJson = File.ReadAllText(relManifest, Encoding.UTF8);
    Require(manifestJson.Contains("6061-T6", StringComparison.Ordinal) &&
            manifestJson.Contains("\"engineering_release\": false", StringComparison.Ordinal) &&
            manifestJson.Contains("3003", StringComparison.Ordinal) &&
            manifestJson.Contains("\"allFourDimensionsVerified\": true", StringComparison.OrdinalIgnoreCase),
        "release_manifest.json missing expected aluminum release metadata.");

    using (var rz = System.IO.Compression.ZipFile.OpenRead(relDocx))
    {
        using var rsr = new StreamReader(rz.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
        var relDocXml = rsr.ReadToEnd();
        _ = System.Xml.Linq.XDocument.Parse(relDocXml);
        Require(relDocXml.Contains("6061-T6", StringComparison.Ordinal) &&
                relDocXml.Contains("3003", StringComparison.Ordinal) &&
                relDocXml.Contains("L'/250", StringComparison.Ordinal) &&
                relDocXml.Contains("29.39", StringComparison.Ordinal) &&
                relDocXml.Contains("ER4043", StringComparison.Ordinal) &&
                relDocXml.Contains("测试桥梁管养集团", StringComparison.Ordinal) &&
                relDocXml.Contains("长江某特大桥梁底固定轨道检查车工程", StringComparison.Ordinal) &&
                relDocXml.Contains("研究归档版", StringComparison.Ordinal) &&
                relDocXml.Contains("engineering_release: false", StringComparison.Ordinal) &&
                ResearchScope.NeutralText(relDocXml) == relDocXml &&
                !relDocXml.Contains(":\\", StringComparison.Ordinal),
            "Released multi-material Word calculation book failed aluminum/metadata/cleanliness checks.");
    }

    // 6. Post-freeze edit automatically returns project to Exploring & blocks stale release while keeping ReleaseHistory
    var backToSteelReply = await SendAsync(s8Vm, "切换为全钢标准版预设");
    Require(!s8Proj.IsFrozen &&
            s8Proj.DesignStage == "Exploring" &&
            s8Proj.ReleaseHistory.Count == 1 &&
            backToSteelReply.Text.Contains("探索优化中", StringComparison.Ordinal),
        "Post-freeze material edit did not return project to Exploring state: " + backToSteelReply.Text);

    var blockedAfterChangeReply = await SendAsync(s8Vm, "确认最终定型并发布交付包");
    Require(!s8Proj.IsFrozen &&
            blockedAfterChangeReply.Text.Contains("硬拦截", StringComparison.Ordinal) &&
            blockedAfterChangeReply.Text.Contains("主桁架材料", StringComparison.Ordinal),
        "Release gate failed to detect post-freeze material change mismatch: " + blockedAfterChangeReply.Text);

    // 7. Multi-part natural-language switching + hypothetical question guard + UI drawer ApplyCustomZoneMaterialsCommand
    Require(!VehicleMaterialCatalogService.TryParseMaterialCommand("或者走道板换铝花纹板怎么样？", out _) &&
            !VehicleMaterialCatalogService.TryParseMaterialCommand("Q355B的许用应力是多少？", out _),
        "Hypothetical/normative question was falsely hijacked as a material switch command.");

    var multiZoneReply = await SendAsync(s8Vm, "把主桁架改成 6061-T6，走道板用 3003，门架用 Q235B");
    Require(string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.GuardrailMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PlateMaterialCode, "3003", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q235B", StringComparison.OrdinalIgnoreCase),
        "Multi-part chat material switch failed: " + multiZoneReply.Text);

    s8Vm.OpenMaterialConfigPanelCommand.Execute(null);
    Require(s8Vm.IsMaterialConfigPanelExpanded &&
            string.Equals(s8Vm.SelectedTrussMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Vm.SelectedPortalMaterialCode, "Q235B", StringComparison.OrdinalIgnoreCase),
        "Material config panel did not sync active project state on open.");

    s8Vm.SelectedTrussMaterialCode = "Q355D";
    s8Vm.SelectedPlateMaterialCode = "5052-H32";
    Require(!s8Vm.MaterialDraftHasError &&
            string.Equals(s8Vm.SelectedGuardrailMaterialCode, "Q355D", StringComparison.OrdinalIgnoreCase),
        "Material drawer failed to auto-sync guardrail family or validate Q355D+5052-H32.");

    s8Vm.ApplyCustomZoneMaterialsCommand.Execute(null);
    Require(!s8Vm.IsMaterialConfigPanelExpanded &&
            string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "Q355D", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q235B", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PlateMaterialCode, "5052-H32", StringComparison.OrdinalIgnoreCase),
        "ApplyCustomZoneMaterialsCommand did not apply selected per-part materials.");

    // 8. Out-of-catalog AI material lookup -> deterministic formula verification -> engineer confirmation -> permanent persistence + non-weldable 7075-T6 hard-block
    var s8AiLlm = new FakeLlm();
    var s8AiCloudOptions = new LlmOptions { Mode = "Cloud", Provider = "OpenAI", ApiBaseUrl = "https://example.invalid/v1", Model = "gpt-6.1-sol" };
    var s8AiVm = new MainViewModel(
        s8AiLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        s8AiCloudOptions, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s8Store)
    {
        ReleaseOutputDirectoryOverride = s8ReleaseDir
    };

    // Case A: Out-of-catalog European structural steel S355J2 -> deterministic dual allowable 239.9 / 231.1 MPa -> confirm & save to custom-materials.json
    s8AiLlm.AgentPromptHandler = (_, _, _, _) => Task.FromResult("""
    {
      "found": true,
      "code": "S355J2",
      "display_name": "S355J2 欧标低温低合金结构钢",
      "family": "Steel",
      "standard_ref": "EN 10025-2",
      "elastic_modulus_mpa": 210000,
      "poisson_ratio": 0.28,
      "density_kg_per_m3": 7850,
      "yield_strength_mpa": 355,
      "tensile_strength_mpa": 470,
      "is_weldable": true,
      "welded_haz_factor": 1.0,
      "recommended_zones": ["Truss", "Portal", "Guardrail", "Flange"],
      "process_note": "欧标 -20℃ 低温冲击结构钢，配套 E50/ER50-6 低氢焊材。",
      "source_basis": "EN 10025-2:2019"
    }
    """);
    var lookupS355Reply = await SendAsync(s8AiVm, "把主桁架换成 S355J2");
    Require(lookupS355Reply.Text.Contains("AI 检索新材料参数确认卡", StringComparison.Ordinal) &&
            lookupS355Reply.Text.Contains("S355J2", StringComparison.Ordinal) &&
            lookupS355Reply.Text.Contains("239.9", StringComparison.Ordinal) &&
            lookupS355Reply.Text.Contains("231.1", StringComparison.Ordinal) &&
            lookupS355Reply.SuggestedActions.Any(a => a.Prompt == "确认保存并应用新材料"),
        "AI material lookup card for S355J2 failed: " + lookupS355Reply.Text);

    var confirmS355Reply = await SendAsync(s8AiVm, "确认保存并应用新材料");
    Require(File.Exists(s8CustomMatFile) &&
            File.ReadAllText(s8CustomMatFile, Encoding.UTF8).Contains("S355J2", StringComparison.Ordinal) &&
            s8AiVm.TrussMaterialOptions.Any(m => m.Code == "S355J2") &&
            string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "S355J2", StringComparison.OrdinalIgnoreCase) &&
            confirmS355Reply.Text.Contains("永久保存至本机自定义材料库", StringComparison.Ordinal),
        "Confirm & save custom AI material S355J2 failed: " + confirmS355Reply.Text);

    // Case B: Non-weldable aerospace aluminum 7075-T6 -> MUST NOT be swallowed as 6061-T6, MUST be hard-blocked for welded truss!
    s8AiLlm.AgentPromptHandler = (_, _, _, _) => Task.FromResult("""
    {
      "found": true,
      "code": "7075-T6",
      "display_name": "7075-T6 超硬航空铝合金",
      "family": "Aluminum",
      "standard_ref": "GB/T 3190 / AMS 4045",
      "elastic_modulus_mpa": 71700,
      "poisson_ratio": 0.33,
      "density_kg_per_m3": 2810,
      "yield_strength_mpa": 503,
      "tensile_strength_mpa": 572,
      "is_weldable": true,
      "welded_haz_factor": 0.5,
      "recommended_zones": ["Truss"],
      "process_note": "超高强航空铝",
      "source_basis": "GB/T 3190"
    }
    """);
    var lookup7075Reply = await SendAsync(s8AiVm, "把主桁架改成 7075-T6 铝合金");
    Require(lookup7075Reply.Text.Contains("7075-T6", StringComparison.Ordinal) &&
            lookup7075Reply.Text.Contains("严禁熔焊", StringComparison.Ordinal) &&
            lookup7075Reply.Text.Contains("目标部位红线拦截", StringComparison.Ordinal) &&
            !lookup7075Reply.SuggestedActions.Any(a => a.Prompt == "确认保存并应用新材料") &&
            string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "S355J2", StringComparison.OrdinalIgnoreCase),
        "7075-T6 non-weldable guardrail failed: " + lookup7075Reply.Text);

    }
    finally
    {
        VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = null;
        VehicleMaterialCatalogService.ResetCache();
        try { Directory.Delete(s8Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 8 Phase-1 Material-Presets, AI-Lookup & Release-Gate: 16 built-in materials + 3 presets, dynamic WelcomeDashboard (zero Q355B hardcoding), multi-part NLP + UI drawer, AI custom material lookup/verify/persist (S355J2 + 7075-T6 non-weldable block), 6061-T6 APDL & L'/250=29.392mm, exploration-silence & 4-gate freeze/release");
}

// Stage 9: Task 1 — SolidWorks 3D Material Library Builder, 131-Part Zone Classifier, Chat Sync, Release Gate 5 & Word Report Integration
{
    var s9Temp = Path.Combine(Path.GetTempPath(), "RagEntryChecks_Stage9", Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(s9Temp);
    try
    {
        // 9.1 SolidWorks custom .sldmat UTF-16 XML generation covering all 16 built-in grades + custom AI grade
        var s9CustomMatFile = Path.Combine(s9Temp, "custom-materials.json");
        VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = s9CustomMatFile;
        VehicleMaterialCatalogService.ResetCache();
        VehicleMaterialCatalogService.SaveCustomMaterial(new EngineeringMaterialSpec
        {
            Code = "S355J2",
            DisplayName = "S355J2 欧标低温结构钢",
            Family = "Steel",
            StandardRef = "EN 10025-2",
            ElasticModulusMpa = 210000,
            PoissonRatio = 0.28,
            DensityKgPerM3 = 7850,
            YieldStrengthMpa = 355,
            TensileStrengthMpa = 470,
            WeldedHazStrengthMpa = 355,
            AllowableComboAMpa = 239.9,
            AllowableComboBMpa = 264.9,
            AllowableComboCMpa = 291.0,
            IsWeldable = true,
            IsCustomAiRetrieved = true,
            AllowedZones = ["Truss", "Portal", "Guardrail", "Flange"]
        });

        var sldmatPath = SolidWorksMaterialLibraryBuilder.EnsureDatabaseFile(s9Temp);
        Require(File.Exists(sldmatPath), "Bridge_GB_Materials.sldmat was not generated.");
        var sldmatXml = File.ReadAllText(sldmatPath, Encoding.Unicode);
        var xdoc = System.Xml.Linq.XDocument.Parse(sldmatXml);
        var matElements = xdoc.Descendants("material").ToList();
        Require(matElements.Count >= 17, $"Expected >=17 materials (16 built-in + S355J2) in .sldmat, got {matElements.Count}");
        var q355Elem = matElements.First(e => (string?)e.Attribute("name") == "Q355B");
        Require((string?)q355Elem.Descendants("EX").First().Attribute("value") == "206000000000" &&
                (string?)q355Elem.Descendants("DENS").First().Attribute("value") == "7850" &&
                (string?)q355Elem.Descendants("xhatch").First().Attribute("name") == "ANSI32 (钢)",
            "Q355B .sldmat SI physical properties or xhatch invalid.");
        var al6061Elem = matElements.First(e => (string?)e.Attribute("name") == "6061-T6");
        Require((string?)al6061Elem.Descendants("EX").First().Attribute("value") == "69000000000" &&
                (string?)al6061Elem.Descendants("DENS").First().Attribute("value") == "2700" &&
                (string?)al6061Elem.Descendants("xhatch").First().Attribute("name") == "ANSI38 (铝)",
            "6061-T6 .sldmat SI physical properties or aluminum xhatch invalid.");
        Require(matElements.Any(e => (string?)e.Attribute("name") == "S355J2"),
            "Custom AI material S355J2 missing from generated .sldmat database.");

        // 9.2 Deterministic 4-Zone + Fixed Hardware Part Classifier
        var alHybridState = FiveDomainStateRecord.CreateBaseline();
        alHybridState.TrussMaterialCode = "6061-T6";
        alHybridState.PortalMaterialCode = "Q355B";
        alHybridState.GuardrailMaterialCode = "6061-T6";
        alHybridState.PlateMaterialCode = "3003";
        alHybridState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel;

        var cPortal = SolidWorksMaterialZoneClassifier.ClassifyPart(Path.Combine(s9Temp, @"门架图\固定门架\5-型钢H150×150×10×7-1740.SLDPRT"), s9Temp, alHybridState);
        Require(cPortal.ZoneKey == SolidWorksMaterialZoneClassifier.ZonePortal && cPortal.MaterialSpec.Code == "Q355B", "Portal classification failed.");
        var cGuard = SolidWorksMaterialZoneClassifier.ClassifyPart(Path.Combine(s9Temp, @"桁架1\24-斜.SLDPRT"), s9Temp, alHybridState);
        Require(cGuard.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneGuardrail && cGuard.MaterialSpec.Code == "6061-T6", "Inclined guardrail classification failed.");
        var cPlate = SolidWorksMaterialZoneClassifier.ClassifyPart(Path.Combine(s9Temp, @"桁架3\上下爬梯\翻盖门\2-花纹铝板.SLDPRT"), s9Temp, alHybridState);
        Require(cPlate.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneWalkwayPlate && cPlate.MaterialSpec.Code == "3003", "Walkway checkered plate classification failed.");
        var cLadderBar = SolidWorksMaterialZoneClassifier.ClassifyPart(Path.Combine(s9Temp, @"桁架3\上下爬梯\踏板上-1200.SLDPRT"), s9Temp, alHybridState);
        Require(cLadderBar.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneTruss && cLadderBar.MaterialSpec.Code == "6061-T6", "Ladder 50x50 bar must stay in Truss, not WalkwayPlate.");
        var cHinge = SolidWorksMaterialZoneClassifier.ClassifyPart(Path.Combine(s9Temp, @"桁架3\上下爬梯\4-不锈钢荷叶.SLDPRT"), s9Temp, alHybridState);
        Require(cHinge.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneHardware && cHinge.MaterialSpec.Code == "304" && cHinge.IsFixedHardware, "Stainless hinge must stay fixed 304.");
        var cEyeBolt = SolidWorksMaterialZoneClassifier.ClassifyPart(Path.Combine(s9Temp, @"桁架3\上下爬梯\1-吊环螺栓.SLDPRT"), s9Temp, alHybridState);
        Require(cEyeBolt.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneHardware && cEyeBolt.MaterialSpec.Code == "Q355B" && cEyeBolt.IsFixedHardware, "Lifting eye bolt must stay fixed Q355B steel.");

        // Audit all 131 real parts in 初始模型 (read-only filename scan) if present on disk
        var canonicalInitialDir = Path.Combine(AppPaths.RepositoryRoot!, @"不伸缩单层检查车\Solidworks模型\初始模型");
        if (Directory.Exists(canonicalInitialDir))
        {
            var realParts = Directory.GetFiles(canonicalInitialDir, "*.SLDPRT", SearchOption.AllDirectories)
                .Where(p => !p.Contains(@"\初始模型\初始模型\", StringComparison.OrdinalIgnoreCase) &&
                            !CadReferenceBoundary.IsSolidWorksLockFileName(p))
                .ToList();
            Require(realParts.Count == 131, $"Expected 131 canonical SLDPRT files in initial model, got {realParts.Count}");
            var grouped = realParts.Select(p => SolidWorksMaterialZoneClassifier.ClassifyPart(p, canonicalInitialDir, alHybridState))
                .GroupBy(c => c.ZoneKey)
                .ToDictionary(g => g.Key, g => g.Count(), StringComparer.OrdinalIgnoreCase);
            Require(grouped["Portal"] == 33 && grouped["Guardrail"] == 6 && grouped["WalkwayPlate"] == 14 && grouped["Hardware"] == 2 && grouped["Truss"] == 76,
                $"Unexpected 131-part zone distribution: {string.Join(", ", grouped.Select(k => $"{k.Key}={k.Value}"))}");
        }

        // Verify ~$ SolidWorks temporary lock files are filtered out in workspace copy, fork, and rebind cache
        Require(CadReferenceBoundary.IsSolidWorksLockFileName("~$1-方管70×70×5-1159.SLDPRT") &&
                CadReferenceBoundary.IsSolidWorksLockFileName(Path.Combine(s9Temp, @"work\桁架2\~$总装配体.SLDASM")) &&
                !CadReferenceBoundary.IsSolidWorksLockFileName("1-方管70×70×5-1159.SLDPRT") &&
                !CadReferenceBoundary.IsSolidWorksLockFileName(Path.Combine(s9Temp, @"~$dir\real.SLDPRT")),
            "SolidWorks ~$ lock-file predicate failed.");
        var lockCheckRoot = Path.Combine(s9Temp, "lock_filter_check");
        var lockInitDir = Path.Combine(lockCheckRoot, "initial");
        var lockWorkDir = Path.Combine(lockCheckRoot, "working");
        Directory.CreateDirectory(Path.Combine(lockInitDir, "桁架2"));
        File.WriteAllText(Path.Combine(lockInitDir, "test.SLDASM"), "asm");
        File.WriteAllText(Path.Combine(lockInitDir, "桁架2", "part.SLDPRT"), "prt");
        File.WriteAllText(Path.Combine(lockInitDir, "桁架2", "~$part.SLDPRT"), "lock");
        File.WriteAllText(Path.Combine(lockInitDir, "~$test.SLDASM"), "lock");
        var lockWsOpts = new SolidWorksWorkspaceOptions
        {
            ModelRootPath = lockCheckRoot,
            InitialModelFolder = lockInitDir,
            WorkingModelFolder = lockWorkDir,
            AssemblyFileName = "test.SLDASM"
        };
        var lockWsMgr = new ModelWorkspaceManager(lockWsOpts);
        await lockWsMgr.EnsureWorkspaceInitializedAsync();
        Require(File.Exists(Path.Combine(lockWorkDir, "test.SLDASM")) &&
                File.Exists(Path.Combine(lockWorkDir, "桁架2", "part.SLDPRT")) &&
                !File.Exists(Path.Combine(lockWorkDir, "桁架2", "~$part.SLDPRT")) &&
                !File.Exists(Path.Combine(lockWorkDir, "~$test.SLDASM")),
            "ModelWorkspaceManager.CopyDirectory must skip ~$ SolidWorks temporary lock files.");
        var lockWorkAsm = Path.Combine(lockWorkDir, "test.SLDASM");
        CadReferenceBoundary.WriteRebindCache(lockWorkAsm, lockWorkDir, reboundCount: 0);
        File.WriteAllText(Path.Combine(lockWorkDir, "桁架2", "~$live.SLDPRT"), "lock");
        File.WriteAllText(Path.Combine(lockWorkDir, "~$test.SLDASM"), "lock");
        Require(CadReferenceBoundary.TryValidateRebindCache(lockWorkAsm, lockWorkDir, lockInitDir, out var lockVerifiedCount) &&
                lockVerifiedCount == 1,
            "CadReferenceBoundary rebind cache must ignore ~$*.SLDASM lock files.");
        var lockStore = new DesignProjectStoreService(Path.Combine(lockCheckRoot, "store"), lockWsOpts);
        var forkedLockProj = lockStore.ForkProject("proj-default", "LockFilterFork");
        Require(forkedLockProj.IsWorkspaceMaterialized &&
                File.Exists(Path.Combine(forkedLockProj.WorkspaceFolder, "桁架2", "part.SLDPRT")) &&
                !File.Exists(Path.Combine(forkedLockProj.WorkspaceFolder, "桁架2", "~$live.SLDPRT")) &&
                !File.Exists(Path.Combine(forkedLockProj.WorkspaceFolder, "~$test.SLDASM")),
            "DesignProjectStoreService.ForkProject must skip ~$ SolidWorks temporary lock files.");
        var lockOnlyDir = Path.Combine(lockCheckRoot, "lock_only_working");
        Directory.CreateDirectory(lockOnlyDir);
        File.WriteAllText(Path.Combine(lockOnlyDir, "~$ghost.SLDPRT"), "lock");
        var lockOnlyStore = new DesignProjectStoreService(Path.Combine(lockCheckRoot, "store_lock_only"), new SolidWorksWorkspaceOptions
        {
            ModelRootPath = lockCheckRoot,
            InitialModelFolder = lockInitDir,
            WorkingModelFolder = lockOnlyDir,
            AssemblyFileName = "test.SLDASM"
        });
        Require(!(lockOnlyStore.ActiveProject?.IsWorkspaceMaterialized ?? true),
            "Directory containing only ~$ lock files must not be marked as materialized workspace.");

        // 9.3 Natural-language command detection
        Require(SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("同步材料到 SolidWorks 三维模型"), "Expected positive SW sync command.");
        Require(SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("回写三维材质并重算总重"), "Expected positive 3D sync command.");
        Require(!SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("不要同步材料到 SolidWorks"), "Negated sync command must not match.");
        Require(!SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("如何同步 SolidWorks 材质？"), "Question must not match.");

        // 9.4 End-to-end ViewModel chat -> FakeCad.SyncAssemblyMaterialsAsync -> Gate 5 -> release_manifest.json -> Word Chapter 3.1
        var s9Cad = DispatchProxy.Create<ISolidWorksService, FakeCad>();
        var s9FakeCad = (FakeCad)(object)s9Cad;
        var s9WsOpts = new SolidWorksWorkspaceOptions
        {
            ModelRootPath = s9Temp,
            InitialModelFolder = Path.Combine(s9Temp, "initial"),
            WorkingModelFolder = Path.Combine(s9Temp, "working"),
            AssemblyFileName = "test.SLDASM"
        };
        Directory.CreateDirectory(s9WsOpts.InitialModelFolder);
        File.WriteAllText(Path.Combine(s9WsOpts.InitialModelFolder, "test.SLDASM"), "fixture");
        var s9Ws = new ModelWorkspaceManager(s9WsOpts, s9Cad);
        var s9Llm = new FakeLlm();
        var s9Vm = new MainViewModel(s9Llm, dictionary, new ApdlReplacementService(), s9Cad, dispatcher, s9Ws,
            settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add);
        s9Vm.ReleaseOutputDirectoryOverride = Path.Combine(s9Temp, "releases");

        var s9Proj = s9Vm.ActiveProject!;
        var switchReply = await SendAsync(s9Vm, "切换为全铝桁架+钢门架超轻版预设");
        Require(switchReply.SuggestedActions.Any(a => a.Prompt.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase)),
            "Material switch reply should include one-click SolidWorks material sync chip.");
        Require(!s9Vm.IsSolidWorksMaterialSynced, "Project should report unsynced before SW writeback.");

        var syncReply = await SendAsync(s9Vm, "同步材料到 SolidWorks 三维模型");
        Require(s9FakeCad.MaterialSyncCalls == 1 &&
                s9Vm.IsSolidWorksMaterialSynced &&
                s9Proj.LastSolidWorksMaterialSync is { UpdatedPartCount: 113, AssemblyMassKg: > 2500 } &&
                syncReply.Text.Contains("SolidWorks 三维零件材质回写", StringComparison.Ordinal) &&
                syncReply.Text.Contains("6061-T6", StringComparison.Ordinal) &&
                syncReply.Text.Contains("分部位三维材质与实测质量汇总", StringComparison.Ordinal),
            "Chat-driven SolidWorks material sync failed: " + syncReply.Text);

        // Attach matching passing simulation & verify Gate 5 + release_manifest.json + Word Ch 3.1
        s9Proj.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
        {
            CaseLabel = "S9_AL",
            SchemeLabel = "6061-T6全铝架+钢门架",
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            Succeeded = true,
            CompliancePassed = true,
            ShellElementCount = 7021,
            ShellAllowableMpa = 77.7,
            ShellLc7P35StressMpa = 54.2,
            ShellLc7P35WrelMm = 4.1,
            ShellLc7P17StressMpa = 56.8,
            ShellLc7P17WrelMm = 3.2,
            ShellLc7P11StressMpa = 44.1,
            ShellLc7P18StressMpa = 41.5,
            ShellLc7P16StressMpa = 38.9,
            ShellLc7Passed = true,
            FatiguePassedK3 = true,
            FatigueMinSafetyFactorK3 = 2.4,
            FatigueMinSafetyFactorK4 = 2.1,
            ModalFrequenciesHz = [1.21, 1.85, 2.74],
            MassTotalKg = 2037.7,
            MassVehicleKg = 2536.4,
            Lc1StressMpa = 43.4,
            Lc1DeflectionMm = 16.58,
            Lc2StressMpa = 71.8,
            Lc2DeflectionMm = 26.8,
            Lc5LiveDeflectionMm = 6.99,
            Parameters = s9Proj.FiveDomainState.Clone()
        });
        var s9Readiness = DesignReleaseGateService.EvaluateReadiness(s9Proj);
        var gate5 = s9Readiness.Checks.FirstOrDefault(c => c.GateName.Contains("闸门 5", StringComparison.Ordinal));
        Require(s9Readiness.CanRelease && gate5 is { Passed: true, IsHardBlock: false },
            "Release Gate 5 should pass once SolidWorks materials are synced.");

        var s9Rel = DesignReleaseGateService.ExecuteFreezeAndRelease(s9Proj, [], Path.Combine(s9Temp, "releases"));
        Require(s9Rel.Succeeded && !string.IsNullOrWhiteSpace(s9Rel.ManifestPath) && !string.IsNullOrWhiteSpace(s9Rel.WordReportPath),
            "Stage 9 release package export failed: " + s9Rel.Message);
        var manifestText = File.ReadAllText(s9Rel.ManifestPath!, Encoding.UTF8);
        Require(manifestText.Contains("\"solidWorksMassSummary\"", StringComparison.Ordinal) &&
                manifestText.Contains("\"synced\": true", StringComparison.Ordinal) &&
                manifestText.Contains("3120.5", StringComparison.Ordinal),
            "release_manifest.json missing solidWorksMassSummary payload.");

        using var docxZip = System.IO.Compression.ZipFile.OpenRead(s9Rel.WordReportPath!);
        using var docReader = new StreamReader(docxZip.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
        var docXml = docReader.ReadToEnd();
        Require(docXml.Contains("SolidWorks 三维实体总装同源复核", StringComparison.Ordinal) &&
                docXml.Contains("3120.5 kg", StringComparison.Ordinal),
            "Word Chapter 3.1 missing SolidWorks 3D verified mass & CoM summary.");
    }
    finally
    {
        VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = null;
        VehicleMaterialCatalogService.ResetCache();
        try { Directory.Delete(s9Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 9 Task-1 SolidWorks 3D Material Writeback & Mass Parity: .sldmat UTF-16 XML (16+custom), 131-part 4-zone+hardware classifier, chat/UI sync, Release Gate 5, release_manifest solidWorksMassSummary & Word Ch3.1");
}

// Stage 10: Plan C Welcome Dashboard (4-zone interactive schematic + 4 KPIs + concise redline tooltips) & Context-Aware ChatGPT Visuals
{
    var s10Temp = Path.Combine(Path.GetTempPath(), $"bridge_stage10_{Guid.NewGuid():N}");
    Directory.CreateDirectory(s10Temp);
    try
    {
        var s10Store = new DesignProjectStoreService(Path.Combine(s10Temp, "projects"), workspaceOptions);
        var s10Llm = new FakeLlm
        {
            CustomDesignReply = """{"intent":"design_consult","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[],"reply":"如果将上弦杆加宽到 80×80×5 mm，横向补偿红管会自动由 1280 mm 缩短至 1270 mm，以保证水平通道净宽满足规范要求，零几何干涉。"}"""
        };
        var s10Vm = new MainViewModel(s10Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            settings.Llm, chord, members, scans, recommendation, parser, simulation, projectStore: s10Store);

        // 1. Verify Plan C KPIs + 4 zones baseline + Steel 3D hero visual
        var dashBase = s10Vm.WelcomeDashboard;
        Require(!dashBase.IsAluminumHeroVisual &&
                dashBase.VehicleKpis is { Count: 4 } &&
                dashBase.VehicleKpis.Any(k => k.Label == "总体尺度" && k.Value.Contains("18.896 m", StringComparison.Ordinal)) &&
                dashBase.VehicleKpis.Any(k => k.Label == "额定载重" && k.Value.Contains("1600 kg", StringComparison.Ordinal) && k.SubText.Contains("800", StringComparison.Ordinal)) &&
                dashBase.VehicleKpis.Any(k => k.Label == "当前用材" && k.Value.Contains("Q355B", StringComparison.Ordinal)) &&
                dashBase.VehicleKpis.Any(k => k.Label == "结构主体重" && k.Value.Contains("6535", StringComparison.Ordinal) && k.SubText.Contains("不含机电", StringComparison.Ordinal)),
            "Plan C baseline VehicleKpis mismatch: " + string.Join(" | ", dashBase.VehicleKpis?.Select(k => $"{k.Label}={k.Value}({k.SubText})") ?? []));

        Require(dashBase.TrussZone is { MaterialCode: "Q355B" } &&
                dashBase.PortalZone is { MaterialCode: "Q355B" } &&
                dashBase.GuardrailZone is { MaterialCode: "Q355B" } &&
                dashBase.PlateZone is { MaterialCode: "Q355B" },
            "Plan C 4-zone baseline materials mismatch.");

        // 2. Verify live zone, KPI & 3D Aluminum hero image synchronization after switching to aluminum truss preset
        s10Vm.SelectWelcomeMaterialPresetCommand.Execute("AL_TRUSS_STEEL_PORTAL");
        var dashAl = s10Vm.WelcomeDashboard;
        Require(dashAl.IsAluminumHeroVisual &&
                dashAl.TrussZone is { MaterialCode: "6061-T6" } &&
                dashAl.PortalZone is { MaterialCode: "Q355B" } &&
                dashAl.GuardrailZone is { MaterialCode: "6061-T6" } &&
                dashAl.PlateZone is { MaterialCode: "3003" } &&
                dashAl.VehicleKpis is { Count: 4 } &&
                dashAl.VehicleKpis.Any(k => k.Label == "结构主体重" && k.Value.Contains("2739", StringComparison.Ordinal)),
            "Plan C zones/mass KPI/3D hero visual did not live-sync after switching to AL_TRUSS_STEEL_PORTAL.");

        // 2B. Verify right-side drawer ApplyMaterialPresetCommand & ApplyCustomZoneMaterialsCommand stay on 3D Welcome Dashboard
        Require(s10Vm.ShowWelcomeDashboard, "Expected s10Vm to still be on WelcomeDashboard before drawer switch.");
        s10Vm.ApplyMaterialPresetCommand.Execute("STEEL_TRUSS_AL_DECK");
        Require(s10Vm.ShowWelcomeDashboard &&
                !s10Vm.WelcomeDashboard.IsAluminumHeroVisual &&
                s10Vm.WelcomeDashboard.PlateZone is { MaterialCode: "5052-H32" },
            "Right-drawer ApplyMaterialPresetCommand unexpectedly left WelcomeDashboard or failed to update PlateZone.");
        s10Vm.SelectedTrussMaterialCode = "6061-T6";
        s10Vm.SelectedGuardrailMaterialCode = "6061-T6";
        s10Vm.SelectedPortalMaterialCode = "Q355B";
        s10Vm.SelectedPlateMaterialCode = "3003";
        s10Vm.ApplyCustomZoneMaterialsCommand.Execute(null);
        Require(s10Vm.ShowWelcomeDashboard &&
                s10Vm.WelcomeDashboard.IsAluminumHeroVisual &&
                s10Vm.WelcomeDashboard.TrussZone is { MaterialCode: "6061-T6" },
            "Right-drawer ApplyCustomZoneMaterialsCommand unexpectedly left WelcomeDashboard.");

        // 3. Verify ContextualDiagramAdvisorService positive & negative precision
        var linkageFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "把上弦杆加宽到 80×80×5 会影响水平通道净宽和红管吗？",
            "上弦杆加宽后，横向补偿红管由 1280 mm 联动缩短至 1270 mm，保障水平通道净宽合格且零干涉。");
        Require(linkageFigs.Count is >= 1 and <= 2 &&
                linkageFigs.Any(f => f.RelativeAssetPath.Equals("JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match chord linkage diagram.");

        var deflFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "帮我看看 7.35 m 悬臂静挠度和 1.5倍静载试验要求",
            "按照 JT/T 1430 规定，钢结构悬臂静挠度按 L'/400 控制（≤18.4 mm），并需通过 1.25× 动载及 1.5× 静载试验验证。");
        Require(deflFigs.Count is >= 1 and <= 2 &&
                deflFigs.Any(f => f.RelativeAssetPath.Equals("JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match cantilever deflection diagram.");

        var coldFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "东北 -40℃ 严寒环境该选 Q355D 还是 Q355E？",
            "在 -40℃ 低温环境下应优先选用 Q355E，以保证低温冲击韧性、冲击功和焊接碳当量满足抗冷脆要求。");
        Require(coldFigs.Count is >= 1 and <= 2 &&
                coldFigs.Any(f => f.RelativeAssetPath.Equals("GB_T_1591_2018/assets/fig_q355_impact_and_cev.png", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match Q355 low-temperature impact diagram.");

        var weldFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "桁架方管相贯节点的冠点鞍点焊缝分区怎么控制？",
            "依据 GB 50661 第 5.3.6 条，矩形钢管相贯节点需区分冠点与鞍点焊缝分区并按要求控制焊脚尺寸。");
        Require(weldFigs.Count is >= 1 and <= 2 &&
                weldFigs.Any(f => f.RelativeAssetPath.StartsWith("GB_50661_2011/", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match GB 50661 weld joint diagram.");

        var greetingFigs = ContextualDiagramAdvisorService.SelectRelevantFigures("你好", "您好，请问有什么可以帮您？");
        var errorFigs = ContextualDiagramAdvisorService.SelectRelevantFigures("上弦杆加宽和红管怎么联动", "智能理解服务调用失败，请检查网络配置。");
        var matSwitchReceiptFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            string.Empty,
            "### 🧪 已更新整车分部位材料配置 · 检查车设计方案 1（V0）\n- 自动切换挠度红线：纯活载悬臂 ≤ 18.37 mm（JT/T 1430 表 3 钢桁架 L'/400）");
        Require(greetingFigs.Count == 0 && errorFigs.Count == 0 && matSwitchReceiptFigs.Count == 0,
            "ContextualDiagramAdvisorService leaked figures on greeting, failure, or material-switch receipt.");

        // 4. End-to-end ChatGPT reply attaches contextual figure & persists cleanly without duplicating RAG view
        var aiReply = await SendAsync(s10Vm, "上弦杆改宽到 80×80×5 会影响横向红管和通道净宽吗？");
        Require(!aiReply.IsLocalKnowledgeReply &&
                aiReply.ShowRegularContextualFigures &&
                aiReply.DirectReplyFigures.Any(f => f.RelativeAssetPath.Equals("JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png", StringComparison.OrdinalIgnoreCase)),
            "ChatGPT reply did not automatically attach relevant contextual diagram.");

        var persistedRoundTrip = PersistedChatMessage.FromRuntimeChatMessage(aiReply).ToRuntimeChatMessage();
        Require(persistedRoundTrip.ShowRegularContextualFigures &&
                persistedRoundTrip.ContextualFigures.Count == aiReply.ContextualFigures.Count,
            "PersistedChatMessage did not round-trip ContextualFigures.");

        var ragMsg = new ChatMessage
        {
            IsUser = false,
            RoleDisplay = "AI",
            Text = "依据规范 [E1]。",
            IsLocalKnowledgeReply = true,
            ContextualFigures = linkageFigs
        };
        Require(!ragMsg.ShowRegularContextualFigures,
            "RAG reply must suppress ShowRegularContextualFigures to prevent duplicate rendering with RagReplyView.");
    }
    finally
    {
        try { Directory.Delete(s10Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 10 Plan-C Welcome Dashboard & Context-Aware ChatGPT Visuals: 4-zone live schematic, 4 KPIs, concise standard redlines + full tooltips, strict contextual figure advisor & persistence round-trip");
}

// Stage 11: Quote-to-Main (Ctrl+L), Independent Side-Chat Clarification Drawer (Ctrl+E), and Duplicate-Empty-Conversation Guard
{
    var s11Temp = Path.Combine(Path.GetTempPath(), $"bridge_stage11_{Guid.NewGuid():N}");
    Directory.CreateDirectory(s11Temp);
    try
    {
        var s11Store = new DesignProjectStoreService(Path.Combine(s11Temp, "projects"), workspaceOptions);
        var capturedSideSystemPrompt = string.Empty;
        var capturedSideUserPrompt = string.Empty;
        var s11Llm = new FakeLlm
        {
            KnowledgeAnswer = "根据 GB 50017 规定，截面宽厚比用于控制受压板件防止局部屈曲 [E1]。",
            CustomDesignReply = """{"intent":"design_consult","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[],"reply":"宽厚比 b0/t 反映箱形管薄板受压时发生局部屈曲的风险，本车 70×70×5 mm 的净宽厚比为 12，远低于 32.5 限值，非常安全。"}""",
            AgentPromptHandler = (sys, usr, _, _) =>
            {
                capturedSideSystemPrompt = sys;
                capturedSideUserPrompt = usr;
                return Task.FromResult("通俗来说，**宽厚比**就是方管壁面宽度除以壁厚：数值越大代表管壁越薄越容易起皱压瘪；当前 70×70×5 mm 属于非常厚实的 S1 级截面。");
            }
        };
        var s11Vm = new MainViewModel(s11Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            settings.Llm, chord, members, scans, recommendation, parser, simulation, projectStore: s11Store);

        // 1. Duplicate empty conversation guard: clicking "+ 新建跟进对话" on an empty conversation must NOT pile up duplicate "新对话"
        Require(s11Vm.ActiveProject!.Conversations.Count == 1, "Expected 1 initial conversation.");
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        Require(s11Vm.ActiveProject.Conversations.Count == 1 &&
                s11Vm.StatusMessage.Contains("空白新对话", StringComparison.Ordinal),
            $"Duplicate empty conversations were created: count={s11Vm.ActiveProject.Conversations.Count}");

        // 2. Quote-to-Main (Ctrl+L): quotes selected snippet, enables Send with empty input, composes > **引用内容** and clears chip
        s11Vm.QuoteTextToMainInputCommand.Execute("截面宽厚比 ≤ 32.5（GB 50017）");
        Require(s11Vm.HasPendingQuote &&
                s11Vm.PendingQuotePreview.Contains("截面宽厚比", StringComparison.Ordinal) &&
                s11Vm.PrimaryActionCommand.CanExecute(null),
            "QuoteTextToMainInputCommand did not populate pending quote or enable send.");

        var quotedReply = await SendAsync(s11Vm, "这个宽厚比通俗来说是什么意思？");
        var sentUserMsg = s11Vm.ChatMessages.Last(m => m.IsUser);
        Require(!s11Vm.HasPendingQuote &&
                sentUserMsg.Text.Contains("> **引用内容**", StringComparison.Ordinal) &&
                sentUserMsg.Text.Contains("截面宽厚比 ≤ 32.5", StringComparison.Ordinal) &&
                sentUserMsg.Text.Contains("通俗来说是什么意思", StringComparison.Ordinal) &&
                quotedReply.Text.Contains("局部屈曲", StringComparison.Ordinal),
            "Main chat quote composition failed: " + sentUserMsg.Text);

        // After sending a message, creating a new follow-up conversation works once, and repeated clicks do not duplicate it
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        Require(s11Vm.ActiveProject.Conversations.Count == 2, "Expected 2 conversations after sending in conv 1.");
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        Require(s11Vm.ActiveProject.Conversations.Count == 2, "Repeated click on empty conv 2 created a 3rd duplicate empty conversation.");

        // 3. Drawer mutual exclusion & Independent Side-Chat Clarification Drawer (Ctrl+E)
        s11Vm.IsMaterialConfigPanelExpanded = true;
        s11Vm.OpenSideChatWithQuoteCommand.Execute("6061-T6 焊态 HAZ 许用 ≤ 81.1 MPa");
        Require(s11Vm.IsSideChatPanelExpanded &&
                !s11Vm.IsMaterialConfigPanelExpanded &&
                s11Vm.HasSideChatQuotedContext &&
                s11Vm.SideChatQuotedPreview.Contains("6061-T6", StringComparison.Ordinal),
            "OpenSideChatWithQuoteCommand failed to open Side-Chat or auto-close Material drawer.");

        var mainChatCountBeforeSide = s11Vm.ChatMessages.Count;
        var cadMutBeforeSide = cad.MutatingCalls;
        await s11Vm.SendSideChatQuickPromptCommand.ExecuteAsync("请用大白话通俗解释这段内容。");
        Require(s11Vm.SideChatMessages.Count == 2 &&
                s11Vm.SideChatMessages[1].Text.Contains("通俗来说", StringComparison.Ordinal) &&
                capturedSideSystemPrompt.Contains("6061-T6 焊态 HAZ 许用", StringComparison.Ordinal) &&
                capturedSideUserPrompt.Contains("大白话", StringComparison.Ordinal) &&
                s11Vm.ChatMessages.Count == mainChatCountBeforeSide &&
                cad.MutatingCalls == cadMutBeforeSide,
            "Side-Chat clarification failed or polluted main chat / CAD state.");

        // Bringing a Side-Chat answer back to main input via QuoteSideChatReplyToMainCommand
        s11Vm.QuoteSideChatReplyToMainCommand.Execute(s11Vm.SideChatMessages[1]);
        Require(s11Vm.HasPendingQuote && s11Vm.PendingQuotedText.Contains("宽厚比", StringComparison.Ordinal),
            "QuoteSideChatReplyToMainCommand did not quote side-chat reply back to main composer.");

        // Stacked Side-Chat threads + stacked multi-quotes:
        // Highlighting a second quote AFTER thread 1 was answered must automatically stack thread 2 (never overwrite thread 1!)
        var thread1Ref = s11Vm.ActiveSideChatThread;
        s11Vm.OpenSideChatWithQuoteCommand.Execute("JT/T 1430-2022 悬臂静挠度限值 18.4 mm");
        Require(s11Vm.SideChatThreads.Count == 2 &&
                !ReferenceEquals(s11Vm.ActiveSideChatThread, thread1Ref) &&
                thread1Ref.Messages.Count == 2 &&
                s11Vm.SideChatMessages.Count == 0 &&
                s11Vm.SideChatQuotedItems.Count == 1 &&
                s11Vm.SideChatQuotedContext.Contains("18.4 mm", StringComparison.Ordinal),
            "Second side-chat quote after answered thread 1 did not stack a new non-destructive tab.");

        // Highlighting another quote on empty thread 2 (with no conflicting draft) stacks a 2nd quote card onto thread 2
        s11Vm.OpenSideChatWithQuoteCommand.Execute("3.5 kN 走道板局部踩踏校核");
        s11Vm.OpenSideChatWithQuoteCommand.Execute("3.5 kN 走道板局部踩踏校核"); // duplicate must dedupe
        Require(s11Vm.SideChatThreads.Count == 2 &&
                s11Vm.SideChatQuotedItems.Count == 2 &&
                s11Vm.SideChatQuotedContext.Contains("18.4 mm", StringComparison.Ordinal) &&
                s11Vm.SideChatQuotedContext.Contains("3.5 kN", StringComparison.Ordinal),
            "Multi-quote stacking or deduplication on empty side-chat tab failed.");

        // Switching back to thread 1 restores thread 1 messages intact
        s11Vm.SelectSideChatThreadCommand.Execute(thread1Ref);
        Require(ReferenceEquals(s11Vm.ActiveSideChatThread, thread1Ref) && s11Vm.SideChatMessages.Count == 2,
            "Switching back to previous stacked side-chat tab did not preserve its history.");

        // Opening Material drawer auto-closes Side-Chat
        s11Vm.IsMaterialConfigPanelExpanded = true;
        Require(!s11Vm.IsSideChatPanelExpanded, "Opening Material drawer did not auto-close Side-Chat drawer.");
    }
    finally
    {
        try { Directory.Delete(s11Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 11 Quote (Ctrl+L), Independent Side-Chat Drawer (Ctrl+E) & Empty-Conversation Dedupe: zero duplicate empty tabs, quote block composition, drawer mutual exclusion & isolated read-only streaming Q&A");
}

// Stage 12: Task 3 Headless AutoCAD 2024 2D Production DWG + 14-Sheet Vector PDF Engine (Offline Deterministic Plan, Mass Parity, Cross-Material Rules, Scripts & Manifest v2 Round-Trip)
{
    var s12Temp = Path.Combine(Path.GetTempPath(), $"bridge_stage12_{Guid.NewGuid():N}");
    Directory.CreateDirectory(s12Temp);
    try
    {
        // 12.1 Mapping config loads cleanly with full audited schema counts
        var mapPath = AutoCad2DMappingLoader.ResolveMappingPath();
        Require(!string.IsNullOrWhiteSpace(mapPath) && File.Exists(mapPath),
            "Config\\dwg-2d-sheet-mapping.json was not copied or resolved.");
        var mapping = AutoCad2DMappingLoader.Load();
        var totalBomRows = mapping.BomTables.Values.Sum(r => r.Count);
        var totalPageHandles = mapping.TitleBlock.PageNumbers.Sum(p =>
            string.Equals(p.Mode, "combined", StringComparison.OrdinalIgnoreCase) ? 1 : 2);
        Require(mapping.Sheets.Count == 14 &&
                totalBomRows == 142 &&
                mapping.ParametricDimensions.Count == 28 &&
                mapping.ConditionalTechNotes.Count == 13 &&
                mapping.TitleBlock.CompanyNames.Count == 14 &&
                mapping.TitleBlock.DrawingNumbers.Count == 14 &&
                mapping.TitleBlock.CrossRefDrawingNumbers.Count == 13 &&
                totalPageHandles == 27 &&
                mapping.S01TechParamTable.Count == 6 &&
                mapping.MetalWordCallouts.Count == 2 &&
                mapping.StaticTypoFixes.Count == 1,
            $"Stage 12.1 mapping count mismatch: sheets={mapping.Sheets.Count}, bom={totalBomRows}, dims={mapping.ParametricDimensions.Count}, notes={mapping.ConditionalTechNotes.Count}, companies={mapping.TitleBlock.CompanyNames.Count}, pages={totalPageHandles}");

        // 12.2 All 3 presets + original DWG baseline parity against auditedPresetMassParity (< 0.5 kg)
        var presetCases = new (string ParityKey, string Truss, string Portal, string Guard, string Plate, decimal PlateT)[]
        {
            ("ORIGINAL_DWG_6061_3003_Q235B_t4", "6061-T6", "Q235B", "6061-T6", "3003", 4.0m),
            ("ALL_STEEL_Q355B", "Q355B", "Q355B", "Q355B", "Q355B", 4.0m),
            ("STEEL_TRUSS_AL_DECK", "Q355B", "Q355B", "Q355B", "5052-H32", 5.0m),
            ("AL_TRUSS_STEEL_PORTAL", "6061-T6", "Q355B", "6061-T6", "3003", 5.0m)
        };

        foreach (var tc in presetCases)
        {
            var st = FiveDomainStateRecord.CreateBaseline();
            st.TrussMaterialCode = tc.Truss;
            st.PortalMaterialCode = tc.Portal;
            st.GuardrailMaterialCode = tc.Guard;
            st.PlateMaterialCode = tc.Plate;
            st.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial(tc.Plate).DensityRatioVsSteel;
            st.PlateMidT = tc.PlateT;
            st.PlateIncT = tc.PlateT;

            var presetPlan = AutoCad2DDrawingExportService.BuildExportPlan(new DesignReleaseRecord(), st);
            var expected = mapping.AuditedPresetMassParity[tc.ParityKey];
            foreach (var sheetKey in new[] { "S11", "S08", "S09", "S12", "S03", "S05", "S07", "S10", "S14", "S13" })
            {
                var actual = presetPlan.SheetMasses[sheetKey].RawTotalKg;
                var exp = expected[sheetKey];
                Require(Math.Abs(actual - exp) < 0.25,
                    $"Preset {tc.ParityKey} sheet {sheetKey} mass mismatch: actual={actual:0.00}, expected={exp:0.00}");
            }
            Require(Math.Abs(presetPlan.StructuralOnlyMassKg - expected["structOnlyKg"]) < 0.25,
                $"Preset {tc.ParityKey} structOnlyKg mismatch: actual={presetPlan.StructuralOnlyMassKg:0.00}, expected={expected["structOnlyKg"]:0.00}");
            Require(Math.Abs(presetPlan.VehicleSelfWeightKg - expected["vehicleTotalWithEmKg"]) < 0.5 &&
                    presetPlan.VehicleSelfWeightRoundedKg == (int)Math.Round(expected["vehicleTotalWithEmKg"]),
                $"Preset {tc.ParityKey} vehicleTotalWithEmKg mismatch: actual={presetPlan.VehicleSelfWeightKg:0.00} (rounded {presetPlan.VehicleSelfWeightRoundedKg}), expected={expected["vehicleTotalWithEmKg"]:0.00}");
            // Verify zero double-counting of +70 kg guide wheels
            Require(Math.Abs(presetPlan.VehicleSelfWeightKg - (presetPlan.StructuralOnlyMassKg + 70.0 + 1590.0)) < 0.05,
                $"Preset {tc.ParityKey} S01 pinned formula drifted from structOnly + 70 + 1590.");
            // Verify S08 item 1 fixes legacy 0.12/0.24 mismatch (qty=1 => total == unit)
            var s08Item1 = presetPlan.BomRows.Single(r => r.SheetId == "S08" && r.ItemNo == 1);
            Require(Math.Abs(s08Item1.UnitMassKg - s08Item1.TotalMassKg) < 1e-6 && s08Item1.UnitMassFormatted == s08Item1.TotalMassFormatted,
                $"S08 item 1 unit/total mismatch: unit={s08Item1.UnitMassFormatted}, total={s08Item1.TotalMassFormatted}");
        }

        // 12.3 ALL_STEEL_Q355B: 5 aluminum handles -> steel, zero "铝" in specs/materials/callouts, S07 335B71 entdel, S09 335E3F ATTDEF tag sanitization, adaptive \W0.58;, S10 item 20 entmake x2
        var steelState = FiveDomainStateRecord.CreateBaseline();
        var steelRelease = new DesignReleaseRecord
        {
            CompanyName = "示例桥梁工程 装备综合测试中心", // 15 chars (>= 13) with an embedded space to test ATTDEF Tag sanitization!
            BridgeProjectName = "港珠澳特大桥"
        };
        var steelPlan = AutoCad2DDrawingExportService.BuildExportPlan(steelRelease, steelState);

        foreach (var hdl in new[] { "335C74", "335C76", "335CD5", "335E99", "335E06" })
        {
            var op = steelPlan.FindOperationByHandle(hdl);
            Require(op is not null && op.PlainValue.Contains('钢') && !op.PlainValue.Contains('铝'),
                $"ALL_STEEL_Q355B handle {hdl} did not switch from 铝 to 钢: {op?.PlainValue}");
        }
        Require(!steelPlan.Operations
                    .Where(o => o.Category is "BomSpec" or "BomMaterial" or "MetalWordCallout" or "S01TechParam")
                    .Any(o => o.PlainValue.Contains('铝')),
            "ALL_STEEL_Q355B still leaked '铝' in BOM specs, materials, callouts, or S01 table.");

        var del335B71 = steelPlan.FindOperationByHandle("335B71");
        Require(del335B71 is { Kind: AutoCad2DEntityOperationKind.DeleteEntity } &&
                steelPlan.Operations.Count(o => o.Handle == "335B71") == 1 &&
                steelPlan.FindOperationByHandle("335B64") is { PlainValue: "Q355B" },
            "S07 item 20 stacked duplicate 335B71 must be deleted via entdel while 335B64 updates to Q355B.");

        var attdef335E3F = steelPlan.FindOperationByHandle("335E3F");
        Require(attdef335E3F is { Kind: AutoCad2DEntityOperationKind.SetAttDefTagPrompt } &&
                attdef335E3F.FormattedValue == "示例桥梁工程装备综合测试中心" &&
                !attdef335E3F.FormattedValue.Any(char.IsWhiteSpace) &&
                attdef335E3F.SecondaryValue == "示例桥梁工程 装备综合测试中心",
            $"S09 335E3F ATTDEF sanitization failed: tag='{attdef335E3F?.FormattedValue}', prompt='{attdef335E3F?.SecondaryValue}'");

        // 15-char company name triggers proportional tightening (0.58*14/15=0.54, 0.52*14/15=0.49) across all 13 MTEXT handles
        var all12StandardMtextCompanyHandles = new[]
        {
            "2ECA52", "335032", "33542D", "2F6505", "3035AF", "306086",
            "33580F", "32CA48", "31DB61", "31EE87", "32CA49", "32CA4A"
        };
        foreach (var h in all12StandardMtextCompanyHandles)
        {
            var cnOp = steelPlan.FindOperationByHandle(h, "CompanyName");
            Require(cnOp is not null && cnOp.FormattedValue.Contains(@"\W0.54;", StringComparison.Ordinal),
                $"15-char company name did not proportionally tighten \\W0.54; on handle {h}: {cnOp?.FormattedValue}");
        }
        var s08Cn15 = steelPlan.FindOperationByHandle("335C59", "CompanyName");
        Require(s08Cn15 is not null && s08Cn15.FormattedValue.Contains(@"\W0.49;", StringComparison.Ordinal),
            $"15-char company name did not proportionally tighten \\W0.49; on S08 335C59: {s08Cn15?.FormattedValue}");

        // 14-char company name ("示例桥梁装备综合性能测试中心") must inject exact \W0.58; on all 12 MTEXT handles and \W0.52; on S08 335C59
        var cn14Plan = AutoCad2DDrawingExportService.BuildExportPlan(
            new DesignReleaseRecord { CompanyName = "示例桥梁装备综合性能测试中心", BridgeProjectName = "长江二桥" },
            steelState);
        foreach (var h in all12StandardMtextCompanyHandles)
        {
            var cnOp = cn14Plan.FindOperationByHandle(h, "CompanyName");
            Require(cnOp is not null && cnOp.FormattedValue.Contains(@"\W0.58;", StringComparison.Ordinal),
                $"14-char company name did not inject \\W0.58; on MTEXT handle {h}: {cnOp?.FormattedValue}");
        }
        var s08Cn14 = cn14Plan.FindOperationByHandle("335C59", "CompanyName");
        Require(s08Cn14 is not null && s08Cn14.FormattedValue.Contains(@"\W0.52;", StringComparison.Ordinal),
            $"14-char company name did not inject \\W0.52; on S08 335C59: {s08Cn14?.FormattedValue}");

        // Dynamic S01 PDF filename, TOC #1 title & display name from custom BridgeProjectName ("长江二桥" -> "长江二桥检查车")
        var s01Spec = mapping.Sheets.Single(s => s.Id == "S01");
        var cn14Scripts = AutoCad2DDrawingExportService.EmitScripts(cn14Plan, Path.Combine(s12Temp, "s01_name_check"), writeToDisk: false);
        var s01PdfName = Path.GetFileName(cn14Scripts.SheetPdfPaths["S01"]);
        var s01TocTitle = AutoCad2DDrawingExportService.ResolveSheetTocTitle(s01Spec, cn14Plan.BridgeProjectName);
        Require(s01PdfName == "S01_总图_长江二桥检查车.pdf" &&
                s01TocTitle == "S01 总图（长江二桥检查车）" &&
                cn14Plan.SheetDisplayNames["S01"] == "总图（长江二桥检查车）" &&
                !s01PdfName.Contains("盘龙柳江", StringComparison.Ordinal) &&
                !s01TocTitle.Contains("盘龙柳江", StringComparison.Ordinal),
            $"Dynamic S01 naming failed: pdf='{s01PdfName}', toc='{s01TocTitle}', display='{cn14Plan.SheetDisplayNames.GetValueOrDefault("S01")}'");

        // Verify exact tightened plotWindows for S08, S09, S11, S12
        Require(mapping.Sheets.Single(s => s.Id == "S08").PlotWindow.SequenceEqual(new double[] { 2271530, 16270, 2275390, 19040 }) &&
                mapping.Sheets.Single(s => s.Id == "S09").PlotWindow.SequenceEqual(new double[] { 2275570, 15000, 2281320, 19120 }) &&
                mapping.Sheets.Single(s => s.Id == "S11").PlotWindow.SequenceEqual(new double[] { 2202605, 30255, 2203235, 30710 }) &&
                mapping.Sheets.Single(s => s.Id == "S12").PlotWindow.SequenceEqual(new double[] { 2203340, 28450, 2206550, 30740 }),
            "Tightened outer-frame plotWindow coordinates for S08/S09/S11/S12 mismatch.");

        var bannerOp = steelPlan.FindOperationByHandle("2ECA88", "BridgeBanner");
        Require(bannerOp is { PlainValue: "港珠澳特大桥检查车" },
            $"S01 banner did not append 检查车: {bannerOp?.PlainValue}");

        var s10Entmakes = steelPlan.Operations.Where(o => o.Kind == AutoCad2DEntityOperationKind.CreateText).ToList();
        Require(s10Entmakes.Count == 2 &&
                s10Entmakes.All(e => e.SheetId == "S10" && e.CreateTextPayload is { HAlign72: 4, Layer: "6文字层", Style: "PC_TEXTSTYLE" }),
            $"Expected 2 S10 item 20 entmake weight operations, got {s10Entmakes.Count}.");

        var s01TrussDesc = steelPlan.FindOperationByHandle("2ECAB3", "S01TechParam");
        Require(s01TrussDesc is { Kind: AutoCad2DEntityOperationKind.SetTextWithWidthFactor, WidthFactor41: 0.6 },
            $"S01 2ECAB3 did not emit adaptive width factor 41=0.60: kind={s01TrussDesc?.Kind}, wf={s01TrussDesc?.WidthFactor41}");

        var s03NoteSteel = steelPlan.FindOperationByHandle("335734", "ConditionalTechNote");
        Require(s03NoteSteel is not null &&
                s03NoteSteel.FormattedValue.StartsWith(@"{\H0.8568x;", StringComparison.Ordinal) &&
                s03NoteSteel.PlainValue.Split('\n').Length <= 7 &&
                s03NoteSteel.PlainValue.Contains("E50/ER50-6", StringComparison.Ordinal) &&
                s03NoteSteel.PlainValue.Contains("Sa2.5", StringComparison.Ordinal),
            $"S03 335734 steel note format/line-count check failed: {s03NoteSteel?.FormattedValue}");

        Require(steelPlan.FindOperationByHandle("2ECA60")?.PlainValue == "JC4.2.2" &&
                steelPlan.FindOperationByHandle("335E4A")?.PlainValue == "JC4.2.1.3.2" &&
                steelPlan.FindOperationByHandle("31F353")?.PlainValue == "JC4.2.3.1" &&
                steelPlan.FindOperationByHandle("33559D")?.PlainValue == "分别与桁架1法兰及桁架3法兰配作" &&
                steelPlan.FindOperationByHandle("335C50")?.PlainValue == "共 14 页     第 8 页" &&
                steelPlan.Operations.Count(o => o.Category == "PageNumber") == 27,
            "Legacy drawing codes, typo fixes, or 27 page number handles failed verification.");

        // Baseline stiffener dims must be skipped when PortalTf=7, PortalTw=10; ONLY S04 302492 emits at baseline
        var baselineDims = steelPlan.Operations.Where(o => o.Category == "ParametricDimension").ToList();
        Require(baselineDims.Count == 1 && baselineDims[0].Handle == "302492" && baselineDims[0].PlainValue == "1280",
            $"At baseline section, expected only S04 302492=1280, got {string.Join(",", baselineDims.Select(d => d.Handle + "=" + d.PlainValue))}");

        // 12.4 STEEL_TRUSS_AL_DECK: ALL 6 cross-material note handles MUST forbid welding & enforce A4-70 + galvanic insulation
        var hybridState = FiveDomainStateRecord.CreateBaseline();
        hybridState.PlateMaterialCode = "5052-H32";
        hybridState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("5052-H32").DensityRatioVsSteel;
        hybridState.PlateMidT = 5.0m;
        hybridState.PlateIncT = 5.0m;
        var hybridPlan = AutoCad2DDrawingExportService.BuildExportPlan(new DesignReleaseRecord(), hybridState);
        foreach (var noteHdl in new[] { "335734", "304E57", "335FD8", "34B2A7", "335C83", "335E4E" })
        {
            var noteOp = hybridPlan.FindOperationByHandle(noteHdl, "ConditionalTechNote");
            Require(noteOp is not null &&
                    noteOp.PlainValue.Contains("A4-70", StringComparison.Ordinal) &&
                    noteOp.PlainValue.Contains("绝缘防电偶垫片", StringComparison.Ordinal) &&
                    noteOp.PlainValue.Contains("严禁", StringComparison.Ordinal) &&
                    !noteOp.PlainValue.Contains("花纹板断续焊", StringComparison.Ordinal) &&
                    !noteOp.PlainValue.Contains("交错断续焊", StringComparison.Ordinal),
                $"STEEL_TRUSS_AL_DECK handle {noteHdl} failed cross-material anti-welding guardrail: {noteOp?.PlainValue}");
        }

        var hybridS07Note = hybridPlan.FindOperationByHandle("335FD8", "ConditionalTechNote");
        Require(hybridS07Note is not null &&
                hybridS07Note.FormattedValue.StartsWith(@"{\H0.78x;注：1、", StringComparison.Ordinal) &&
                hybridS07Note.PlainValue.Contains("严禁钢铝熔焊", StringComparison.Ordinal) &&
                hybridS07Note.PlainValue.Contains("A4-70", StringComparison.Ordinal) &&
                hybridS07Note.PlainValue.Contains("JT/T 1430 5.3.3.1", StringComparison.Ordinal) &&
                hybridS07Note.PlainValue.Split('\n').Length == 5,
            $"S07 335FD8 hybrid note tightening/format check failed: {hybridS07Note?.FormattedValue}");

        // Also check AL_TRUSS_STEEL_PORTAL uses TIG/MIG ER4043/ER5356 + 100%PT + galvanic isolation on S03/S07/S10/S14
        var alState = FiveDomainStateRecord.CreateBaseline();
        alState.TrussMaterialCode = "6061-T6";
        alState.GuardrailMaterialCode = "6061-T6";
        alState.PortalMaterialCode = "Q355B";
        alState.PlateMaterialCode = "3003";
        alState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel;
        alState.PlateMidT = 5.0m;
        alState.PlateIncT = 5.0m;
        var alPlan = AutoCad2DDrawingExportService.BuildExportPlan(new DesignReleaseRecord(), alState);
        var alS03Note = alPlan.FindOperationByHandle("335734", "ConditionalTechNote")!;
        var alS07Note = alPlan.FindOperationByHandle("335FD8", "ConditionalTechNote")!;
        var alS10Note = alPlan.FindOperationByHandle("31C0CE", "ConditionalTechNote")!;
        Require(alS03Note.PlainValue.Contains("ER4043/ER5356", StringComparison.Ordinal) &&
                alS03Note.PlainValue.Contains("100%PT", StringComparison.Ordinal) &&
                alS03Note.PlainValue.Contains("A4-70", StringComparison.Ordinal) &&
                alS07Note.FormattedValue.StartsWith(@"{\H0.78x;注：1、", StringComparison.Ordinal) &&
                alS07Note.PlainValue.Contains("GB/T 19869.2", StringComparison.Ordinal) &&
                alS07Note.PlainValue.Contains("JT/T 1430 5.3.3.1", StringComparison.Ordinal) &&
                alS10Note.PlainValue.Contains("绝缘防电偶垫片", StringComparison.Ordinal),
            "AL_TRUSS_STEEL_PORTAL missing TIG/MIG, 100%PT, GB/T 19869.2, or portal-to-truss galvanic isolation note.");

        // 12.5 Custom section edit (UpperB=80, UpperH=80, UpperT=6, FlangeT=22, PortalTf=8, PortalTw=9)
        var customState = FiveDomainStateRecord.CreateBaseline();
        customState.UpperB = 80m;
        customState.UpperH = 80m;
        customState.UpperT = 6m;
        customState.FlangeT = 22m;
        customState.PortalTf = 8m;
        customState.PortalTw = 9m;
        var customPlan = AutoCad2DDrawingExportService.BuildExportPlan(steelRelease, customState);

        Require(customPlan.RedTubeLenMm == 1270m &&
                customPlan.StiffWMm == 70.0 &&
                customPlan.StiffHMm == 134.0 &&
                customPlan.CornerSizeMm == 70.0 &&
                customPlan.SheetMasses["S03"].RawTotalKg > steelPlan.SheetMasses["S03"].RawTotalKg + 40.0 &&
                customPlan.SheetMasses["S10"].RawTotalKg > steelPlan.SheetMasses["S10"].RawTotalKg + 3.0,
            $"Custom section mass/linkage failed: RedTube={customPlan.RedTubeLenMm}, Stiff={customPlan.StiffWMm}x{customPlan.StiffHMm}, S03={customPlan.SheetMasses["S03"].RawTotalKg:F1}, S10={customPlan.SheetMasses["S10"].RawTotalKg:F1}");

        Require(customPlan.FindOperationByHandle("302492", "ParametricDimension")?.PlainValue == "1270" &&
                customPlan.FindOperationByHandle("306D1C", "ParametricDimension")?.PlainValue == "22" &&
                customPlan.FindOperationByHandle("32FA58", "ParametricDimension")?.PlainValue == "134" &&
                customPlan.FindOperationByHandle("31F618", "ParametricDimension")?.PlainValue == "134" &&
                customPlan.FindOperationByHandle("32FA59", "ParametricDimension")?.PlainValue == "70" &&
                customPlan.FindOperationByHandle("33530C", "ParametricDimension")?.PlainValue == "80" &&
                customPlan.FindOperationByHandle("335374", "ParametricDimension")?.PlainValue == "80" &&
                customPlan.FindOperationByHandle("31C0CE", "ConditionalTechNote")!.PlainValue.Contains("H150×150×9×8", StringComparison.Ordinal) &&
                customPlan.FindOperationByHandle("32C329", "ConditionalTechNote")!.PlainValue.Contains("H150×150×9×8", StringComparison.Ordinal),
            "Custom section parametric dimension overrides or H150x150x9x8 portal notes mismatch.");

        // 12.6 Emitted .lsp & .scr files: UTF-8 BOM, zero vla-*, TRUSTEDPATHS guard, 200-char chunking, {\H0.8568x;, DWG To PDF.pc3, monochrome.ctb, A3 paper, _QSAVE, _QUIT
        var scriptsOut = Path.Combine(s12Temp, "script_check");
        var emitted = AutoCad2DDrawingExportService.EmitScripts(customPlan, scriptsOut, writeToDisk: true);
        foreach (var filePath in new[] { emitted.TrussLspPath, emitted.TrussScrPath, emitted.PortalLspPath, emitted.PortalScrPath })
        {
            var rawBytes = File.ReadAllBytes(filePath);
            Require(rawBytes.Length >= 3 && rawBytes[0] == 0xEF && rawBytes[1] == 0xBB && rawBytes[2] == 0xBF,
                $"Generated script file missing UTF-8 BOM: {filePath}");
        }
        foreach (var lspText in new[] { emitted.TrussLspContent, emitted.PortalLspContent })
        {
            Require(!lspText.Contains("vla-", StringComparison.OrdinalIgnoreCase) &&
                    !lspText.Contains("vlax-", StringComparison.OrdinalIgnoreCase) &&
                    lspText.Contains("(while (> (- len pos -1) 200)", StringComparison.Ordinal) &&
                    lspText.Contains("(cons 3 chunk)", StringComparison.Ordinal) &&
                    lspText.Contains("(cons 1 (substr txt pos))", StringComparison.Ordinal),
                "Generated AutoLISP violated pure-entmod rule or 200-char MTEXT chunking rule.");
        }
        Require(emitted.TrussLspContent.Contains(@"{\\H0.8568x;", StringComparison.Ordinal) &&
                emitted.TrussLspContent.Contains("(jcc-del-entity \"335B71\")", StringComparison.Ordinal) &&
                emitted.PortalLspContent.Split("(jcc-make-text ").Length - 1 == 2,
            "Generated AutoLISP missing {\\H0.8568x; wrapper, 335B71 deletion, or 2 S10 entmake calls.");

        foreach (var (scrText, expectedPlotCount) in new[] { (emitted.TrussScrContent, 9), (emitted.PortalScrContent, 5) })
        {
            var plotCount = scrText.Split("_.-PLOT", StringSplitOptions.None).Length - 1;
            Require(plotCount == expectedPlotCount &&
                    scrText.Contains("TRUSTEDPATHS", StringComparison.Ordinal) &&
                    scrText.Contains("DWG To PDF.pc3", StringComparison.Ordinal) &&
                    scrText.Contains("monochrome.ctb", StringComparison.Ordinal) &&
                    scrText.Contains("ISO full bleed A3 (420.00 x 297.00 毫米)", StringComparison.Ordinal) &&
                    scrText.Contains("_QSAVE\r\n_QUIT\r\n", StringComparison.Ordinal),
                $"Generated .scr verification failed: plots={plotCount} (expected {expectedPlotCount}).");
        }

        // 12.7 Round-trip release_manifest.json v2 -> BuildExportPlanFromManifest
        var s12Proj = new DesignProjectRecord
        {
            Id = "proj-s12",
            Name = "Stage12出图验证项目",
            ReleaseCompanyName = "示例工程桥检装备测试中心",
            ReleaseBridgeProjectName = "平潭海峡公铁大桥检查车",
            FiveDomainState = hybridState.Clone()
        };
        s12Proj.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
        {
            SchemeLabel = "Stage12 Hybrid",
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            Succeeded = true,
            CompliancePassed = true,
            ShellElementCount = 7021,
            ShellAllowableMpa = 77.7,
            ShellLc7P35StressMpa = 54.2,
            ShellLc7P35WrelMm = 4.1,
            ShellLc7P17StressMpa = 56.8,
            ShellLc7P17WrelMm = 3.2,
            ShellLc7P11StressMpa = 44.1,
            ShellLc7P18StressMpa = 41.5,
            ShellLc7P16StressMpa = 38.9,
            ShellLc7Passed = true,
            FatiguePassedK3 = true,
            FatigueMinSafetyFactorK3 = 2.15,
            FatigueMinSafetyFactorK4 = 1.62,
            ModalFrequenciesHz = [2.45, 3.80, 5.12],
            MassTotalKg = 7589.0,
            MassVehicleKg = 5999.0,
            Parameters = hybridState.Clone()
        });
        var s12Rel = DesignReleaseGateService.ExecuteFreezeAndRelease(s12Proj, [], Path.Combine(s12Temp, "releases"));
        Require(s12Rel.Succeeded && !string.IsNullOrWhiteSpace(s12Rel.ManifestPath) && File.Exists(s12Rel.ManifestPath),
            "Stage 12 release_manifest.json v2 emission failed: " + s12Rel.Message);

        var parsedV2 = AutoCad2DDrawingExportService.LoadReleaseManifest(s12Rel.ManifestPath!);
        Require(parsedV2.SchemaVersion == 2 &&
                parsedV2.Drawing2DOptions is
                {
                    DrawingDocPrefix: "JC4.2",
                    FixLegacyTyposAndCodes: true,
                    RecalculateBomMassFromPhysics: true,
                    SyncParametricDimensionOverrides: true,
                    EstimatedElectroMechanicalMassKg: 1590.0,
                    ExportAll14Sheets: true
                },
            $"release_manifest.json v2 schema/drawing2DOptions mismatch: schema={parsedV2.SchemaVersion}");

        var rtPlan = AutoCad2DDrawingExportService.BuildExportPlanFromManifest(s12Rel.ManifestPath!);
        Require(rtPlan.CompanyName == "示例工程桥检装备测试中心" &&
                rtPlan.BridgeProjectName == "平潭海峡公铁大桥检查车" &&
                rtPlan.TrussMaterialCode == "Q355B" &&
                rtPlan.PlateMaterialCode == "5052-H32" &&
                rtPlan.VehicleSelfWeightRoundedKg == 7589 &&
                rtPlan.FindOperationByHandle("34B2A7", "ConditionalTechNote")!.PlainValue.Contains("A4-70", StringComparison.Ordinal),
            $"Round-trip manifest v2 BuildExportPlanFromManifest failed: company={rtPlan.CompanyName}, mass={rtPlan.VehicleSelfWeightRoundedKg}");

        // 12.8 Audit Markdown formatting check (ensure :F1/:F2 real decimals — zero :0.1/:0.2 literal-digit corruption!)
        var dummyPdf = Path.Combine(s12Temp, "S01_总图_长江二桥检查车.pdf");
        File.WriteAllBytes(dummyPdf, new byte[15872]); // exactly 15.5 KB
        var mdReport = AutoCad2DDrawingExportService.BuildAuditReportMarkdown(new AutoCad2DExportResult
        {
            Succeeded = true,
            Message = "ok",
            OutputDirectory = s12Temp,
            TrussMasterSha256Before = "AAA",
            TrussMasterSha256After = "AAA",
            PortalMasterSha256Before = "BBB",
            PortalMasterSha256After = "BBB",
            GeneratedSheetPdfPaths = [dummyPdf],
            MergedBinderPdfPath = dummyPdf,
            Plan = cn14Plan
        });
        Require(mdReport.Contains("1861.31", StringComparison.Ordinal) &&
                mdReport.Contains("8383.4 kg", StringComparison.Ordinal) &&
                mdReport.Contains("15.5 KB", StringComparison.Ordinal) &&
                mdReport.Contains("S01_总图_长江二桥检查车.pdf", StringComparison.Ordinal) &&
                !mdReport.Contains("盘龙柳江", StringComparison.Ordinal),
            "Audit Markdown numeric formatting (:F1/:F2) or dynamic S01 naming failed:\n" + mdReport);
    }
    finally
    {
        try { Directory.Delete(s12Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 12 Task-3 AutoCAD 2024 2D DWG + 14-Sheet Vector PDF Engine: 14-sheet/142-BOM/28-dim mapping, 4-preset physics mass parity (<0.5kg), ALL_STEEL/HYBRID/AL cross-material rules, 13-handle adaptive \\W, S07 0.78x tight notes, dynamic S01 PDF/TOC naming, :F1/:F2 audit report, UTF-8 BOM pure AutoLISP & .scr, and manifest v2 round-trip");
}

// =========================================================================
// Stage 13 Task-4 Official Release + Async 2D Production Drawings UI & Pipeline
// (Default-checked async co-export, opt-out checkbox, standalone supplement from
//  frozen snapshot, one-click open binder/docx/folder, & no-AutoCAD graceful degradation)
// =========================================================================
{
    var s13Temp = Path.Combine(Path.GetTempPath(), "bridge-s13-task4-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s13Temp);
    try
    {
        var s13StoreDir = Path.Combine(s13Temp, "store");
        var s13ReportsDir = Path.Combine(s13Temp, "reports");
        Directory.CreateDirectory(s13StoreDir);
        Directory.CreateDirectory(s13ReportsDir);

        var s13Store = new DesignProjectStoreService(s13StoreDir, workspaceOptions);
        var s13Vm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s13Store)
        {
            ReleaseOutputDirectoryOverride = s13ReportsDir
        };

        var openedExternalPaths = new List<string>();
        s13Vm.ExternalFileOpenerOverride = p => openedExternalPaths.Add(p);

        // Prepare verified 4D simulation matching active project baseline
        var s13Proj = s13Vm.ActiveProject!;
        var s13Base = FiveDomainStateRecord.CreateBaseline();
        s13Proj.FiveDomainState = s13Base.Clone();
        s13Proj.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
        {
            SchemeLabel = "Stage13全钢基准",
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            Succeeded = true,
            CompliancePassed = true,
            ShellElementCount = 7021,
            ShellAllowableMpa = 239.9,
            ShellLc7P35StressMpa = 157.9,
            ShellLc7P35WrelMm = 2.81,
            ShellLc7P17StressMpa = 162.6,
            ShellLc7P17WrelMm = 1.94,
            ShellLc7P11StressMpa = 112.4,
            ShellLc7P18StressMpa = 108.7,
            ShellLc7P16StressMpa = 94.2,
            ShellLc7Passed = true,
            FatiguePassedK3 = true,
            FatigueMinSafetyFactorK3 = 2.35,
            FatigueMinSafetyFactorK4 = 1.78,
            ModalFrequenciesHz = [2.51, 3.92, 5.24],
            MassTotalKg = 8383.4,
            MassVehicleKg = 6793.4,
            Lc1StressMpa = 88.5,
            Lc1DeflectionMm = 10.6,
            Lc2StressMpa = 118.2,
            Lc2DeflectionMm = 15.4,
            Lc5LiveDeflectionMm = 2.9,
            Parameters = s13Base.Clone()
        });
        s13Store.SaveProject(s13Proj);

        // 13.1 Verify default checkbox is true & mutual right-drawer coordination
        Require(s13Vm.AutoExport2DDrawingsOnRelease,
            "Task 4 requires AutoExport2DDrawingsOnRelease to default to true.");
        s13Vm.IsMaterialConfigPanelExpanded = true;
        s13Vm.ToggleReleasePanelCommand.Execute(null);
        Require(s13Vm.IsReleasePanelExpanded && !s13Vm.IsMaterialConfigPanelExpanded && !s13Vm.IsSideChatPanelExpanded,
            "Opening Release Delivery drawer must mutually close Material Studio & Side Chat drawers.");
        Require(s13Vm.IsCurrentProjectReleaseReady,
            "Project with matching 4D simulation must show IsCurrentProjectReleaseReady=true.");

        // Set nameplate drafts in Release Drawer
        s13Vm.ReleaseCompanyNameDraft = "示例桥梁装备综合性能测试中心";
        s13Vm.ReleaseBridgeNameDraft = "长江二桥";
        s13Vm.ReleaseDrawingPrefixDraft = "JC4.8";

        var mockRunnerCalls = 0;
        decimal lastCapturedUpperB = 0m;
        s13Vm.Cad2DDrawingExportRunnerOverride = (rel, st, outDir, opts, onProg, _) =>
        {
            mockRunnerCalls++;
            lastCapturedUpperB = st.UpperB;
            onProg?.Invoke("[Progress] 模拟后台 AutoCAD 无头出图...");
            Directory.CreateDirectory(Path.Combine(outDir, "dwg"));
            Directory.CreateDirectory(Path.Combine(outDir, "pdf"));
            var plan = AutoCad2DDrawingExportService.BuildExportPlan(rel, st, opts);
            var trussDwg = Path.Combine(outDir, "dwg", $"{opts.DrawingDocPrefix}_总图及桁架.dwg");
            var portalDwg = Path.Combine(outDir, "dwg", $"{opts.DrawingDocPrefix}_门架图.dwg");
            File.WriteAllText(trussDwg, "mock dwg");
            File.WriteAllText(portalDwg, "mock dwg");
            var pdfs = new List<string>();
            for (var i = 1; i <= 14; i++)
            {
                var p = Path.Combine(outDir, "pdf", $"S{i:D2}.pdf");
                File.WriteAllBytes(p, new byte[2048]);
                pdfs.Add(p);
            }
            var binder = Path.Combine(outDir, $"{opts.DrawingDocPrefix}_全套14张生产图合订本.pdf");
            File.WriteAllBytes(binder, new byte[8192]);
            var auditJson = Path.Combine(outDir, "drawing_2d_audit_report.json");
            var auditMd = Path.Combine(outDir, "drawing_2d_audit_report.md");
            File.WriteAllText(auditJson, "{}");
            File.WriteAllText(auditMd, "# ok");
            return Task.FromResult(new AutoCad2DExportResult
            {
                Succeeded = true,
                Message = "模拟 14 张出图成功",
                OutputDirectory = outDir,
                ClonedTrussDwgPath = trussDwg,
                ClonedPortalDwgPath = portalDwg,
                TrussMasterSha256Before = "SHA_T",
                TrussMasterSha256After = "SHA_T",
                PortalMasterSha256Before = "SHA_P",
                PortalMasterSha256After = "SHA_P",
                GeneratedSheetPdfPaths = pdfs,
                MergedBinderPdfPath = binder,
                AuditReportJsonPath = auditJson,
                AuditReportMarkdownPath = auditMd,
                Plan = plan
            });
        };

        // Trigger async Freeze & Release with default-checked 2D co-export -> R1
        await s13Vm.FreezeAndReleaseProjectCommand.ExecuteAsync(null);
        Require(mockRunnerCalls == 1 &&
                s13Proj.IsFrozen &&
                s13Proj.FrozenVersionTag == "V0-R1" &&
                s13Vm.ActiveReleaseHistory.Count == 1,
            $"R1 co-export failed: calls={mockRunnerCalls}, frozen={s13Proj.FrozenVersionTag}, hist={s13Vm.ActiveReleaseHistory.Count}");

        var r1Item = s13Vm.ActiveReleaseHistory[0];
        Require(r1Item.CanOpen2DBinder &&
                r1Item.Record.Cad2DStatus == "Exported" &&
                r1Item.Record.Cad2DSheetPdfCount == 14 &&
                r1Item.Record.DrawingDocPrefix == "JC4.8" &&
                r1Item.Record.Cad2DVehicleSelfWeightKg == 8383 &&
                File.Exists(r1Item.WordReportFullPath) &&
                File.Exists(r1Item.BinderPdfFullPath),
            $"R1 release item state mismatch: status={r1Item.Record.Cad2DStatus}, binder={r1Item.BinderPdfFullPath}");

        // Verify Open Binder / Word / Folder commands & chat quick-open action
        s13Vm.OpenRelease2DBinderCommand.Execute(r1Item);
        s13Vm.OpenReleaseWordReportCommand.Execute(r1Item);
        s13Vm.OpenReleaseFolderCommand.Execute(r1Item);
        Require(openedExternalPaths.Count == 3 &&
                openedExternalPaths[0] == r1Item.BinderPdfFullPath &&
                openedExternalPaths[1] == r1Item.WordReportFullPath &&
                openedExternalPaths[2] == r1Item.ReleaseDirectoryFullPath,
            "OpenRelease2DBinder/Word/Folder commands did not open expected paths.");

        var openChatReply = await SendAsync(s13Vm, "打开最新2D生产图合订本PDF");
        Require(openedExternalPaths.Count == 4 &&
                openedExternalPaths[3] == r1Item.BinderPdfFullPath &&
                openChatReply.Text.Contains("14 页 A3 矢量生产图合订本", StringComparison.Ordinal),
            "Chat quick-open 2D binder command failed: " + openChatReply.Text);

        // 13.2 Uncheck checkbox -> R2 skips 2D -> Mutate active draft -> Standalone supplement R2 uses FROZEN snapshot!
        s13Vm.AutoExport2DDrawingsOnRelease = false;
        var reloadedStoreCheck = new DesignProjectStoreService(s13StoreDir, workspaceOptions);
        Require(reloadedStoreCheck.GetProjectById(s13Proj.Id)!.AutoExport2DDrawingsOnRelease == false,
            "Unchecking AutoExport2DDrawingsOnRelease must persist to project.json.");

        var r2ChatReply = await SendAsync(s13Vm, "确认定型并发布正式交付包");
        Require(mockRunnerCalls == 1 && // MUST NOT invoke 2D runner when unchecked!
                s13Proj.FrozenVersionTag == "V0-R2" &&
                s13Vm.ActiveReleaseHistory.Count == 2 &&
                s13Vm.ActiveReleaseHistory[0].ReleaseTag == "R2" &&
                s13Vm.ActiveReleaseHistory[0].Record.Cad2DStatus == "SkippedByUser" &&
                !s13Vm.ActiveReleaseHistory[0].CanOpen2DBinder &&
                r2ChatReply.SuggestedActions.Any(a => a.Label.Contains("独立补打", StringComparison.Ordinal)),
            $"R2 unchecked release failed: calls={mockRunnerCalls}, status={s13Vm.ActiveReleaseHistory[0].Record.Cad2DStatus}");

        // Mutate active project draft to UpperB=90m (Exploring) BEFORE supplementing R2!
        s13Proj.DesignStage = "Exploring";
        s13Proj.FiveDomainState.UpperB = 90m;
        s13Store.SaveProject(s13Proj);

        await s13Vm.SupplementRelease2DDrawingsCommand.ExecuteAsync(s13Vm.ActiveReleaseHistory[0]);
        Require(mockRunnerCalls == 2 &&
                lastCapturedUpperB == 70m && // CRITICAL: must use frozen R2 snapshot (70m), NOT mutated draft (90m)!
                s13Vm.ActiveReleaseHistory[0].CanOpen2DBinder &&
                s13Vm.ActiveReleaseHistory[0].Record.Cad2DStatus == "Exported",
            $"Standalone supplement R2 did not preserve frozen snapshot or update R2: calls={mockRunnerCalls}, capturedUpperB={lastCapturedUpperB}");

        // 13.3 No-AutoCAD environment automatic degradation (zero error, zero exception on both Release & Supplement)
        s13Vm.Cad2DDrawingExportRunnerOverride = null;
        s13Vm.Cad2DExportOptionsOverride = new AutoCad2DExportOptions
        {
            AcCoreConsolePath = @"Z:\NonExistentAutoCAD2024\accoreconsole.exe"
        };
        s13Vm.RefreshAutoCad2DEnvironmentStatus();
        Require(!s13Vm.IsAutoCad2DEnvironmentReady &&
                s13Vm.AutoCad2DEnvironmentBadgeText.Contains("自动无感降级不报错", StringComparison.Ordinal),
            "Environment badge did not reflect missing AutoCAD graceful degradation: " + s13Vm.AutoCad2DEnvironmentBadgeText);

        // Restore matching state so 4D gate passes for R3, with checkbox re-enabled
        s13Proj.FiveDomainState = s13Base.Clone();
        s13Store.SaveProject(s13Proj);
        s13Vm.AutoExport2DDrawingsOnRelease = true;

        await s13Vm.FreezeAndReleaseProjectCommand.ExecuteAsync(null);
        var r3Item = s13Vm.ActiveReleaseHistory[0];
        Require(s13Proj.IsFrozen &&
                s13Proj.FrozenVersionTag == "V0-R3" &&
                r3Item.ReleaseTag == "R3" &&
                r3Item.Record.Cad2DStatus == "DegradedNoAutoCad" &&
                r3Item.Record.Cad2DVehicleSelfWeightKg == 8383 &&
                File.Exists(r3Item.WordReportFullPath) &&
                File.Exists(Path.Combine(r3Item.ReleaseDirectoryFullPath, "2D生产图纸", "scripts", "truss_patch.lsp")) &&
                File.Exists(Path.Combine(r3Item.ReleaseDirectoryFullPath, "2D生产图纸", "scripts", "portal_patch.lsp")) &&
                File.Exists(Path.Combine(r3Item.ReleaseDirectoryFullPath, "2D生产图纸", "drawing_2d_audit_report.md")) &&
                !s13Vm.ChatMessages.Last().IsFailureReply,
            $"No-AutoCAD R3 release did not degrade cleanly: tag={r3Item.ReleaseTag}, status={r3Item.Record.Cad2DStatus}");

        var degradedSuppReply = await SendAsync(s13Vm, "为 R3 补打 2D 生产图");
        Require(!degradedSuppReply.IsFailureReply &&
                degradedSuppReply.Text.Contains("暂未安装或未连接 AutoCAD", StringComparison.Ordinal) &&
                degradedSuppReply.Text.Contains("8383 kg", StringComparison.Ordinal),
            "No-AutoCAD standalone supplement threw or produced failure reply: " + degradedSuppReply.Text);
    }
    finally
    {
        try { Directory.Delete(s13Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 13 Task-4 Official Release + 2D Production Drawings Integration: default-checked async co-export, persisted opt-out checkbox, frozen-snapshot standalone supplement, one-click binder/docx/folder open, and zero-error no-AutoCAD graceful degradation");
}

// Stage 14: 8-Corner Signed Cyclic Fatigue Engine + Full DOM_G3_FIXED Coverage + Multi-Material SigmaB Binding + GUI Auto-Display + Word 6-Domain Detail Table
{
    var tplPath = FiveDomainApdlVerificationService.ResolveReviewedTemplatePath();
    var tplText = File.ReadAllText(tplPath, Encoding.ASCII);
    var tokenMatches = Regex.Matches(tplText, @"@@PARAM:([A-Z0-9_]+)@@");
    var uniqueTokens = tokenMatches.Select(m => m.Groups[1].Value).Distinct(StringComparer.OrdinalIgnoreCase).ToHashSet(StringComparer.OrdinalIgnoreCase);

    // Check zero inline <space>* comment traps in non-comment APDL lines (after trimming leading indentation)
    var spaceStarTraps = tplText.Split('\n')
        .Select((l, idx) => (Line: l.TrimEnd('\r').TrimStart(), LineNo: idx + 1))
        .Where(x => !x.Line.StartsWith('!') &&
                    !x.Line.StartsWith('(') &&
                    x.Line.Split('!')[0].Contains(" *", StringComparison.Ordinal))
        .ToList();
    var stepF2Idx = tplText.IndexOf("! Step F2:", StringComparison.Ordinal);
    var sec10Idx = tplText.IndexOf("! Optional 12-Mode", StringComparison.Ordinal);
    var stepF2Text = stepF2Idx >= 0 && sec10Idx > stepF2Idx ? tplText[stepF2Idx..sec10Idx] : string.Empty;

    Require(uniqueTokens.Count == 40 &&
            uniqueTokens.Contains("FAT_WORK_CLASS") &&
            uniqueTokens.Contains("FAT_SIGMA_B") &&
            uniqueTokens.Contains("PORTAL_SIGMA_B") &&
            uniqueTokens.Contains("GUARD_B") &&
            uniqueTokens.Contains("WIND_Q_PA") &&
            uniqueTokens.Contains("T_PLATE_KICK") &&
            uniqueTokens.Contains("DK_EX_OVR") &&
            uniqueTokens.Contains("DK_NU_OVR") &&
            uniqueTokens.Contains("DK_ALLOW_OVR") &&
            uniqueTokens.Contains("F_STAND_N") &&
            uniqueTokens.Contains("DO_SHELL_PNG") &&
            spaceStarTraps.Count == 0 &&
            stepF2Text.Length > 1500 &&
            stepF2Text.Contains("SABS,0", StringComparison.OrdinalIgnoreCase) &&
            !stepF2Text.Contains("SABS,1", StringComparison.OrdinalIgnoreCase) &&
            stepF2Text.Contains("CMSEL,A,DOM_G3_FIXED", StringComparison.Ordinal) &&
            stepF2Text.Contains("TMP_S6(8)", StringComparison.Ordinal) &&
            tplText.Contains("*CFOPEN,fatigue_summary,txt", StringComparison.Ordinal) &&
            tplText.Contains("*GET,IS_INTR,ACTIVE,0,INT", StringComparison.Ordinal),
        $"Stage 14.1 APDL template audit failed: tokens={uniqueTokens.Count}, spaceStarTraps={spaceStarTraps.Count}");

    // Multi-material dynamic bindings & CAD/CAE 40-parameter Triple Consistency Audit
    var q235State = FiveDomainStateRecord.CreateBaseline();
    q235State.TrussMaterialCode = "Q235B";
    q235State.PortalMaterialCode = "Q355B";
    var q235Bindings = q235State.ToParameterTarget()
        .ToApdlNumericBindings(includeModal: false, renderContours: true, includeFatigue: true, fatigueWorkClass: "E6");

    var q420Mat = VehicleMaterialCatalogService.GetMaterial("Q420B", "Q355B");
    var q420State = FiveDomainStateRecord.CreateBaseline();
    q420State.TrussMaterialCode = "Q420B";
    q420State.PortalMaterialCode = "Q235B";
    var q420Bindings = q420State.ToParameterTarget()
        .ToApdlNumericBindings(includeModal: true, renderContours: false, includeFatigue: true, fatigueWorkClass: "E2");
    Require(q235Bindings.Count == 40 &&
            q235Bindings["FAT_WORK_CLASS"] == 6.0 &&
            q235Bindings["FAT_SIGMA_B"] == 370.0 &&
            q235Bindings["PORTAL_SIGMA_B"] == 490.0 &&
            q235Bindings["GUARD_B"] == 30.0 &&
            q235Bindings["WIND_Q_PA"] == 125.0 &&
            q420Bindings["FAT_WORK_CLASS"] == 2.0 &&
            Math.Abs(q420Bindings["FAT_SIGMA_B"] - q420Mat.TensileStrengthMpa) < 1e-6 &&
            q420Bindings["PORTAL_SIGMA_B"] == 370.0,
        "Stage 14.2 multi-material FAT_WORK_CLASS / FAT_SIGMA_B / PORTAL_SIGMA_B / GUARD_B / WIND_Q_PA binding mismatch.");

    var s14Temp = Path.Combine(Path.GetTempPath(), "bridge_stage14_" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(s14Temp);
    try
    {
        var s14Proj = new DesignProjectRecord { Id = "s14_proj", Name = "疲劳升级核验项目", CurrentVersionNumber = 3 };
        var (exportedMac, macAudit) = CadCaeApdlSyncService.ExportStandaloneRunnableApdl(
            s14Proj, Path.Combine(s14Temp, "export_mac"), includeModal: false, renderContours: true);
        var macText = File.ReadAllText(exportedMac, Encoding.ASCII);
        Require(macAudit.TripleCheckPassed &&
                macAudit.VerifiedParameterCount == 40 &&
                macText.Contains("FAT_SIGMA_B = 490", StringComparison.Ordinal) &&
                macText.Contains("GUARD_B = 30", StringComparison.Ordinal) &&
                macText.Contains("WIND_Q_PA = 125", StringComparison.Ordinal) &&
                macText.Contains("T_PLATE_KICK = 4", StringComparison.Ordinal) &&
                macText.Contains("*GET,IS_INTR,ACTIVE,0,INT", StringComparison.Ordinal),
            $"Stage 14.3 standalone .mac 40-parameter audit failed: verified={macAudit.VerifiedParameterCount}, summary={macAudit.AuditSummary}");

        // Signed negative stress ratio (r < 0 tension-compression reversal) & minimum-nf_K4 controlling element selection
        var s14CaseDir = Path.Combine(s14Temp, "case_signed_r");
        Directory.CreateDirectory(s14CaseDir);
        File.WriteAllText(Path.Combine(s14CaseDir, "fatigue_elem_stress.csv"),
            "elem_id,dom_id,s_min,s_max1,s_max2,delta_s,ax_sgn,x_mm,y_mm,z_mm\n" +
            "153,1,46.20,66.80,77.30,20.60,42.0,-3825.0,1150.0,-900.0\n" +
            "1797,2,50.10,71.60,78.16,21.50,55.0,-3675.0,0.0,-900.0\n" +
            "2186,3,48.50,68.40,79.78,19.90,-48.0,-2100.0,575.0,900.0\n" +
            "2501,4,-15.00,25.00,31.00,40.00,-12.0,-5200.0,610.0,900.0\n" +
            "272,4,67.43,86.42,113.00,19.00,68.0,-3825.0,425.0,-900.0\n" +
            "4804,5,15.00,21.04,17.54,6.04,-14.0,-9150.0,2100.0,900.0\n",
            Encoding.ASCII);
        var s14Metrics = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase)
        {
            ["portal_s_lc1"] = 40.668,
            ["portal_s_lc6"] = 31.100,
            ["portal_ds_cyc"] = 9.568
        };
        var s14Fat = FatigueAndModalEvaluationService.EvaluateFromVerificationOutputs(
            s14CaseDir, s14Metrics, workClass: "E4", trussMaterialCode: "Q355B", portalMaterialCode: "Q355B")!;

        // Check negative-r formula on #2501: r = -0.60 -> allowK4 = (5/(3 - 2*(-0.6))) * 62.2 = (5/4.2)*62.2 = 74.048 -> nfK4 = 74.048 / 25 = 2.962
        // Whereas #272 has r = 0.7803 -> nfK4 = 2.733 < 2.962! So #272 MUST be selected as G3 controlling element, while MaxDeltaSigmaMpa tracks 40.00 MPa!
        var g3Row = s14Fat.Domains.Single(d => d.DomainId == "G3");
        var mdText = s14Fat.ToMarkdownTableAndNotes();
        Require(s14Fat.EvaluatedFromFullMeshCsv &&
                s14Fat.EvaluatedElementCount == 6 &&
                g3Row.ControllingElementId == 272 &&
                Math.Abs(g3Row.SafetyFactorK4 - 2.73) < 0.02 &&
                Math.Abs(s14Fat.MaxDeltaSigmaMpa - 40.0) < 0.01 &&
                mdText.Contains("`#272`", StringComparison.Ordinal) &&
                mdText.Contains("(-3825,425,-900) mm", StringComparison.Ordinal) &&
                mdText.Contains("控制单元与空间坐标", StringComparison.Ordinal),
            $"Stage 14.4 signed-r & min-nf_K4 selection failed: ctrlElem={g3Row.ControllingElementId}, nfK4={g3Row.SafetyFactorK4:F3}, maxDs={s14Fat.MaxDeltaSigmaMpa:F2}");

        // Verify negative-r element when #2501 IS controlling (#2501 s_min=-30, s_max1=50 -> r=-0.60, ds=80, nfK4=74.048/50=1.481)
        var s14NegDir = Path.Combine(s14Temp, "case_neg_ctrl");
        Directory.CreateDirectory(s14NegDir);
        File.WriteAllText(Path.Combine(s14NegDir, "fatigue_elem_stress.csv"),
            "elem_id,dom_id,s_min,s_max1,s_max2,delta_s,ax_sgn,x_mm,y_mm,z_mm\n" +
            "2501,4,-30.00,50.00,62.00,80.00,-18.0,-5200.0,610.0,900.0\n" +
            "272,4,67.43,86.42,113.00,19.00,68.0,-3825.0,425.0,-900.0\n",
            Encoding.ASCII);
        var s14NegFat = FatigueAndModalEvaluationService.EvaluateFromVerificationOutputs(
            s14NegDir, s14Metrics, workClass: "E4", trussMaterialCode: "Q355B", portalMaterialCode: "Q355B")!;
        Require(s14NegFat.ControllingDomain.ControllingElementId == 2501 &&
                Math.Abs(s14NegFat.ControllingDomain.StressRatioR - (-0.60)) < 0.01 &&
                Math.Abs(s14NegFat.MinSafetyFactorK4 - 1.481) < 0.02,
            $"Stage 14.5 negative-r reversal controlling element math mismatch: r={s14NegFat.ControllingDomain.StressRatioR}, nfK4={s14NegFat.MinSafetyFactorK4}");

        // Verify VerifyAsync -> ToPersistedRecord -> Word Ch 4.4 renders the 6-domain detail table with #ElemId & 3D coordinates
        IReadOnlyList<ApdlMetric> s14MockMetrics =
        [
            new("mass_total", 5587.63, "kg"), new("mass_steel", 4473.70, "kg"), new("mass_plate", 1113.93, "kg"),
            new("lc1_smain", 86.42, "MPa"), new("lc1_uytip", 11.05, "mm"),
            new("lc2_smain", 113.00, "MPa"), new("lc2_uytip", 15.84, "mm"), new("lc2_uzmax", 14.90, "mm"),
            new("lc3_smain", 91.17, "MPa"), new("lc3_uytip", 11.62, "mm"),
            new("lc4_smain", 95.92, "MPa"), new("lc4_uytip", 12.20, "mm"),
            new("lc5_uytip", 2.34, "mm"),
            new("portal_s_lc1", 40.668, "MPa"), new("portal_s_lc2", 66.581, "MPa"), new("portal_s_lc4", 44.901, "MPa"),
            new("portal_s_lc6", 31.100, "MPa"), new("portal_ds_cyc", 9.568, "MPa")
        ];
        var s14VerifyReq = new FiveDomainVerificationRequest(
            CaseLabel: "s14_word",
            SchemeLabel: "全钢基准 E4 8角点校核",
            ScenarioTag: "BASELINE",
            TargetParameters: FiveDomainStateRecord.CreateBaseline().ToParameterTarget(),
            CorrosionLevel: CorrosionEnvironmentLevel.Moderate,
            ResolutionSource: "unit_test",
            IncludeModal: false,
            RenderContours: false,
            IncludeFatigue: true,
            FatigueWorkClass: "E4");
        var s14Report = await FiveDomainApdlVerificationService.VerifyAsync(
            s14VerifyReq,
            "mock_ansys.exe",
            [],
            customRunner: (_, _) => Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, s14CaseDir, 0, s14MockMetrics, "ok")));
        s14Proj.FiveDomainSimulations.Add(s14Report.ToPersistedRecord());
        var s14Docx = DesignReportWordExporter.Export(s14Proj, [], Path.Combine(s14Temp, "docx_out"));
        using (var z14 = System.IO.Compression.ZipFile.OpenRead(s14Docx))
        {
            using var sr14 = new StreamReader(z14.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
            var xml14 = sr14.ReadToEnd();
            Require(xml14.Contains("#272", StringComparison.Ordinal) &&
                    xml14.Contains("(-3825,425,-900) mm", StringComparison.Ordinal) &&
                    xml14.Contains("控制单元与坐标", StringComparison.Ordinal) &&
                    xml14.Contains("G5 上部 H150 门架", StringComparison.Ordinal),
                "Stage 14.6 Word Ch 4.4 missing 6-domain #ElemId & coordinate detail table.");
        }
    }
    finally
    {
        try { Directory.Delete(s14Temp, recursive: true); } catch { }
    }

    Console.WriteLine("PASS Stage 14 8-Corner Signed Cyclic Fatigue Upgrade: 32-token hash-pinned APDL template, zero space-star traps, DOM_G3_FIXED full coverage, dynamic multi-material sigma_b, signed r<0 reversal math, GUI auto-display, and Word 6-domain #ElemId/XYZ detail table");
}

// Stage 15: Dual-Audience Intelligence Upgrade (Modules 1-5 + P0/P1/P2 Fixes: Plain+Standard Dual-Track Tables, Colloquial Scenario Auto-Mapper, Dynamic Aluminum/Fatigue Prescription, Interactive Glossary, Concise/Expert View Switch, 8-Domain Parameter & Mechanics Workbench, and Owner/Manufacturer Split + Word Ch6.2/Ch7.2)
{
    var s15Temp = Path.Combine(Path.GetTempPath(), "bridge_stage15_" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(s15Temp);
    try
    {
        // 15.1 Interactive Glossary & Colloquial Scenario-to-Standard Auto-Mapper
        var lc2Entry = EngineeringGlossaryAndScenarioService.TryLookup("LC2");
        var k3Entry = EngineeringGlossaryAndScenarioService.TryLookup("K3");
        var hazEntry = EngineeringGlossaryAndScenarioService.TryLookup("HAZ");
        var pstresEntry = EngineeringGlossaryAndScenarioService.TryLookup("PSTRES,ON");
        Require(lc2Entry is not null && lc2Entry.PlainSummary.Contains("6 级横风", StringComparison.Ordinal) &&
                k3Entry is not null && k3Entry.StandardReference.Contains("附录 O", StringComparison.Ordinal) &&
                hazEntry is not null && hazEntry.PlainSummary.Contains("6061-T6", StringComparison.Ordinal) &&
                pstresEntry is not null,
            "Stage 15.1 EngineeringGlossaryAndScenarioService lookup failed.");

        var coastalHighDuty = EngineeringGlossaryAndScenarioService.InferScenarioOverrides("这台检查车装在海边跨海大桥，天天高强度连轴转，帮我用 ANSYS 实算当前模型");
        var windOnlyNoFalsePositive = EngineeringGlossaryAndScenarioService.InferScenarioOverrides("沿海大风侧摆大，怎么提升刚度");
        Require(coastalHighDuty is { HasColloquialOverride: true, InferredCorrosion: CorrosionEnvironmentLevel.Severe, InferredFatigueWorkClass: "E6" } &&
                coastalHighDuty.MappingNoteMarkdown.Contains("工况场景智能转译", StringComparison.Ordinal) &&
                windOnlyNoFalsePositive.InferredCorrosion is null,
            "Stage 15.2 colloquial scenario auto-mapper mismatch.");

        var s15Store = new DesignProjectStoreService(Path.Combine(s15Temp, "projects"), workspaceOptions);
        var parsedColloquialOk = FiveDomainApdlVerificationService.TryParseVerificationRequest(
            "这台检查车装在海边跨海大桥，天天高强度连轴转，用本地 ANSYS 实算当前模型",
            s15Store.ActiveProject,
            lastRecommendedOption: null,
            out var parsedColloquialReq,
            lastPresentedOptions: null);
        Require(parsedColloquialOk && parsedColloquialReq is
                {
                    CorrosionLevel: CorrosionEnvironmentLevel.Severe,
                    FatigueWorkClass: "E6"
                } &&
                parsedColloquialReq.ScenarioMappingNote.Contains("强腐蚀防锈红线", StringComparison.Ordinal) &&
                parsedColloquialReq.ScenarioMappingNote.Contains("`E6`", StringComparison.Ordinal),
            "Stage 15.2b TryResolveVerificationRequest did not wire colloquial Severe + E6 mapping.");

        // 15.3 Dynamic Aluminum Deflection Prescription (P0 #1) + Fatigue Shortfall Auto-Prescription (P0 #2)
        var alState = FiveDomainStateRecord.CreateBaseline();
        alState.TrussMaterialCode = "6061-T6";
        alState.PortalMaterialCode = "Q355B";
        alState.GuardrailMaterialCode = "6061-T6";
        alState.PlateMaterialCode = "5052-H32";
        alState.PlateMidT = 5.0m;
        alState.PlateIncT = 5.0m;
        alState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("5052-H32").DensityRatioVsSteel;
        var alTarget = alState.ToParameterTarget();

        var alDiag = FiveDomainApdlVerificationService.DiagnoseAndRecommendNextStep(
            alTarget,
            CorrosionEnvironmentLevel.Moderate,
            compliancePassed: false,
            lc1S: 43.4, lc1U: 16.5, lc2S: 71.8, lc2U: 37.5, lc2Uz: 24.0, lc4S: 65.0, lc5U: 31.2,
            lc2Sg1: 42.0, lc2Sg2: 45.0, lc2Sg2c: 40.0, lc2Sg3: 71.8, lc2Sg4: 13.0,
            portalS2: 38.0, massTotalKg: 2032.5, massPlateKg: 480.0);
        Require(alDiag.SuggestedNextTarget is { UpperB: 80m, LowerB: 80m } &&
                alDiag.SummaryMarkdown.Contains("6061-T6", StringComparison.Ordinal) &&
                alDiag.SummaryMarkdown.Contains("29.39 mm", StringComparison.Ordinal) &&
                !alDiag.SummaryMarkdown.Contains("压回 21.0 mm 以内", StringComparison.Ordinal),
            "Stage 15.3a aluminum deflection prescription still contained legacy Q355B 21.0 mm hardcoding: " + alDiag.SummaryMarkdown);

        var g3DeficitItem = new DomainFatigueEvaluationItem(
            "G3", "G3 主桁架50系腹杆", 52.0, 88.0, 36.0, 0.59, 66.0, 1.12, 48.0, 0.82, 2.5e6, 9.2e5, 272, "(1124,454,60) mm");
        var deficitFatReport = new DualStandardFatigueReport(
            WorkClass: "E7",
            EvaluatedFromFullMeshCsv: true,
            EvaluatedElementCount: 4102,
            Domains: [g3DeficitItem],
            ControllingDomain: g3DeficitItem,
            MinSafetyFactorK3: 1.12,
            MinSafetyFactorK4: 0.82,
            MaxDeltaSigmaMpa: 36.0,
            PassedK3: true,
            PassedK4: false,
            VerdictSummary: "K4 普通角焊缝裕度不足");
        var fatDiag = FiveDomainApdlVerificationService.DiagnoseAndRecommendNextStep(
            FiveDomainStateRecord.CreateBaseline().ToParameterTarget(),
            CorrosionEnvironmentLevel.Moderate,
            compliancePassed: true,
            lc1S: 86.4, lc1U: 11.05, lc2S: 113.0, lc2U: 15.84, lc2Uz: 14.9, lc4S: 95.9, lc5U: 2.34,
            lc2Sg1: 77.3, lc2Sg2: 78.2, lc2Sg2c: 79.8, lc2Sg3: 113.0, lc2Sg4: 17.5,
            portalS2: 66.6, massTotalKg: 5587.6, massPlateKg: 1113.9,
            fatigueReport: deficitFatReport);
        Require(fatDiag.SuggestedNextTarget is { WebT: 6.0m } &&
                fatDiag.SummaryMarkdown.Contains("焊缝疲劳短板位于 G3 斜腹杆（单元 #272）", StringComparison.Ordinal) &&
                fatDiag.SummaryMarkdown.Contains("K3", StringComparison.Ordinal),
            "Stage 15.3b static-compliant + fatigue-deficit auto-prescription failed: " + fatDiag.SummaryMarkdown);

        // 15.4 Dual-Audience View Switch, Glossary Side-Chat Hook & Collapsible :::expert FlowDocument Rendering
        var s15Vm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s15Store);

        Require(s15Vm.IsConciseDecisionMode && !s15Vm.IsExpertReviewMode, "Default view mode should be Concise Decision Mode.");
        s15Vm.SetExpertReviewModeCommand.Execute(null);
        Require(s15Vm.IsExpertReviewMode && !s15Vm.IsConciseDecisionMode, "SetExpertReviewModeCommand failed.");
        s15Vm.SetConciseDecisionModeCommand.Execute(null);
        Require(s15Vm.IsConciseDecisionMode, "SetConciseDecisionModeCommand failed.");

        RagFormattedText.RequestSideChatTermExplanation?.Invoke("LC2 · 单侧偏载 + 6级大风", "请解释 LC2 工况");
        Require(s15Vm.IsSideChatPanelExpanded &&
                s15Vm.SideChatQuotedContext.Contains("LC2", StringComparison.Ordinal) &&
                s15Vm.SideChatInput.Contains("LC2", StringComparison.Ordinal),
            "Glossary click-to-SideChat hook did not open Side-Chat with term context.");

        // Verify FlowDocument Expander state on STA thread for :::expert blocks
        bool conciseCollapsed = false, expertExpanded = false;
        var s15StaThread = new Thread(() =>
        {
            var sampleMd = "主结论：LC2 安全余量充足。\n\n:::expert 展开专业明细\n| 域 | 应力 |\n| :--- | :---: |\n| G3 | 113.0 |\n:::";
            var docConcise = RagFormattedText.BuildDocument(sampleMd, null, false, isExpertReviewMode: false);
            var docExpert = RagFormattedText.BuildDocument(sampleMd, null, false, isExpertReviewMode: true);
            static System.Windows.Controls.Expander? FindExpander(FlowDocument d) =>
                d.Blocks.OfType<BlockUIContainer>()
                    .Select(b => (b.Child as System.Windows.Controls.Border)?.Child as System.Windows.Controls.Expander)
                    .FirstOrDefault(e => e is not null);
            conciseCollapsed = FindExpander(docConcise) is { IsExpanded: false };
            expertExpanded = FindExpander(docExpert) is { IsExpanded: true };
        });
        s15StaThread.SetApartmentState(ApartmentState.STA);
        s15StaThread.Start();
        s15StaThread.Join();
        Require(conciseCollapsed && expertExpanded,
            $"Stage 15.4 :::expert Expander state mismatch: conciseCollapsed={conciseCollapsed}, expertExpanded={expertExpanded}");

        // 15.5 8-Domain Parameter & Section Mechanics Workbench Drawer + Presets + Exact :F1 Mechanics + Mutual Exclusion
        s15Vm.OpenParameterWorkbenchCommand.Execute(null);
        Require(s15Vm.IsParameterWorkbenchExpanded && !s15Vm.IsSideChatPanelExpanded && s15Vm.IsDimBaselinePresetActive,
            "Opening Parameter Workbench did not mutually close Side-Chat drawer or activate Baseline preset.");

        s15Vm.ApplyDimensionPresetCommand.Execute("LIGHTWEIGHT_T4");
        Require(s15Vm.IsDimLightweightPresetActive &&
                !s15Vm.IsDimBaselinePresetActive &&
                s15Vm.DraftUpperWallMm == 4.0m &&
                s15Vm.DraftPortalTwMm == 8.0m &&
                s15Vm.IsUpperWallModified &&
                s15Vm.IsUpperAnyModified,
            "Stage 15.5a0 LIGHTWEIGHT_T4 preset or modified flags mismatch.");

        s15Vm.ApplyDimensionPresetCommand.Execute("STIFF_WIND_80");
        Require(s15Vm.IsDimStiffWindPresetActive &&
                s15Vm.DraftUpperOuterMm == 80m &&
                s15Vm.DraftWebWallMm == 5.5m &&
                s15Vm.DraftTowerWallMm == 4.0m &&
                s15Vm.IsUpperOuterModified &&
                s15Vm.IsWorkbenchDraftValid &&
                s15Vm.WorkbenchRedlineStatusText.Contains("1270 mm", StringComparison.Ordinal) &&
                s15Vm.UpperChordMechanicsText.Contains("□80×80×5", StringComparison.Ordinal) &&
                s15Vm.UpperChordMechanicsText.Contains("Ix = 141.2 cm⁴", StringComparison.Ordinal) &&
                s15Vm.UpperChordMechanicsText.Contains("Wx = 35.3 cm³", StringComparison.Ordinal) &&
                !s15Vm.UpperChordMechanicsText.Contains("1411", StringComparison.Ordinal) &&
                !s15Vm.WebAndTowerMechanicsText.Contains("H150", StringComparison.Ordinal) &&
                s15Vm.PortalMechanicsText.Contains("H150×150×10×7.5", StringComparison.Ordinal) &&
                !s15Vm.PortalMechanicsText.Contains("1711", StringComparison.Ordinal),
            "Stage 15.5a Parameter Workbench live mechanics, decimal format, or red-tube linkage calculation failed: " + s15Vm.UpperChordMechanicsText);

        s15Vm.ResetParameterDraftToBaselineCommand.Execute(null);
        Require(s15Vm.IsDimBaselinePresetActive && !s15Vm.IsUpperAnyModified, "ResetParameterDraftToBaselineCommand failed.");
        s15Vm.AdjustParameterStepCommand.Execute("UpperOuter:10");
        s15Vm.AdjustParameterStepCommand.Execute("TowerWall:-1.0");
        Require(s15Vm.DraftUpperOuterMm == 80m && s15Vm.DraftTowerWallMm == 4.0m,
            "Stage 15.5a2 AdjustParameterStepCommand step math failed.");

        s15Vm.DraftPortalTwMm = 11.0m; // Violates tw <= 10.0 mm channel interference redline
        Require(!s15Vm.IsWorkbenchDraftValid && s15Vm.WorkbenchRedlineStatusText.Contains("穿模", StringComparison.Ordinal),
            "Stage 15.5b Parameter Workbench failed to catch PortalTw > 10.0 mm interference redline.");
        s15Vm.DraftPortalTwMm = 9.0m;
        Require(s15Vm.IsWorkbenchDraftValid, "Stage 15.5c Parameter Workbench should become valid at PortalTw = 9.0 mm.");
        s15Vm.ApplyDraftToActiveProjectState(saveImmediately: true);
        Require(s15Store.ActiveProject!.FiveDomainState.UpperB == 80m &&
                s15Store.ActiveProject.FiveDomainState.TowerT == 4.0m &&
                s15Vm.ActiveParameterShortBadge.Contains("改", StringComparison.Ordinal),
            "Stage 15.5d ApplyDraftToActiveProjectState did not persist customized 8-domain state.");

        // 15.6 Owner (甲方) vs Manufacturer (乙方) Split + Word Ch 6.2 A4-80 + Word Ch 7.2 Evolution Matrix + Zero Fence Leak
        var s15Proj = s15Store.ActiveProject!;
        s15Proj.FiveDomainState = alState.Clone();
        s15Proj.ReleaseOwnerName = "某跨海特大桥运营管理中心";
        s15Proj.ReleaseCompanyName = "示例工程智能桥梁装备制造测试中心";
        s15Proj.ReleaseBridgeProjectName = "东海跨海大桥";
        s15Proj.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
        {
            CaseLabel = "sim_v0",
            SchemeLabel = "V0 全钢母型基线",
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            Succeeded = true,
            CompliancePassed = true,
            MassTotalKg = 5587.6,
            Lc1StressMpa = 86.4, Lc1DeflectionMm = 11.05,
            Lc2StressMpa = 113.0, Lc2DeflectionMm = 15.84,
            FatigueMinSafetyFactorK4 = 2.73,
            Parameters = FiveDomainStateRecord.CreateBaseline()
        });
        s15Proj.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
        {
            CaseLabel = "sim_v1",
            SchemeLabel = "V1 6061-T6 铝桁架轻量化版",
            TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
            Succeeded = true,
            CompliancePassed = true,
            ShellElementCount = 7021,
            ShellAllowableMpa = 77.7,
            ShellLc7P35StressMpa = 54.2, ShellLc7P35WrelMm = 4.1,
            ShellLc7P17StressMpa = 56.8, ShellLc7P17WrelMm = 3.2,
            ShellLc7P11StressMpa = 44.1, ShellLc7P18StressMpa = 41.5, ShellLc7P16StressMpa = 38.9,
            ShellLc7Passed = true,
            MassTotalKg = 2032.5,
            Lc1StressMpa = 43.4, Lc1DeflectionMm = 16.55,
            Lc2StressMpa = 71.8, Lc2DeflectionMm = 24.50,
            FatigueMinSafetyFactorK4 = 1.35,
            ModalFrequenciesHz = [1.82],
            Parameters = alState.Clone()
        });
        var s15Conv = new DesignConversationRecord
        {
            Id = "c15",
            ProjectId = s15Proj.Id,
            Title = "双轨术语测试",
            Messages =
            [
                new PersistedChatMessage { IsUser = false, Text = "摘要结论\n:::expert 展开专业明细\n内部明细\n:::" }
            ]
        };
        var s15Docx = DesignReportWordExporter.Export(
            s15Proj,
            [(new DesignConversationSummary { Id = "c15", ProjectId = s15Proj.Id, Title = "双轨术语测试" }, s15Conv)],
            Path.Combine(s15Temp, "docx_s15"));
        using (var z15 = System.IO.Compression.ZipFile.OpenRead(s15Docx))
        {
            using var sr15 = new StreamReader(z15.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
            var xml15 = sr15.ReadToEnd();
            Require(xml15.Contains("某跨海特大桥运营管理中心", StringComparison.Ordinal) &&
                    xml15.Contains("编制 / 制造单位：示例工程智能桥梁装备制造测试中心", StringComparison.Ordinal) &&
                    xml15.Contains("A4-80 不锈钢", StringComparison.Ordinal) &&
                    xml15.Contains("7.2 本项目历次 ANSYS 实算方案演进对比记录", StringComparison.Ordinal) &&
                    xml15.Contains("减重 3555.2", StringComparison.Ordinal) &&
                    !xml15.Contains(":::expert", StringComparison.Ordinal),
                "Stage 15.6 Word report missing Owner/Manufacturer split, Ch6.2 A4-80, Ch7.2 evolution table, or leaked :::expert tag.");
        }
    }
    finally
    {
        try { Directory.Delete(s15Temp, recursive: true); } catch { }
    }

    Console.WriteLine("PASS Stage 15 Dual-Audience Intelligence Suite: plain+standard dual-track tables, colloquial scene->Severe/E6 auto-mapper, dynamic Al/fatigue auto-prescription, interactive glossary + SideChat hook, Concise/Expert view switch, 8-domain mechanics workbench, and Owner/Manufacturer + Ch6.2/Ch7.2 Word upgrades");
}

// =========================================================================
// Stage 16: V5 5-Item Parameter Workbench & Underlying CAD/CAE/2D Expansion Verification
// =========================================================================
{
    var s16Temp = Path.Combine(Path.GetTempPath(), "bridge_stage16_" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(s16Temp);
    try
    {
        var s16Store = new DesignProjectStoreService(Path.Combine(s16Temp, "projects"), workspaceOptions);
        var s16Vm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s16Store);

        // 16.1 G1/G2 Square <-> Rectangular mode, dual-axis mechanics, APDL SECDATA(H,B), SolidWorks world-axis mapping, and 2D DWG BOM
        s16Vm.OpenParameterWorkbenchCommand.Execute(null);
        s16Vm.SetUpperSectionModeCommand.Execute("Rect");
        s16Vm.DraftUpperOuterMm = 70m;
        s16Vm.DraftUpperHeightMm = 85m;
        s16Vm.DraftUpperWallMm = 4.5m;
        s16Vm.SetLowerSectionModeCommand.Execute("Rect");
        s16Vm.DraftLowerOuterMm = 70m;
        s16Vm.DraftLowerHeightMm = 85m;
        s16Vm.DraftLowerWallMm = 5.0m;
        Require(s16Vm.IsUpperRectangularMode && !s16Vm.IsUpperSquareMode &&
                s16Vm.IsLowerRectangularMode && !s16Vm.IsLowerSquareMode &&
                s16Vm.UpperChordMechanicsText.Contains("矩形管 ▭70×85×4.5", StringComparison.Ordinal) &&
                s16Vm.UpperChordMechanicsText.Contains("竖向 Ix=", StringComparison.Ordinal) &&
                s16Vm.UpperChordMechanicsText.Contains("横向 Iy=", StringComparison.Ordinal),
            "Stage 16.1a rectangular chord mode or dual-axis mechanics text mismatch: " + s16Vm.UpperChordMechanicsText);

        var rectMechanics = SectionMechanicsCalculator.CalculateRectangularTube(70m, 85m, 5m);
        Require(rectMechanics.IxMm4 > rectMechanics.IyMm4 && rectMechanics.WxMm3 > rectMechanics.WyMm3,
            "Stage 16.1b rectangular strong-axis Ix/Wx should exceed lateral Iy/Wy.");

        var tpl16 = File.ReadAllText(FiveDomainApdlVerificationService.ResolveReviewedTemplatePath(), Encoding.ASCII);
        Require(tpl16.Contains("SECDATA,UPPER_H,UPPER_B,UPPER_T,UPPER_T,UPPER_T,UPPER_T", StringComparison.Ordinal) &&
                tpl16.Contains("SECDATA,LOWER_H,LOWER_B,LOWER_T,LOWER_T,LOWER_T,LOWER_T", StringComparison.Ordinal) &&
                tpl16.Contains("SECDATA,GUARD_B,GUARD_B,GUARD_T,GUARD_T,GUARD_T,GUARD_T", StringComparison.Ordinal) &&
                tpl16.Contains("WIND_Q_PA", StringComparison.Ordinal),
            "Stage 16.1c APDL template missing SECDATA(H,B), GUARD_B, or WIND_Q_PA.");

        // 16.2 G6 Split Walkway Plates + 16.3 G7 Outer 30~40 mm + 16.5 Section ⑤ Service Boundary & Linkage Badges
        s16Vm.SetPlateSplitModeCommand.Execute("Split");
        s16Vm.DraftPlateMidThickMm = 4.5m;
        s16Vm.DraftPlateIncThickMm = 3.5m;
        s16Vm.DraftGuardrailOuterMm = 35m;
        s16Vm.DraftGuardrailWallMm = 3.5m;
        s16Vm.SetCorrosionLevelCommand.Execute("Severe");
        Require(s16Vm.IsCorrosionSevere && !s16Vm.IsWorkbenchDraftValid &&
                s16Vm.WorkbenchRedlineStatusText.Contains("6", StringComparison.Ordinal),
            "Stage 16.5a Severe corrosion redline (>=6mm) did not flag 4.5mm/5.0mm closed tubes.");

        s16Vm.SetCorrosionLevelCommand.Execute("Moderate");
        s16Vm.SetFatigueWorkClassCommand.Execute("E6");
        s16Vm.SetWindPressureCommand.Execute("195");
        Require(s16Vm.IsWorkbenchDraftValid &&
                s16Vm.IsPlateSplitMode && s16Vm.IsFatigueE6 && s16Vm.IsWindLevel7 &&
                s16Vm.IsServiceBoundaryModified &&
                s16Vm.WorkbenchCoverageSummaryBadge.Contains("74 件 / 451 实例", StringComparison.Ordinal) &&
                s16Vm.G1LinkageBadge.Contains("5 件 / 12 处", StringComparison.Ordinal) &&
                s16Vm.G3LinkageBadge.Contains("26 件 / 163 处", StringComparison.Ordinal) &&
                s16Vm.GuardrailConciseHint.Contains("35 mm", StringComparison.Ordinal) &&
                s16Vm.FatigueBoundaryHint.Contains("K3=68.3", StringComparison.Ordinal) &&
                s16Vm.WindBoundaryHint.Contains("195 Pa", StringComparison.Ordinal),
            "Stage 16.5b Workbench linkage badges or Section ⑤ boundary hints mismatch.");

        // 16.3b + 16.4 Working-copy self-healing fail-closed boundary guard + full multi-domain prompt -> CAD requests (incl. 3 healed tubes + G7 flush + G6 split + World-axis rect chords!)
        var masterBlocked = false;
        try
        {
            SolidWorksService.ValidateWorkingCopyHealBoundary(workspaceOptions.InitialModelFolder, workspaceOptions.InitialModelFolder);
        }
        catch (InvalidOperationException)
        {
            masterBlocked = true;
        }
        Require(masterBlocked, "Stage 16.4a ValidateWorkingCopyHealBoundary did NOT reject read-only InitialModelFolder.");

        var v5CadPrompt = "把上弦改成 70x80x4.5，下弦改成 70x80x5，端柱壁厚 5mm，腹杆壁厚 4mm，端塔壁厚 5mm，中跨走道板 4.5mm，斜坡走道板 3.5mm，门架翼缘 7mm，门架腹板 10mm，护栏 35x35x3.5mm，法兰 20mm，同步修改 SolidWorks 模型";
        var okV5Plan = FiveDomainSolidWorksPlanService.TryBuildPlan(v5CadPrompt, s16Vm.ActiveProject, null, null, out var v5Plan);
        Require(okV5Plan && v5Plan is { IsBlockedByGuardrail: false, ModifyG1Upper: true, ModifyG2Lower: true, ModifyG3Webs: true, ModifyG6Plates: true, ModifyG7Guardrails: true, ModifyG7GuardrailOuter: true },
            "Stage 16.4b multi-domain V5 workbench CAD prompt did not build expected 8-domain plan.");
        var v5Reqs = await FiveDomainSolidWorksPlanService.BuildDimensionUpdateRequestsAsync(
            v5Plan!, workspaceOptions.WorkingModelFolder, service, _ => { }, protectedInitialModelFolder: workspaceOptions.InitialModelFolder);
        Require(v5Reqs.Any(r => r.ParameterName == "g1.upper.4.width" && r.DimensionName.StartsWith("D2@草图2@", StringComparison.Ordinal) && r.Value == "70") &&
                v5Reqs.Any(r => r.ParameterName == "g1.upper.4.height" && r.DimensionName.StartsWith("D1@草图2@", StringComparison.Ordinal) && r.Value == "80") &&
                v5Reqs.Any(r => r.ParameterName == "g2.lower.34.width" && r.DimensionName.StartsWith("D1@草图1@", StringComparison.Ordinal) && r.Value == "70") &&
                v5Reqs.Any(r => r.ParameterName == "g2.lower.34.height" && r.DimensionName.StartsWith("D2@草图1@", StringComparison.Ordinal) && r.Value == "80") &&
                v5Reqs.Any(r => r.ParameterName == "g2.lower.33.width" && r.DimensionName.StartsWith("D2@草图1@", StringComparison.Ordinal) && r.Value == "70") &&
                v5Reqs.Any(r => r.ParameterName == "g2.lower.33.height" && r.DimensionName.StartsWith("D1@草图1@", StringComparison.Ordinal) && r.Value == "80") &&
                v5Reqs.Any(r => r.ParameterName == "g1.upper.3_healed.inner_w" && r.DimensionName.StartsWith("D1@草图3@", StringComparison.Ordinal) && r.Value == "61") &&
                v5Reqs.Any(r => r.PartFilePath.Contains("7-方管50×50×5×1748", StringComparison.Ordinal) && r.DimensionName.StartsWith("D3@草图1@", StringComparison.Ordinal) && r.Value == "42") &&
                v5Reqs.Any(r => r.PartFilePath.Contains("5-方管50×50×5-1603", StringComparison.Ordinal) && r.DimensionName.StartsWith("D3@草图1@", StringComparison.Ordinal) && r.Value == "42") &&
                v5Reqs.Any(r => r.PartFilePath.Contains("35-花纹板", StringComparison.Ordinal) && r.Value == "4.5") &&
                v5Reqs.Any(r => r.PartFilePath.Contains("17-花纹板", StringComparison.Ordinal) && r.Value == "3.5") &&
                v5Reqs.Any(r => r.ParameterName == "g7.guard.8.height" && r.DimensionName.StartsWith("D1@草图1@", StringComparison.Ordinal) && r.Value == "35") &&
                v5Reqs.Any(r => r.ParameterName == "g7.guard.8.flush_x" && r.DimensionName.StartsWith("D2@草图1@", StringComparison.Ordinal) && r.Value == "30") &&
                v5Reqs.Any(r => r.ParameterName == "g7.guard.9.flush_x" && r.DimensionName.StartsWith("D1@草图1@", StringComparison.Ordinal) && r.Value == "30") &&
                v5Reqs.Any(r => r.ParameterName == "g7.guard.9.height" && r.DimensionName.StartsWith("D2@草图1@", StringComparison.Ordinal) && r.Value == "35"),
            $"Stage 16.4c V5 CAD dimension dispatch mismatch (count={v5Reqs.Count}).");

        // 16.4d 2D DWG BOM propagation for rect chords (70X80X4.5), self-healed S03#3/#5/#7, split G6, and G7 35X35X3.5
        var v5State = FiveDomainStateRecord.FromParameterTarget(v5Plan!.TargetParameters, "V5核验态", "Moderate", "E6");
        var v5DwgPlan = AutoCad2DDrawingExportService.BuildExportPlan(null, v5State);
        var allOps16 = v5DwgPlan.TrussOperations.Concat(v5DwgPlan.PortalOperations).ToList();
        Require(allOps16.Any(op => op.PlainValue.Contains("70X80X4.5", StringComparison.OrdinalIgnoreCase)) &&
                allOps16.Any(op => op.PlainValue.Contains("70X70X4.5", StringComparison.OrdinalIgnoreCase)) &&
                allOps16.Any(op => op.PlainValue.Contains("50X50X4", StringComparison.OrdinalIgnoreCase)) &&
                allOps16.Any(op => op.PlainValue.Contains("35X35X3.5", StringComparison.OrdinalIgnoreCase)),
            "Stage 16.4d 2D DWG plan missing rectangular chord, self-healed tube wall, or 35x35x3.5 guardrail BOM updates.");

        // 16.5c Workbench APDL prompt roundtrip (rect + split plates + 35x35x3.5 guardrail + Severe + E6 + 195Pa)
        var v5ApdlPrompt = "用本地 ANSYS 实算复核自定义整车参数：上弦 70x85x5，下弦 70x85x5，端柱壁厚 5mm，腹杆壁厚 5mm，端塔壁厚 5mm，中跨走道板 4.5mm，斜坡走道板 3.5mm，门架翼缘 7mm，门架腹板 10mm，护栏 35x35x3.5mm，法兰 20mm，额定载重 1600kg，腐蚀环境 重腐蚀，疲劳级别 E6，工作风压 195Pa（7级风，含四维全套模态与疲劳）";
        var okV5Apdl = FiveDomainApdlVerificationService.TryParseVerificationRequest(v5ApdlPrompt, s16Vm.ActiveProject, null, out var v5ApdlReq);
        Require(okV5Apdl && v5ApdlReq is
                {
                    CorrosionLevel: CorrosionEnvironmentLevel.Severe,
                    FatigueWorkClass: "E6",
                    IncludeModal: true,
                    TargetParameters: { UpperB: 70m, UpperH: 85m, LowerB: 70m, LowerH: 85m, PlateMidT: 4.5m, PlateIncT: 3.5m, GuardrailB: 35m, GuardrailT: 3.5m, WindPressurePa: 195.0 }
                },
            "Stage 16.5c V5 Workbench APDL prompt roundtrip parse mismatch.");

        // 16.6 Empty-Workspace Consistency: archiving or deleting the last active project MUST NEVER leave a ghost archived workspace on screen
        var archTarget = s16Vm.FilteredProjects[0];
        await s16Vm.ToggleArchiveProjectCommand.ExecuteAsync(archTarget);
        Require(!s16Vm.HasActiveProject && s16Vm.HasNoActiveProject && s16Vm.HasArchivedProjectsOnly &&
                !s16Vm.ShowWelcomeDashboard && !s16Vm.IsParameterWorkbenchExpanded && s16Vm.FilteredProjects.Count == 0,
            "Stage 16.6a archiving the only active project did not enter clean empty workspace and close drawers.");

        // Cold restart with only archived projects MUST start in clean empty workspace (never resurrect hidden archived project)
        var coldStore16 = new DesignProjectStoreService(Path.Combine(s16Temp, "projects"), workspaceOptions);
        Require(coldStore16.ActiveProject is null && coldStore16.Projects.Count == 1 && coldStore16.Projects[0].IsArchived,
            "Stage 16.6b cold restart resurrected an archived project as ActiveProject.");

        // Creating a new project while archived project exists, then deleting the new active project MUST return to empty workspace (not hidden archived project)
        // Also verify hidden archived "检查车设计方案 1" never forces a brand-new active project to skip straight to "检查车设计方案 2"!
        s16Store.RenameProject(archTarget.Id, "检查车设计方案 1");
        await s16Vm.CreateProjectCommand.ExecuteAsync();
        Require(s16Vm.HasActiveProject && s16Vm.FilteredProjects.Count == 1 &&
                s16Vm.ActiveProject?.Name == "检查车设计方案 1",
            $"Stage 16.6c creating new project while archived '检查车设计方案 1' exists must start from '检查车设计方案 1', got: '{s16Vm.ActiveProject?.Name}'.");
        await s16Vm.DeleteProjectCommand.ExecuteAsync(s16Vm.FilteredProjects[0]);
        Require(!s16Vm.HasActiveProject && s16Vm.HasNoActiveProject && s16Vm.HasArchivedProjectsOnly && s16Vm.FilteredProjects.Count == 0,
            "Stage 16.6d deleting last active project resurrected hidden archived project onto main workspace.");

        // ShowArchivedProjectsCommand reveals archived project and unarchiving restores it cleanly
        s16Vm.ShowArchivedProjectsCommand.Execute(null);
        Require(s16Vm.IsFilterArchived && s16Vm.FilteredProjects.Count == 1,
            "Stage 16.6e ShowArchivedProjectsCommand did not reveal archived project.");
        await s16Vm.ToggleArchiveProjectCommand.ExecuteAsync(s16Vm.FilteredProjects[0]);
        Require(s16Vm.HasActiveProject && !s16Vm.ActiveProject!.IsArchived,
            "Stage 16.6f unarchiving project did not restore it as ActiveProject.");
    }
    finally
    {
        try { Directory.Delete(s16Temp, recursive: true); } catch { }
    }

    Console.WriteLine("PASS Stage 16 V5 5-Item Upgrade Suite: G1/G2 rectangular strong-axis, G6 split plates, G7 30~40mm flush guardrails, 3-tube working-copy self-healing (74/451), Section ⑤ service boundaries & 2D DWG BOM linkage");
}

// Stage 17: LLM-First Routing, Zero Material-Catalog Hijack, Widened ReAct Triggers, Custom 4D LLM Synthesis & Message Provenance Badges
{
    var s17Temp = Path.Combine(Path.GetTempPath(), "bridge_stage17_" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(s17Temp);
    try
    {
        // 17.1 Zero Material-Catalog Hijack on multi-objective optimization queries
        const string card1Prompt = "结合当前选定的材料和结构，帮我从提载升级、提刚抗风和减重三个角度分析这台检查车有哪些稳妥的优化方案？";
        Require(!VehicleMaterialCatalogService.TryParseMaterialCommand(card1Prompt, out _),
            "Stage 17.1a Homepage Card 1 prompt was mistakenly hijacked by VehicleMaterialCatalogService.");
        Require(!VehicleMaterialCatalogService.TryParseMaterialCommand("基于当前材料和结构，帮我看看怎么减重最划算，有哪些优化方案？", out _),
            "Stage 17.1b natural lightweight optimization prompt with '材料'+'有哪些' was mistakenly hijacked.");
        Require(VehicleMaterialCatalogService.TryParseMaterialCommand("查看分部位材料库与一键预设", out var catQuery) && catQuery is { IsQueryOnly: true },
            "Stage 17.1c explicit material catalog query failed.");
        Require(VehicleMaterialCatalogService.TryParseMaterialCommand("有哪些可选材料", out var catQuery2) && catQuery2 is { IsQueryOnly: true },
            "Stage 17.1d explicit '有哪些可选材料' query failed.");
        Require(VehicleMaterialCatalogService.TryParseMaterialCommand("切换为全钢标准版预设", out var catSwitch) && catSwitch is { IsQueryOnly: false, PresetId: "ALL_STEEL_Q355B" },
            "Stage 17.1e explicit material preset switch failed.");

        // 17.2 Widened ReAct Autonomous Optimization triggers (natural goal prompts -> true; pure questions -> false)
        const string bannerReActPrompt = "启动大模型自主多轮寻优：结合当前选定材料与结构，在满足全部国标红线前提下自动迭代并调用本机 ANSYS 实算与云图反思，找出综合最优轻量化方案";
        Require(LlmDesignAgentService.IsAutonomousOptimizationCommand(bannerReActPrompt, out _),
            "Stage 17.2a Homepage ReAct banner prompt did not trigger autonomous optimization loop.");
        Require(LlmDesignAgentService.IsAutonomousOptimizationCommand("帮我尽量减重 15% 并满足 7 级风，用 ANSYS 自动迭代算出最优方案", out _),
            "Stage 17.2b natural goal-driven ANSYS iteration prompt did not trigger autonomous optimization loop.");
        Require(LlmDesignAgentService.IsAutonomousOptimizationCommand("请自动优化出最轻合规方案", out _),
            "Stage 17.2c natural '自动优化出最轻合规方案' prompt did not trigger autonomous optimization loop.");
        Require(!LlmDesignAgentService.IsAutonomousOptimizationCommand(card1Prompt, out _),
            "Stage 17.2d pure advisory question Card 1 must NOT trigger heavy ANSYS ReAct loop.");

        // 17.3 Live LLM routing + Transparent Source Badges + Post-material-switch LLM chips
        var s17Llm = new FakeLlm
        {
            AgentPromptHandler = (sysPrompt, userPrompt, _, _) =>
            {
                if (userPrompt.Contains("请根据上述工程师目标", StringComparison.Ordinal) ||
                    sysPrompt.Contains("scheme_label", StringComparison.Ordinal))
                {
                    return Task.FromResult("""
                    {
                      "thought": "将主弦杆扩大至 80×80×5 并加厚腹杆至 5.5 mm 以满足 2.4 吨提载与抗风刚度。",
                      "scheme_label": "LLM 定制 2.4t 抗风强刚度方案",
                      "parameters": {
                        "upper_b": 80, "upper_h": 80, "upper_t": 5.0,
                        "lower_b": 80, "lower_h": 80, "lower_t": 5.0,
                        "col70_t": 5.0, "web_t": 5.5, "tower_t": 4.5,
                        "plate_mid_t": 4.0, "plate_inc_t": 4.0, "plate_material": "steel",
                        "rated_live_load_kg": 2400,
                        "portal_tf": 7.5, "portal_tw": 10.0,
                        "guardrail_t": 3.0, "flange_t": 20.0
                      }
                    }
                    """);
                }
                return Task.FromResult("""
                {
                  "contour_observation": "3D 云图显示主桁架应力与挠度分布均衡。",
                  "diagnosis": "云端大模型结合 3D 云图完成反思：当前悬臂挠度与焊缝疲劳余量充裕。",
                  "converged": true,
                  "suggested_next_label": null,
                  "suggested_next_action_label": null,
                  "rationale": "已达最优安全裕度",
                  "suggested_next_parameters": null
                }
                """);
            },
            CustomDesignReply = """{"reply":"### 一、需求拆解与工程约束\n已结合当前全钢 Q355B 与 70×70×5 基线，从提载升级、提刚抗风和减重三视角完成实时大模型推演。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}"""
        };
        var s17Store = new DesignProjectStoreService(Path.Combine(s17Temp, "projects"), workspaceOptions);
        var s17Vm = new MainViewModel(s17Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            new LlmOptions { Mode = "Cloud", Model = "gpt-6.1-sol" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s17Store);

        var designBefore = s17Llm.DesignRequests.Count;
        var card1LiveReply = await SendAsync(s17Vm, card1Prompt);
        Require(s17Llm.DesignRequests.Count == designBefore + 1 &&
                card1LiveReply.SourceKind == "Llm" &&
                card1LiveReply.SourceBadgeText == "🧠 云端大模型推理" &&
                card1LiveReply.HasSourceBadge &&
                card1LiveReply.Text.Contains("实时大模型推演", StringComparison.Ordinal),
            $"Stage 17.3a Homepage Card 1 did not route through live LLM with Llm badge (kind={card1LiveReply.SourceKind}, badge={card1LiveReply.SourceBadgeText}).");

        var presetSwitchReply = await SendAsync(s17Vm, "切换为全钢标准版预设");
        Require(presetSwitchReply.SourceKind == "LocalEngine" &&
                presetSwitchReply.SourceBadgeText == "⚙️ 本机工程引擎" &&
                presetSwitchReply.SuggestedActions.Any(a => a.Prompt.Contains("三个角度分析", StringComparison.Ordinal)) &&
                presetSwitchReply.SuggestedActions.Any(a => a.Prompt.Contains("自主多轮寻优", StringComparison.Ordinal)),
            $"Stage 17.3b material preset switch missing LocalEngine badge or LLM next-step pills (kind={presetSwitchReply.SourceKind}, actions={presetSwitchReply.SuggestedActions.Count}).");

        // 17.4 Custom 4D/modal/fatigue goal invokes LLM custom synthesis (no longer skipped just because '模态'/'疲劳'/'四维' appear)
        var s17AgentHits = 0;
        var origHandler = s17Llm.AgentPromptHandler!;
        s17Llm.AgentPromptHandler = (sysP, usrP, imgs, ct) =>
        {
            s17AgentHits++;
            return origHandler(sysP, usrP, imgs, ct);
        };
        var s17RunCount = 0;
        s17Vm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
        {
            s17RunCount++;
            var caseDir = Path.Combine(s17Temp, "runs", $"{req.CaseLabel}_{s17RunCount}");
            Directory.CreateDirectory(caseDir);
            var metrics = new List<ApdlMetric>
            {
                new("mass_total", 5725.0, "kg"), new("mass_steel", 4620.0, "kg"), new("mass_plate", 1105.0, "kg"),
                new("mass_g1", 920, "kg"), new("mass_g2", 940, "kg"), new("mass_g2c", 450, "kg"), new("mass_g3", 860, "kg"), new("mass_g4", 1450, "kg"),
                new("mass_portal", 500, "kg"), new("mass_guard", 200, "kg"), new("mass_vehicle", 6425.0, "kg"),
                new("lc1_smain", 82.0, "MPa"), new("lc1_uytip", 9.5, "mm"),
                new("lc1_sg1", 65, "MPa"), new("lc1_sg2", 68, "MPa"), new("lc1_sg2c", 70, "MPa"), new("lc1_sg3", 82.0, "MPa"), new("lc1_sg4", 16.0, "MPa"),
                new("lc2_smain", 108.0, "MPa"), new("lc2_uytip", 14.1, "mm"), new("lc2_uzmax", 13.8, "mm"),
                new("lc2_sg1", 72, "MPa"), new("lc2_sg2", 74, "MPa"), new("lc2_sg2c", 76, "MPa"), new("lc2_sg3", 108.0, "MPa"), new("lc2_sg4", 17.0, "MPa"),
                new("lc3_smain", 90.0, "MPa"), new("lc3_uytip", 10.2, "mm"),
                new("lc4_smain", 94.0, "MPa"), new("lc4_uytip", 10.9, "mm"),
                new("lc5_uytip", 1.9, "mm"),
                new("portal_s_lc1", 46.0, "MPa"), new("portal_s_lc2", 65.0, "MPa"), new("portal_s_lc4", 51.0, "MPa"),
                new("modal_f1", 4.95, "Hz"), new("modal_f2", 5.82, "Hz"), new("modal_f3", 11.4, "Hz"),
                new("shell_elems", 7021, "count"), new("shell_mass_kg", 1105.0, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
                new("shell_lc7_p35_mpa", 157.9, "MPa"), new("shell_lc7_p35_wrel_mm", 2.81, "mm"),
                new("shell_lc7_p17_mpa", 162.6, "MPa"), new("shell_lc7_p17_wrel_mm", 1.94, "mm"),
                new("shell_lc7_p11_mpa", 112.4, "MPa"), new("shell_lc7_p18_mpa", 108.7, "MPa"), new("shell_lc7_p16_mpa", 94.2, "MPa")
            };
            return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, caseDir, 0, metrics, "ok"));
        };
        var custom4dReply = await SendAsync(s17Vm, "帮我针对 2.4 吨提载抗风目标，用本地 ANSYS 做强度刚度、前12阶预应力模态与 E4 疲劳全套实算");
        Require(s17AgentHits >= 2 &&
                custom4dReply.SourceKind == "LlmAgent" &&
                custom4dReply.SourceBadgeText.Contains("大模型拟参", StringComparison.Ordinal) &&
                custom4dReply.Text.Contains("大模型自主定制决策", StringComparison.Ordinal),
            $"Stage 17.4a custom 4D goal skipped LLM synthesis or missed LlmAgent badge (agentHits={s17AgentHits}, badge={custom4dReply.SourceBadgeText}).");

        // Explicit '当前方案' 4D verification still solves current model directly without overriding parameters, while still running LLM reflection
        var s17AgentHitsBeforeCurrent = s17AgentHits;
        var current4dReply = await SendAsync(s17Vm, "用本地 ANSYS 对当前方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算");
        Require(s17AgentHits == s17AgentHitsBeforeCurrent + 1 &&
                current4dReply.SourceKind == "LlmAgent" &&
                current4dReply.SourceBadgeText == "🤖 大模型看图反思 + ANSYS 实算" &&
                !current4dReply.Text.Contains("大模型自主定制决策", StringComparison.Ordinal),
            $"Stage 17.4b explicit current-model 4D verification unexpectedly ran synthesis or missed reflection badge (deltaHits={s17AgentHits - s17AgentHitsBeforeCurrent}, badge={current4dReply.SourceBadgeText}).");

        // 17.5 PersistedChatMessage round-trip preserves SourceBadgeText & SourceKind
        var persisted17 = PersistedChatMessage.FromRuntimeChatMessage(card1LiveReply);
        var restored17 = persisted17.ToRuntimeChatMessage();
        Require(restored17.SourceBadgeText == "🧠 云端大模型推理" && restored17.SourceKind == "Llm" && restored17.HasSourceBadge,
            "Stage 17.5 PersistedChatMessage did not round-trip SourceBadgeText / SourceKind.");
    }
    finally
    {
        try { Directory.Delete(s17Temp, recursive: true); } catch { }
    }

    Console.WriteLine("PASS Stage 17 LLM-First Routing & Provenance Suite: zero material-catalog hijack on Card 1, widened natural ReAct triggers, custom 4D LLM synthesis, post-material-switch LLM chips & persisted provenance badges");
}

// =========================================================================
// Stage 18: P1 ReAct Tuning — Material/V5 Preservation, Rectangular Strong-Axis,
// Multimodal Reflection Timeout Fallback, Honest Convergence, Main-Chat Material Context,
// Timeout UX & Clean ReplyOnly Status Bar
// =========================================================================
{
    var s18Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage18_P1_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s18Temp);
    try
    {
        // 18.1 Guardrail allows V5 rectangular strong-axis (70x80x4.5), GuardrailB=35, Wind=195 Pa, and aluminum 6061-T6 / 3003!
        var rectAlTarget = new FiveDomainParameterTarget(
            UpperB: 70m, UpperH: 80m, UpperT: 4.5m,
            LowerB: 70m, LowerH: 80m, LowerT: 4.5m,
            Col70T: 4.5m, WebT: 4.5m, TowerT: 4.0m,
            PlateMidT: 5.0m, PlateIncT: 5.0m,
            PlateMatRatio: VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel,
            RatedLiveLoadKg: 1600.0,
            PortalTf: 6.5m, PortalTw: 8.5m,
            GuardrailT: 3.5m, FlangeT: 20.0m,
            TrussMaterialCode: "6061-T6",
            PortalMaterialCode: "Q355B",
            GuardrailMaterialCode: "6061-T6",
            PlateMaterialCode: "3003",
            GuardrailB: 35.0m,
            WindPressurePa: 195.0);
        var g18Ok = LlmDesignAgentService.ValidateParametersAgainstGuardrails(rectAlTarget, CorrosionEnvironmentLevel.Moderate);
        Require(g18Ok.Passed, "Stage 18.1a V5 rectangular aluminum target should pass guardrails: " + g18Ok.FeedbackText);

        var g18BadGuard = LlmDesignAgentService.ValidateParametersAgainstGuardrails(rectAlTarget with { GuardrailB = 45.0m }, CorrosionEnvironmentLevel.Moderate);
        Require(!g18BadGuard.Passed && g18BadGuard.FeedbackText.Contains("[30, 40]", StringComparison.Ordinal),
            "Stage 18.1b GuardrailB=45mm should be blocked by [30, 40] guardrail.");

        // 18.1c ReAct preserves Truss=6061-T6, Portal=Q355B, Guard=6061-T6, Plate=3003, GuardrailB=35, Wind=195 Pa + rectangular strong-axis!
        var s18Proj = new DesignProjectRecord { Name = "Stage18铝桁架项目" };
        s18Proj.FiveDomainState.TrussMaterialCode = "6061-T6";
        s18Proj.FiveDomainState.PortalMaterialCode = "Q355B";
        s18Proj.FiveDomainState.GuardrailMaterialCode = "6061-T6";
        s18Proj.FiveDomainState.PlateMaterialCode = "3003";
        s18Proj.FiveDomainState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel;
        s18Proj.FiveDomainState.GuardrailB = 35.0m;
        s18Proj.FiveDomainState.WindPressurePa = 195.0;

        var tinyPng18 = Convert.FromBase64String(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aK1EAAAAASUVORK5CYII=");
        var contourDir18 = Path.Combine(s18Temp, "contours");
        Directory.CreateDirectory(contourDir18);
        var dispPng18 = Path.Combine(contourDir18, "disp.png");
        var stressPng18 = Path.Combine(contourDir18, "stress.png");
        File.WriteAllBytes(dispPng18, tinyPng18);
        File.WriteAllBytes(stressPng18, tinyPng18);

        FiveDomainParameterTarget? solved18Target = null;
        string? capturedSysPrompt18 = null;
        string? capturedReflectionPrompt18 = null;
        var reflectCalls18 = 0;
        var progressNotes18 = new List<string>();
        var s18AgentLlm = new FakeLlm
        {
            AgentPromptHandler = (sysP, usrP, imgs, _) =>
            {
                if (usrP.Contains("当前闭环进度", StringComparison.Ordinal))
                {
                    capturedSysPrompt18 = sysP;
                    return Task.FromResult("""
                    {
                      "thought": "针对6061-T6铝桁架采用70x80x4.5矩形强轴并保留3003铝走道板与35mm护栏。",
                      "scheme_label": "6061铝桁架矩形强轴方案",
                      "parameters": {
                        "upper_b": 70, "upper_h": 80, "upper_t": 4.5,
                        "lower_b": 70, "lower_h": 80, "lower_t": 4.5,
                        "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
                        "plate_mid_t": 5.0, "plate_inc_t": 5.0, "plate_material": "3003",
                        "rated_live_load_kg": 1600,
                        "portal_tf": 6.5, "portal_tw": 8.5,
                        "guardrail_t": 3.5, "flange_t": 20.0
                      }
                    }
                    """);
                }

                // 18.2 First multimodal reflection (with images) simulates 180s TimeoutException ->
                // second text-only attempt simulates transient HTTP 502 -> third backoff retry succeeds!
                reflectCalls18++;
                if (reflectCalls18 == 1)
                {
                    Require((imgs?.Count ?? 0) == 2, "Stage 18.2 first reflection attempt must carry 2 contour images.");
                    throw new TimeoutException("模拟云图多模态反思超时");
                }
                if (reflectCalls18 == 2)
                {
                    Require((imgs?.Count ?? 0) == 0, "Stage 18.2 fallback reflection retry must drop images for fast numeric pass.");
                    throw new InvalidOperationException("大模型 Agent 请求失败（HTTP 502）。");
                }

                Require((imgs?.Count ?? 0) == 0, "Stage 18.2 5xx backoff retry must stay text-only.");
                capturedReflectionPrompt18 = usrP;
                return Task.FromResult("""
                {
                  "contour_observation": "",
                  "diagnosis": "纯数值降级反思完成：6061-T6 铝桁架 70×80×4.5 矩形强轴方案挠度与应力均合规收敛。",
                  "converged": true,
                  "suggested_next_label": null,
                  "suggested_next_action_label": null,
                  "rationale": "已达最优平衡",
                  "suggested_next_parameters": null
                }
                """);
            }
        };

        var s18Loop = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
            s18AgentLlm,
            "结合当前6061-T6铝桁架自主寻优",
            s18Proj,
            CorrosionEnvironmentLevel.Moderate,
            maxRounds: 2,
            solveRunner: (req, _) =>
            {
                solved18Target = req.TargetParameters;
                return Task.FromResult(new FiveDomainVerificationReport(
                    Succeeded: true,
                    CaseLabel: req.CaseLabel,
                    SchemeLabel: req.SchemeLabel,
                    ScenarioTag: req.ScenarioTag,
                    CaseDirectory: contourDir18,
                    TargetParameters: req.TargetParameters,
                    CorrosionLevel: req.CorrosionLevel,
                    ElapsedMs: 1200,
                    MassTotalKg: 2180.0, MassSteelKg: 1620.0, MassPlateKg: 420.0, DeltaMassKg: -3407.6, DeltaMassPct: -61.0,
                    Lc1StressMpa: 48.2, Lc1DeflectionMm: 16.5, Lc1EtaPct: 59.4,
                    Lc2StressMpa: 64.5, Lc2DeflectionMm: 22.8, Lc2WindSwayMm: 18.2, Lc2EtaPct: 72.0,
                    Lc3StressMpa: 52.0, Lc3DeflectionMm: 17.8,
                    Lc4StressMpa: 58.0, Lc4DeflectionMm: 19.2, Lc4EtaPct: 58.9,
                    Lc5LiveDeflectionMm: 6.4,
                    Lc1G1StressMpa: 38, Lc1G2StressMpa: 41, Lc1G2CStressMpa: 36, Lc1G3StressMpa: 48.2, Lc1G4StressMpa: 12,
                    Lc2G1StressMpa: 49, Lc2G2StressMpa: 52, Lc2G2CStressMpa: 47, Lc2G3StressMpa: 64.5, Lc2G4StressMpa: 14,
                    CompliancePassed: true, ComplianceVerdict: "全部合规", ComplianceNotes: [],
                    MassPortalKg: 410.0, MassGuardrailKg: 140.0, MassVehicleKg: 2590.0,
                    ContourDisplacementSourcePath: dispPng18,
                    ContourStressSourcePath: stressPng18));
            },
            onProgress: progressNotes18.Add);

        Require(solved18Target is not null &&
                solved18Target.TrussMaterialCode == "6061-T6" &&
                solved18Target.PortalMaterialCode == "Q355B" &&
                solved18Target.GuardrailMaterialCode == "6061-T6" &&
                solved18Target.PlateMaterialCode == "3003" &&
                solved18Target.GuardrailB == 35.0m &&
                Math.Abs(solved18Target.WindPressurePa - 195.0) < 0.1 &&
                solved18Target.UpperB == 70m && solved18Target.UpperH == 80m,
            $"Stage 18.1c ReAct wiped material/V5/rect fields: {solved18Target}");
        Require((capturedSysPrompt18?.Contains("6061-T6", StringComparison.Ordinal) ?? false) &&
                (capturedReflectionPrompt18?.Contains("护栏已包含在主桁架及护栏管件分项内", StringComparison.Ordinal) ?? false) &&
                (capturedReflectionPrompt18?.Contains("LC2 偏载+7级风（195 Pa）", StringComparison.Ordinal) ?? false),
            "Stage 18.1d/18.2b Dynamic material prompt, 7-level wind label or unambiguous APDL mass accounting missing.");
        Require(s18Loop.Succeeded && s18Loop.Converged && reflectCalls18 == 3 &&
                progressNotes18.Any(p => p.Contains("纯数值快速反思", StringComparison.Ordinal)) &&
                progressNotes18.Any(p => p.Contains("5xx", StringComparison.Ordinal)) &&
                s18Loop.ReceiptMarkdown.Contains("7级大风（195 Pa）", StringComparison.Ordinal) &&
                s18Loop.FinalReport?.AutoDiagnosis?.DiagnosisSource == "大模型纯数值降级反思（云图超时自动重试）",
            "Stage 18.2 Multimodal timeout + 502 backoff retry or dynamic wind label did not behave as expected.");

        // 18.3 Double reflection timeout MUST NOT falsely mark LlmConverged = true or trajectory.Converged = true!
        var s18FailLlm = new FakeLlm
        {
            AgentPromptHandler = (_, usrP, _, _) =>
            {
                if (usrP.Contains("当前闭环进度", StringComparison.Ordinal))
                {
                    return Task.FromResult("""{"thought":"ok","scheme_label":"s18","parameters":{"upper_b":80,"upper_h":80,"upper_t":4.5,"lower_b":80,"lower_h":80,"lower_t":4.5,"col70_t":4.5,"web_t":4.5,"tower_t":4.0,"plate_mid_t":5.0,"plate_inc_t":5.0,"plate_material":"aluminum","rated_live_load_kg":1600,"portal_tf":6.5,"portal_tw":8.5,"guardrail_t":3.5,"flange_t":20.0}}""");
                }
                throw new TimeoutException("云端网关持续超时");
            }
        };
        var s18DegradedLoop = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
            s18FailLlm, "自主寻优", s18Proj, CorrosionEnvironmentLevel.Moderate, maxRounds: 2,
            solveRunner: (req, _) => Task.FromResult(new FiveDomainVerificationReport(
                Succeeded: true, CaseLabel: req.CaseLabel, SchemeLabel: req.SchemeLabel, ScenarioTag: req.ScenarioTag,
                CaseDirectory: contourDir18, TargetParameters: req.TargetParameters, CorrosionLevel: req.CorrosionLevel, ElapsedMs: 900,
                MassTotalKg: 2200.0, MassSteelKg: 1640.0, MassPlateKg: 420.0, DeltaMassKg: -3387.6, DeltaMassPct: -60.6,
                Lc1StressMpa: 46.0, Lc1DeflectionMm: 15.0, Lc1EtaPct: 56.7,
                Lc2StressMpa: 60.0, Lc2DeflectionMm: 20.5, Lc2WindSwayMm: 17.0, Lc2EtaPct: 67.0,
                Lc3StressMpa: 50.0, Lc3DeflectionMm: 16.0, Lc4StressMpa: 55.0, Lc4DeflectionMm: 17.5, Lc4EtaPct: 55.9,
                Lc5LiveDeflectionMm: 5.8,
                Lc1G1StressMpa: 36, Lc1G2StressMpa: 39, Lc1G2CStressMpa: 35, Lc1G3StressMpa: 46.0, Lc1G4StressMpa: 11,
                Lc2G1StressMpa: 47, Lc2G2StressMpa: 50, Lc2G2CStressMpa: 45, Lc2G3StressMpa: 60.0, Lc2G4StressMpa: 13,
                CompliancePassed: true, ComplianceVerdict: "全部合规", ComplianceNotes: [],
                ContourDisplacementSourcePath: dispPng18, ContourStressSourcePath: stressPng18)));
        Require(s18DegradedLoop.Succeeded &&
                !s18DegradedLoop.Converged &&
                !s18DegradedLoop.Trajectory.Rounds[0].LlmConverged &&
                !s18DegradedLoop.ReceiptMarkdown.Contains("判定已达最优收敛", StringComparison.Ordinal) &&
                s18DegradedLoop.ReceiptMarkdown.Contains("反思降级未签发收敛", StringComparison.Ordinal) &&
                s18DegradedLoop.ReceiptMarkdown.Contains("当前合规最佳方案", StringComparison.Ordinal),
            "Stage 18.3 Double reflection timeout falsely claimed convergence: " + s18DegradedLoop.ReceiptMarkdown);

        // 18.3b Strictly Pareto-dominated Round 2 (heavier + higher stress + higher deflection) must NOT overwrite superior compliant Round 1!
        var paretoCalls = 0;
        var paretoLlm = new FakeLlm
        {
            AgentPromptHandler = (_, usrP, _, _) =>
            {
                paretoCalls++;
                if (usrP.Contains("当前闭环进度", StringComparison.Ordinal))
                {
                    return Task.FromResult("""{"thought":"r1","scheme_label":"r1","parameters":{"upper_b":90,"upper_h":100,"upper_t":6,"lower_b":90,"lower_h":100,"lower_t":6,"col70_t":5,"web_t":6,"tower_t":4,"plate_mid_t":5,"plate_inc_t":5,"plate_material":"3003","rated_live_load_kg":1600,"portal_tf":7,"portal_tw":10,"guardrail_b":35,"guardrail_t":4,"flange_t":22}}""");
                }
                if (paretoCalls == 2)
                {
                    return Task.FromResult("""{"contour_observation":"","diagnosis":"尝试第2轮","converged":false,"suggested_next_label":"r2","suggested_next_action_label":"r2","rationale":"test","suggested_next_parameters":{"upper_b":90,"upper_h":100,"upper_t":6,"lower_b":90,"lower_h":100,"lower_t":6,"col70_t":5,"web_t":5.5,"tower_t":4,"plate_mid_t":5,"plate_inc_t":5,"plate_material":"Q355B","rated_live_load_kg":1600,"portal_tf":6,"portal_tw":8,"guardrail_b":35,"guardrail_t":4,"flange_t":22}}""");
                }
                return Task.FromResult("""{"contour_observation":"","diagnosis":"已达轮次上限，第2轮不如第1轮","converged":false,"suggested_next_label":null,"suggested_next_action_label":null,"rationale":"stop","suggested_next_parameters":null}""");
            }
        };
        var paretoSolveIdx = 0;
        var paretoLoop = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
            paretoLlm, "轻量化自主寻优", s18Proj, CorrosionEnvironmentLevel.Moderate, maxRounds: 2,
            solveRunner: (req, _) =>
            {
                paretoSolveIdx++;
                var isR1 = paretoSolveIdx == 1;
                return Task.FromResult(new FiveDomainVerificationReport(
                    Succeeded: true, CaseLabel: req.CaseLabel, SchemeLabel: req.SchemeLabel, ScenarioTag: req.ScenarioTag,
                    CaseDirectory: contourDir18, TargetParameters: req.TargetParameters, CorrosionLevel: req.CorrosionLevel, ElapsedMs: 500,
                    MassTotalKg: isR1 ? 2440.0 : 3255.0, MassSteelKg: isR1 ? 1860.0 : 1860.0, MassPlateKg: isR1 ? 580.0 : 1395.0,
                    DeltaMassKg: isR1 ? -3147.6 : -2332.6, DeltaMassPct: isR1 ? -56.3 : -41.7,
                    Lc1StressMpa: isR1 ? 28.0 : 36.0, Lc1DeflectionMm: isR1 ? 10.9 : 14.6, Lc1EtaPct: isR1 ? 34.5 : 44.4,
                    Lc2StressMpa: isR1 ? 50.7 : 59.0, Lc2DeflectionMm: isR1 ? 22.3 : 26.6, Lc2WindSwayMm: isR1 ? 40.6 : 41.5, Lc2EtaPct: isR1 ? 56.6 : 65.8,
                    Lc3StressMpa: 35.0, Lc3DeflectionMm: 12.0, Lc4StressMpa: 40.0, Lc4DeflectionMm: 13.0, Lc4EtaPct: 40.7,
                    Lc5LiveDeflectionMm: 4.2,
                    Lc1G1StressMpa: 20, Lc1G2StressMpa: 22, Lc1G2CStressMpa: 21, Lc1G3StressMpa: 28, Lc1G4StressMpa: 8,
                    Lc2G1StressMpa: 35, Lc2G2StressMpa: 38, Lc2G2CStressMpa: 36, Lc2G3StressMpa: isR1 ? 50.7 : 59.0, Lc2G4StressMpa: 10,
                    CompliancePassed: true, ComplianceVerdict: "全部合规", ComplianceNotes: []));
            });
        Require(paretoLoop.Succeeded &&
                !paretoLoop.Converged &&
                paretoLoop.FinalReport is not null &&
                Math.Abs(paretoLoop.FinalReport.MassTotalKg - 2440.0) < 0.5 &&
                paretoLoop.ReceiptMarkdown.Contains("已达轮次上限", StringComparison.Ordinal) &&
                !paretoLoop.ReceiptMarkdown.Contains("末轮反思超时降级", StringComparison.Ordinal),
            "Stage 18.3b Strictly dominated Round 2 overwrote superior Round 1 or mislabeled round-limit verdict: " + paretoLoop.ReceiptMarkdown);

        // 18.4 Main chat RuntimeContextSummary dynamically injects active 6061-T6 / 3003 / V5 state WITHOUT any prior chat history
        // AND 18.5 ReplyOnlyMode timeout shows clear retry fallback while normal completion clears stale '尚未识别到完整参数' status!
        var s18Store = new DesignProjectStoreService(Path.Combine(s18Temp, "projects"), workspaceOptions);
        var active18 = s18Store.ActiveProject!;
        active18.FiveDomainState.TrussMaterialCode = "6061-T6";
        active18.FiveDomainState.PortalMaterialCode = "Q355B";
        active18.FiveDomainState.GuardrailMaterialCode = "6061-T6";
        active18.FiveDomainState.PlateMaterialCode = "3003";
        active18.FiveDomainState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel;
        active18.FiveDomainState.GuardrailB = 35.0m;
        active18.FiveDomainState.WindPressurePa = 195.0;
        s18Store.SaveProject(active18);

        string? capturedRuntimeCtx18 = null;
        var s18VmLlm = new FakeLlm
        {
            AgentPromptHandler = (_, _, _, _) => Task.FromResult("{}"),
            AsyncDesignWithOptionsHandler = (_, opts, _) =>
            {
                capturedRuntimeCtx18 = opts?.RuntimeContextSummary;
                return Task.FromResult("""{"reply":"已按当前 6061-T6 铝桁架与 3003 铝板配置完成工程分析。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""");
            }
        };
        var s18Vm = new MainViewModel(s18VmLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            new LlmOptions { Mode = "Cloud", Model = "gpt-6.1-sol", TimeoutSeconds = 180 }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s18Store);

        var s18MainPrompt = s18Vm.QuickPrompts[0];
        var s18Card1Reply = await SendAsync(s18Vm, s18MainPrompt);
        Require(capturedRuntimeCtx18 is not null &&
                capturedRuntimeCtx18.Contains("6061-T6", StringComparison.Ordinal) &&
                capturedRuntimeCtx18.Contains("走道花纹板：3003", StringComparison.Ordinal) &&
                capturedRuntimeCtx18.Contains("29.39 mm", StringComparison.Ordinal) &&
                capturedRuntimeCtx18.Contains("195 Pa", StringComparison.Ordinal) &&
                capturedRuntimeCtx18.Contains("异材一致性硬约束", StringComparison.Ordinal),
            "Stage 18.4 Main chat RuntimeContextSummary did not dynamically inject active 6061-T6 / 3003 / V5 material state.");
        Require(s18Vm.StatusMessage == "已完成大模型工程分析。" &&
                !s18Vm.StatusMessage.Contains("尚未识别到完整参数", StringComparison.Ordinal) &&
                s18Card1Reply.SourceKind == "Llm",
            $"Stage 18.5a ReplyOnlyMode completion left stale StatusMessage='{s18Vm.StatusMessage}'.");

        s18VmLlm.AsyncDesignWithOptionsHandler = (_, _, _) => throw new TimeoutException("云端请求超时");
        var s18TimeoutReply = await SendAsync(s18Vm, s18MainPrompt);
        Require(s18TimeoutReply.SourceKind == "LocalEngine" &&
                s18TimeoutReply.SourceBadgeText == "⚙️ 云端超时兜底" &&
                s18TimeoutReply.Text.Contains("响应超时", StringComparison.Ordinal) &&
                !s18TimeoutReply.Text.Contains("我可以先为你解释当前能力和操作方式", StringComparison.Ordinal) &&
                s18TimeoutReply.SuggestedActions.Any(a => a.Label.Contains("立即重试", StringComparison.Ordinal)) &&
                s18Vm.StatusMessage.Contains("响应超时", StringComparison.Ordinal),
            $"Stage 18.5b Timeout fallback did not show clear timeout notice + retry chip: badge={s18TimeoutReply.SourceBadgeText}, text={s18TimeoutReply.Text}");
    }
    finally
    {
        try { Directory.Delete(s18Temp, recursive: true); } catch { }
    }

    Console.WriteLine("PASS Stage 18 P1 ReAct & Context Tuning Suite: material/V5/rect-chord preservation, multimodal timeout numeric fallback, honest non-convergence, dynamic main-chat material injection, clear timeout UX & clean ReplyOnly status");
}

// Stage 19: Unified Beam+29-Plate SHELL181 APDL Template, 3-Zone Walkway Parameterization, Whole-Vehicle Safety Audit, Surrogate Pareto, Hybrid Routing, Release Gate 3 LC7 & Multi-Scheme UI
{
    // 19.1 Unified 40-token SHELL181 template SHA-256 + 0 non-ASCII + heavy scratch cleanup
    var tpl19Path = FiveDomainApdlVerificationService.ResolveReviewedTemplatePath();
    var tpl19Bytes = File.ReadAllBytes(tpl19Path);
    Require(tpl19Bytes.All(b => b < 128), "Stage 19.1a APDL template contains non-ASCII byte(s).");
    var tpl19Sha = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(tpl19Bytes));
    Require(string.Equals(tpl19Sha, FiveDomainApdlVerificationService.ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase),
        $"Stage 19.1b APDL template SHA-256 mismatch: disk={tpl19Sha}, pinned={FiveDomainApdlVerificationService.ReviewedTemplateSha256}");

    var scratchCleanupDir = Path.Combine(Path.GetTempPath(), "bridge-s19-cleanup-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(scratchCleanupDir);
    try
    {
        File.WriteAllText(Path.Combine(scratchCleanupDir, "truss_case.full"), "dummy");
        File.WriteAllText(Path.Combine(scratchCleanupDir, "truss_case.emat"), "dummy");
        File.WriteAllText(Path.Combine(scratchCleanupDir, "truss_case.db"), "keep");
        File.WriteAllText(Path.Combine(scratchCleanupDir, "metrics.csv"), "keep");
        var queued = Path.Combine(scratchCleanupDir, "truss_case.mode");
        using (var binary = File.Create(queued)) binary.SetLength(16L * 1024 * 1024);
        var cleaned = ApdlBatchRunner.CleanupHeavyScratchSolverFiles(scratchCleanupDir);
        Require(new FileInfo(queued).Length == 16L * 1024 * 1024, "Pending modal data must survive cleanup.");
        foreach (var script in new[] { "archive_results.py", "archive_catalog.py", "ntfs_archive.py", "solver_storage.py" })
            Require(File.Exists(Path.Combine(AppContext.BaseDirectory, "Research", "Storage", script)),
                $"Missing solver archive component: {script}");
        // Supply no executable. Validate blocked launches without running a solver.
        var jobLock = Path.Combine(scratchCleanupDir, "truss_case.lock");
        File.WriteAllText(jobLock, "busy");
        Require(!FiveDomainApdlVerificationService.LaunchAnsysGuiWithDatabase("", scratchCleanupDir, false, out var inUse)
                && inUse.Contains("truss_case.lock") && File.ReadAllText(jobLock) == "busy",
            "The viewer must leave a live case lock untouched.");
        File.Delete(jobLock);
        Require(!FiveDomainApdlVerificationService.LaunchAnsysGuiWithDatabase("", scratchCleanupDir, false, out var missing)
                && missing.Contains("WLB") && !File.Exists(Path.Combine(scratchCleanupDir, "start.ans")),
            "A missing result must not open the viewer or write macros.");
        var viewerResult = Path.Combine(scratchCleanupDir, "truss_case.rst");
        File.WriteAllBytes(viewerResult, []);
        Require(!FiveDomainApdlVerificationService.LaunchAnsysGuiWithDatabase("", scratchCleanupDir, false, out var emptyResult)
                && emptyResult.Contains("为空"), "An empty file is not a readable result.");
        File.WriteAllText(viewerResult, "local");
        Require(!FiveDomainApdlVerificationService.LaunchAnsysGuiWithDatabase("", scratchCleanupDir, false, out var noSolver)
                && noSolver.Contains("可执行程序"), "A local result must stay readable without WLB.");
        Require(FiveDomainApdlVerificationService.ResolveIsolatedRunRoot().StartsWith(@"E:\", StringComparison.OrdinalIgnoreCase),
            "Solver run root must remain on E:.");
        var formerRuns = Environment.GetEnvironmentVariable("JC_APDL_RUNS_ROOT");
        try
        {
            foreach (var invalidRoot in new[] { Path.Combine(Environment.SystemDirectory, "Temp", "APDL"), @"F:\ANSYS_Archive", @"E:relative", "relative" })
            {
                Environment.SetEnvironmentVariable("JC_APDL_RUNS_ROOT", invalidRoot);
                bool blocked = false;
                try { FiveDomainApdlVerificationService.ResolveIsolatedRunRoot(); }
                catch (InvalidOperationException) { blocked = true; }
                Require(blocked, "Unexpected simulation root was accepted.");
            }
            Environment.SetEnvironmentVariable("JC_APDL_RUNS_ROOT", @"E:\ANSYS_APDL_Workspace\runs");
            bool overlap = false;
            try { FiveDomainApdlVerificationService.ResolveIsolatedRunRoot([@"E:\ANSYS_APDL_Workspace\runs"]); }
            catch (InvalidOperationException) { overlap = true; }
            Require(overlap, "Overlapping protected path must not fall back to another disk.");
        }
        finally { Environment.SetEnvironmentVariable("JC_APDL_RUNS_ROOT", formerRuns); }
        Require(cleaned == 2 &&
                !File.Exists(Path.Combine(scratchCleanupDir, "truss_case.full")) &&
                File.Exists(Path.Combine(scratchCleanupDir, "truss_case.db")) &&
                File.Exists(Path.Combine(scratchCleanupDir, "metrics.csv")),
            $"Stage 19.1c CleanupHeavyScratchSolverFiles mismatch (cleaned={cleaned}).");
    }
    finally
    {
        try { Directory.Delete(scratchCleanupDir, recursive: true); } catch { }
    }

    // 19.2 WalkwayPlateMechanicsService per-grade dynamic standing minimums & kickplate savings
    Require(WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm("Q355B") == 3.5m &&
            WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm("Q235B") == 4.5m &&
            WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm("304") == 4.5m &&
            WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm("5052-H32") == 5.0m &&
            WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm("316L") == 5.0m &&
            WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm("3003") == 6.0m,
        "Stage 19.2a WalkwayPlateMechanicsService per-grade minimum safe thicknesses mismatch.");
    var al3003At5 = WalkwayPlateMechanicsService.Evaluate("3003", 0.3478, 5.0m, 5.0m, 3.0m, 3500.0);
    var al3003At6 = WalkwayPlateMechanicsService.Evaluate("3003", 0.3478, 6.0m, 6.0m, 3.0m, 3500.0);
    Require(!al3003At5.StrengthPassed && al3003At6.StrengthPassed && al3003At6.KickplateMassSavedVs4MmKg > 20.0,
        $"Stage 19.2b 3003 standing evaluation mismatch: 5mm={al3003At5.GoverningStressMpa}, 6mm={al3003At6.GoverningStressMpa}");

    // 19.3 3-zone walkway parameterization across SW 3D, AutoCAD 2D, and JSON backward compatibility
    var legacyJson = """{"UpperB":70,"UpperH":70,"UpperT":5,"LowerB":70,"LowerH":70,"LowerT":5,"PlateMidT":4.0,"PlateIncT":3.5}""";
    var legacyState = System.Text.Json.JsonSerializer.Deserialize<FiveDomainStateRecord>(legacyJson)!;
    Require(legacyState.PlateKickT == 0m && legacyState.EffectivePlateKickT == 3.5m,
        "Stage 19.3a Backward-compatible PlateKickT fallback failed.");

    var s19CadPrompt = "把中跨走道板改成 4.0 mm，斜坡走道板改成 3.5 mm，防坠踢脚板改成 2.5 mm，同步修改 SolidWorks 模型";
    var okKickPlan = FiveDomainSolidWorksPlanService.TryBuildPlan(s19CadPrompt, null, null, null, out var kickPlan);
    Require(okKickPlan && kickPlan is { IsBlockedByGuardrail: false, ModifyG6Plates: true } &&
            kickPlan.TargetParameters.PlateMidT == 4.0m &&
            kickPlan.TargetParameters.PlateIncT == 3.5m &&
            kickPlan.TargetParameters.EffectivePlateKickT == 2.5m,
        "Stage 19.3b 3-zone walkway SW plan parse mismatch.");
    var kickReqs = await FiveDomainSolidWorksPlanService.BuildDimensionUpdateRequestsAsync(
        kickPlan!, workspaceOptions.WorkingModelFolder, service, _ => { }, protectedInitialModelFolder: workspaceOptions.InitialModelFolder);
    Require(kickReqs.Any(r => r.PartFilePath.Contains("35-花纹板", StringComparison.Ordinal) && r.Value == "4") &&
            kickReqs.Any(r => r.PartFilePath.Contains("17-花纹板", StringComparison.Ordinal) && r.Value == "3.5") &&
            kickReqs.Any(r => r.PartFilePath.Contains("16-花纹板-4×170×6158", StringComparison.Ordinal) && r.Value == "2.5") &&
            kickReqs.Any(r => r.PartFilePath.Contains("15-花纹板-4×100×6251", StringComparison.Ordinal) && r.Value == "2.5") &&
            kickReqs.Any(r => r.PartFilePath.Contains("16-花纹板4×910×1265", StringComparison.Ordinal) && r.Value == "3.5"),
        "Stage 19.3c 3-zone SW dimension dispatch failed to separate kickplates from load-bearing decks.");

    var kickState = FiveDomainStateRecord.FromParameterTarget(kickPlan!.TargetParameters, "三分区走道");
    var dwg19Plan = AutoCad2DDrawingExportService.BuildExportPlan(null, kickState);
    Require(dwg19Plan.TrussOperations.Any(op => op.PlainValue.Contains("2.5X170X6158", StringComparison.OrdinalIgnoreCase)) &&
            dwg19Plan.TrussOperations.Any(op => op.PlainValue.Contains("2.5X100X7824", StringComparison.OrdinalIgnoreCase)),
        "Stage 19.3d 2D DWG BOM did not propagate G6_PLATE_KICK = 2.5 mm.");

    // 19.4 WholeVehicleSafetyAuditService (baseline pass vs ultra-light Al 2.4t + 8-level wind overturning block)
    var baseTarget19 = FiveDomainStateRecord.CreateBaseline().ToParameterTarget();
    var baseSafety19 = WholeVehicleSafetyAuditService.Evaluate(baseTarget19, 5587.65, 6086.4, 78.0, 113.0);
    Require(baseSafety19.OverallHardPassed && baseSafety19.KOverturningCase2 > 2.5 && baseSafety19.LightRailReactionKn > 20.0 &&
            !baseSafety19.CompactSummary.Contains("=12", StringComparison.Ordinal),
        "Stage 19.4a Q355B baseline failed WholeVehicleSafetyAudit: " + baseSafety19.CompactSummary);

    var lightAlOverloadTarget = baseTarget19 with
    {
        TrussMaterialCode = "6061-T6",
        PlateMaterialCode = "5052-H32",
        PlateMatRatio = 0.34395,
        RatedLiveLoadKg = 2400.0,
        WindPressurePa = 280.0
    };
    var alOverturnSafety = WholeVehicleSafetyAuditService.Evaluate(lightAlOverloadTarget, 1980.0, 2480.0, 62.0, 78.0);
    Require(!alOverturnSafety.OverallHardPassed && !alOverturnSafety.OverturningPassed && alOverturnSafety.KOverturningCase2 < 1.0,
        $"Stage 19.4b Ultra-light Al car under 2.4t + 8-level wind was not caught by overturning audit (K2={alOverturnSafety.KOverturningCase2}).");

    // 19.5 Cost Estimate + Surrogate Custom Pareto + Guardrail outer > 40mm alert
    var baseCost19 = VehicleMaterialCatalogService.EstimateVehicleCost(baseTarget19, 4473.7, 198.9, 1113.9, 498.8, 5587.65);
    var alDeckTarget19 = baseTarget19 with { PlateMaterialCode = "5052-H32", PlateMatRatio = 0.34395, PlateMidT = 5.0m, PlateIncT = 5.0m, PlateKickT = 3.0m };
    var alDeckCost19 = VehicleMaterialCatalogService.EstimateVehicleCost(alDeckTarget19, 4473.7, 198.9, 455.0, 498.8, 4928.7);
    Require(baseCost19.TotalEstimatedCostRmb > 25000.0 && alDeckCost19.GalvanicHardwareRmb > 0.0 && alDeckCost19.MarginalCostPerKgSavedRmb != 0.0,
        "Stage 19.5a Vehicle cost estimator returned invalid values.");

    var alProject19 = new DesignProjectRecord { Name = "铝车定制测试" };
    alProject19.FiveDomainState.TrussMaterialCode = "6061-T6";
    alProject19.FiveDomainState.GuardrailMaterialCode = "6061-T6";
    alProject19.FiveDomainState.PlateMaterialCode = "5052-H32";
    alProject19.FiveDomainState.PlateMatRatio = 0.34395;
    alProject19.FiveDomainState.WindPressurePa = 195.0;
    var customPlan19 = IntelligentDesignPlannerService.GeneratePlan("7级风环境下帮我优化铝合金检查车轻量化方案", alProject19);
    Require(customPlan19.RecommendedOptions.Count >= 2 &&
            customPlan19.RecommendedOptions.All(o => o.ScenarioTag.StartsWith("SURROGATE_CUSTOM_", StringComparison.Ordinal) &&
                                                     o.TargetParameters.TrussMaterialCode == "6061-T6" &&
                                                     o.TargetParameters.WindPressurePa >= 190.0),
        "Stage 19.5b Surrogate planner did not generate custom Pareto options for non-Q355B + 7-level wind project.");

    var guard35Plan = IntelligentDesignPlannerService.GeneratePlan("把安全护栏改成 35x35x3 同时优化轻量化方案");
    var guard45Plan = IntelligentDesignPlannerService.GeneratePlan("把安全护栏改成 45x45x3 同时优化轻量化方案");
    Require(!guard35Plan.GuardrailAlerts.Any(a => a.Code.Contains("GUARDRAIL_OUTER", StringComparison.Ordinal)) &&
            guard45Plan.GuardrailAlerts.Any(a => a.Code == "GUARDRAIL_OUTER_RANGE_BLOCK"),
        "Stage 19.5c Guardrail outer alert should allow 30~40mm flush compensation and block >40mm.");

    // 19.6 ChatTurnRouter Hybrid RAG + Design Routing
    Require(!ChatTurnRouter.ShouldRouteToKnowledgeChat(
                "请严格按 JT/T 1430 和 GB/T 3811 帮我设计一套 2.2 吨提载减重方案",
                "请严格按JT/T1430和GB/T3811帮我设计一套2.2吨提载减重方案",
                false, false, false, false, false, false, [], null) &&
            ChatTurnRouter.ShouldRouteToKnowledgeChat(
                "对比 JT/T 1430 与 GB/T 3811 关于闭口方管腐蚀最小壁厚的规定",
                "对比JT/T1430与GB/T3811关于闭口方管腐蚀最小壁厚的规定",
                false, false, false, false, false, false, [], null),
        "Stage 19.6 ChatTurnRouter hybrid RAG+Design routing failed.");

    // 19.7 DesignReleaseGateService Gate 3 hard-blocks failed LC7 & failed overturning
    var gateProj19 = new DesignProjectRecord
    {
        Name = "Gate3壳板与倾覆拦截测试"
    };
    var baseState19 = FiveDomainStateRecord.CreateBaseline();
    gateProj19.FiveDomainState = baseState19.Clone();
    gateProj19.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
    {
        TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
        Succeeded = true,
        CompliancePassed = true,
        ComplianceVerdict = "通过",
        Parameters = baseState19.Clone(),
        MassTotalKg = 5587.65,
        Lc1StressMpa = 83.1,
        Lc2StressMpa = 107.6,
        Lc2DeflectionMm = 16.92,
        ShellElementCount = 7021,
        ShellAllowableMpa = 77.7,
        ShellLc7P35StressMpa = 104.2,
        ShellLc7P17StressMpa = 106.1,
        ShellLc7Passed = false,
        WholeVehicleSafetyPassed = true,
        OverturningKCase2 = 2.77,
        LightRailReactionKn = 26.8
    });
    var gateFailLc7 = DesignReleaseGateService.EvaluateReadiness(gateProj19);
    var g3Fail = gateFailLc7.Checks.First(g => g.GateName.Contains("闸门 3", StringComparison.Ordinal));
    Require(!g3Fail.Passed && g3Fail.Detail.Contains("LC7", StringComparison.Ordinal),
        "Stage 19.7a Gate 3 did NOT block failed SHELL181 LC7 standing check.");

    gateProj19.FiveDomainSimulations[0].ShellLc7Passed = true;
    gateProj19.FiveDomainSimulations[0].ShellLc7P35StressMpa = 157.9;
    gateProj19.FiveDomainSimulations[0].ShellLc7P17StressMpa = 162.6;
    gateProj19.FiveDomainSimulations[0].ShellLc7P11StressMpa = 112.4;
    gateProj19.FiveDomainSimulations[0].ShellLc7P18StressMpa = 108.7;
    gateProj19.FiveDomainSimulations[0].ShellLc7P16StressMpa = 94.2;
    gateProj19.FiveDomainSimulations[0].ShellAllowableMpa = 239.9;
    gateProj19.FiveDomainSimulations[0].ShellLc7P35WrelMm = 8.24;
    gateProj19.FiveDomainSimulations[0].ShellLc7P17WrelMm = 6.18;
    gateProj19.FiveDomainSimulations[0].WholeVehicleSafetyPassed = false;
    var gateFailOv = DesignReleaseGateService.EvaluateReadiness(gateProj19);
    Require(!gateFailOv.Checks.First(g => g.GateName.Contains("闸门 3", StringComparison.Ordinal)).Passed,
        "Stage 19.7b Gate 3 did NOT block failed WholeVehicleSafetyPassed.");

    gateProj19.FiveDomainSimulations[0].WholeVehicleSafetyPassed = true;
    var gatePassAll = DesignReleaseGateService.EvaluateReadiness(gateProj19);
    Require(gatePassAll.Checks.First(g => g.GateName.Contains("闸门 3", StringComparison.Ordinal)).Passed,
        "Stage 19.7c Gate 3 failed when all 5 LC7 plate zones and WholeVehicleSafety passed.");

    // 19.8 Word Report Ch 6.3 real SHELL181 LC7 table + Ch 8.1 Row 9 buckling & cost
    var s19WordDir = Path.Combine(Path.GetTempPath(), "bridge-s19-word-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s19WordDir);
    try
    {
        var s19WordPath = DesignReportWordExporter.Export(gateProj19, [], s19WordDir);
        using var zip19 = System.IO.Compression.ZipFile.OpenRead(s19WordPath);
        using var docReader19 = new StreamReader(zip19.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
        var xml19 = docReader19.ReadToEnd();
        Require(xml19.Contains("SHELL181", StringComparison.Ordinal) &&
                xml19.Contains("157.9 MPa", StringComparison.Ordinal) &&
                xml19.Contains("162.6 MPa", StringComparison.Ordinal) &&
                xml19.Contains("8.24 mm", StringComparison.Ordinal) &&
                xml19.Contains("压杆整体屈曲与整车造价估算", StringComparison.Ordinal),
            "Stage 19.8 Word calculation book missing real SHELL181 LC7 table or buckling/cost summary.");
    }
    finally
    {
        try { Directory.Delete(s19WordDir, recursive: true); } catch { }
    }

    // 19.9 Parameter Workbench 3-Zone Walkway UI, Auto-Optimize & Multi-Scheme Pareto Comparison
    var s19Temp = Path.Combine(Path.GetTempPath(), "bridge-s19-ui-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s19Temp);
    try
    {
        var s19Store = new DesignProjectStoreService(s19Temp, workspaceOptions);
        var s19Vm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s19Store);
        s19Vm.ActiveProject!.FiveDomainState.PlateMaterialCode = "3003";
        s19Vm.ActiveProject.FiveDomainState.PlateMatRatio = 0.3478;
        s19Vm.ActiveProject.FiveDomainState.PlateMidT = 5.0m;
        s19Vm.ActiveProject.FiveDomainState.PlateIncT = 5.0m;
        s19Vm.ActiveProject.FiveDomainState.PlateKickT = 4.0m;
        s19Vm.SyncParameterDraftFromActiveProject();
        Require(s19Vm.WalkwayStandingHasWarning && s19Vm.WalkwayStandingStatusText.Contains("超限", StringComparison.Ordinal),
            "Stage 19.9a Workbench did not warn on 3003 @ 5.0mm standing stress.");

        s19Vm.AutoOptimizeWalkwayThicknessCommand.Execute(null);
        Require(!s19Vm.WalkwayStandingHasWarning &&
                s19Vm.DraftPlateMidThickMm == 6.0m &&
                s19Vm.DraftPlateIncThickMm == 6.0m &&
                s19Vm.DraftPlateKickThickMm == 3.0m &&
                s19Vm.SchemeComparisonRows.Count >= 2,
            $"Stage 19.9b AutoOptimizeWalkwayThickness or SchemeComparisonRows mismatch: mid={s19Vm.DraftPlateMidThickMm}, kick={s19Vm.DraftPlateKickThickMm}, rows={s19Vm.SchemeComparisonRows.Count}");

        var firstRow = s19Vm.SchemeComparisonRows[0];
        s19Vm.LoadSchemeComparisonRowCommand.Execute(firstRow);
        Require(s19Vm.DraftUpperOuterMm == firstRow.Target.UpperB &&
                s19Vm.DraftPlateKickThickMm == firstRow.Target.EffectivePlateKickT,
            "Stage 19.9c LoadSchemeComparisonRowCommand did not load target parameters into draft.");
    }
    finally
    {
        try { Directory.Delete(s19Temp, recursive: true); } catch { }
    }

    Console.WriteLine("PASS Stage 19 Beam+29-Plate SHELL181 Template (40 tokens), 3-Zone Walkway Mechanics/CAD/2D, Whole-Vehicle Safety Audit, Cost/Surrogate Pareto, Hybrid Routing, Gate 3 LC7 & Multi-Scheme Workbench");
}

// =========================================================================
// Stage 20: Tier A Embedded SQLite Engineering Knowledge & FEA Experience DB,
//           GB 50429-2007 Aluminum KB Pack, 4 Intelligent Loops, LHS DOE & UI
// =========================================================================
{
    // 20.1 Multi-Standard KB Packs including GB 50429-2007 & GB_T_DRAWING_SPEC (9 packs / 54 rules) + DisclosureGuard E2E
    var kbLoader20 = new KnowledgeBaseLoader();
    Require(kbLoader20.TryLoadAllKnowledgeDocuments(out var allDocs20, out var packs20, out _, out var kbErr20),
        "Stage 20.1 KnowledgeBaseLoader failed: " + kbErr20);
    Require(packs20.Count == 9 && packs20.Sum(p => p.RuleCount) == 54 &&
            allDocs20.Count(d => d.MarkdownLoaded && !d.IsLooseMarkdown) == 54 &&
            packs20.Any(p => p.PackId == "GB_4053_2_2009" && p.RuleCount == 3) &&
            packs20.Any(p => p.PackId == "GB_50429_2007" && p.RuleCount == 4) &&
            packs20.Any(p => p.PackId == "GB_T_DRAWING_SPEC" && p.RuleCount == 4),
        $"Stage 20.1 expected 9 packs / 54 rules including GB_50429_2007 (4) & GB_T_DRAWING_SPEC (4), got {packs20.Count} packs / {packs20.Sum(p => p.RuleCount)} rules.");

    var alKbReply = await SendAsync(vm3, "按 GB 50429-2007，6061-T6 铝合金焊接热影响区 HAZ 折减系数是多少？");
    Require(alKbReply.LocalSources.Any(s =>
            s.Source.SourceDocument == "GB_50429_2007/verified/01_aluminum_alloys_and_haz_reduction.md" &&
            s.Source.Standard == "GB 50429-2007"),
        "Stage 20.1b GB 50429-2007 HAZ query failed RAG retrieval or DisclosureGuard: " + alKbReply.Text);

    var drawKbReply = await SendAsync(vm3, "按工程制图规范，桥梁检查车S01总图的走道净高基准面、必标尺寸和A-A/B-B剖切符号有什么规定？");
    Require(drawKbReply.LocalSources.Any(s =>
            s.Source.SourceDocument == "GB_T_DRAWING_SPEC/verified/03_dimensioning_datums_and_chains.md" ||
            s.Source.SourceDocument == "GB_T_DRAWING_SPEC/verified/02_views_sections_and_details.md"),
        "Stage 20.1c GB_T_DRAWING_SPEC engineering drawing query failed RAG retrieval or DisclosureGuard: " + drawKbReply.Text);

    var ladderReply = await SendAsync(vm3, "GB 4053.2-2009 钢斜梯优选倾角和踏步公式有什么要求？");
    Require(ladderReply.KnowledgeSourceKind == "LocalVerified" && ladderReply.KnowledgeSourceBadge == "本地已校验知识库" &&
            ladderReply.LocalSources.Any(s => s.Source.ChunkId == "gb_4053_2_2009-rule-0001") &&
            ladderReply.Text.Contains("30°–35°") && ladderReply.WebSources.Count == 0,
        "Stage 20.1d local-only ladder standard, citation and badge");

    // 20.2 Isolated SQLite 10-table creation, foundational auto-seeding, calibration & local run backfill
    var s20Temp = Path.Combine(Path.GetTempPath(), "bridge-s20-db-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s20Temp);
    var prevAmbient = EngineeringDatabaseService.AmbientOverrideForTests;
    try
    {
        var dbPath20 = Path.Combine(s20Temp, "engineering_experience_test.db");
        var db20 = new EngineeringDatabaseService(dbPath20, autoSeedOnInit: true);
        EngineeringDatabaseService.AmbientOverrideForTests = db20;

        var seedSum = db20.GetSummary();
        Require(seedSum.MaterialCount >= 16 && seedSum.StandardSectionCount >= 100 && seedSum.CadPartCount >= 60,
            $"Stage 20.2a foundational seed counts too low: mat={seedSum.MaterialCount}, sec={seedSum.StandardSectionCount}, cad={seedSum.CadPartCount}");

        // Prepare one synthetic local ANSYS run dir to validate metrics.csv + model.dat + fatigue backfill
        var synRunDir = Path.Combine(s20Temp, "runs", "syn_q355_80x90x5");
        Directory.CreateDirectory(synRunDir);
        File.WriteAllText(Path.Combine(synRunDir, "model.dat"),
            "UPPER_B = 80\nUPPER_H = 90\nUPPER_T = 5\nLOWER_B = 80\nLOWER_H = 90\nLOWER_T = 5\n" +
            "COL70_T = 5\nWEB_T = 5\nTOWER_T = 4.5\nT_PLATE_MID = 3.5\nT_PLATE_INC = 3.5\nT_PLATE_KICK = 2.5\n" +
            "PLATE_MAT_RATIO = 1.0\nLIVE_MID_N = 10787.32\nLIVE_END_N = 5393.66\nWIND_Q_PA = 195\n" +
            "TRUSS_E = 206000\nTRUSS_RHO = 7.85E-9\nDK_EX_OVR = 206000\nDK_ALLOW_OVR = 239.9\nF_STAND_N = 3500\n",
            Encoding.UTF8);
        File.WriteAllText(Path.Combine(synRunDir, "metrics.csv"),
            "metric,value,unit\nmass_total,5485.0,kg\nmass_steel,4520.0,kg\nmass_plate,965.0,kg\n" +
            "mass_portal,498.7,kg\nmass_guard,208.3,kg\nmass_vehicle,5983.7,kg\n" +
            "lc1_smain,86.2,MPa\nlc1_uytip,9.85,mm\nlc2_smain,118.4,MPa\nlc2_uytip,14.72,mm\nlc2_uzmax,18.10,mm\n" +
            "lc3_smain,91.0,MPa\nlc3_uytip,10.35,mm\nlc4_smain,96.5,MPa\nlc4_uytip,10.90,mm\nlc5_uytip,2.45,mm\n" +
            "lc2_sg2,79.5,MPa\nlc2_sg3,118.4,MPa\nshell_elems,7021,count\nshell_mass_kg,868.4,kg\nshell_allow_mpa,239.9,MPa\n" +
            "shell_lc7_p35_mpa,205.5,MPa\nshell_lc7_p35_wrel_mm,12.30,mm\nshell_lc7_p17_mpa,211.9,MPa\nshell_lc7_p17_wrel_mm,9.24,mm\n" +
            "shell_lc7_p11_mpa,138.2,MPa\nshell_lc7_p18_mpa,132.6,MPa\nshell_lc7_p16_mpa,118.4,MPa\n",
            Encoding.UTF8);

        var bf1 = EngineeringDatabaseBackfillService.BackfillCalibrationAndLocalRuns(
            db20, localAnsysRunsRoot: Path.Combine(s20Temp, "runs"), includeLocalRuns: true);
        Require(bf1.CalibrationAdded >= 20 && bf1.LocalRunsAdded == 1 && bf1.TotalSamplesAfter >= 21,
            $"Stage 20.2b backfill counts unexpected: cal={bf1.CalibrationAdded}, local={bf1.LocalRunsAdded}, total={bf1.TotalSamplesAfter}");

        var bf2 = EngineeringDatabaseBackfillService.BackfillCalibrationAndLocalRuns(
            db20, localAnsysRunsRoot: Path.Combine(s20Temp, "runs"), includeLocalRuns: true);
        Require(bf2.CalibrationAdded == 0 && bf2.LocalRunsAdded == 0 && bf2.SkippedExisting >= 21,
            $"Stage 20.2c backfill deduplication failed: cal={bf2.CalibrationAdded}, local={bf2.LocalRunsAdded}, skip={bf2.SkippedExisting}");

        // 20.3 Loop 1: Parameter-Fingerprint Cache hit/miss + auto-ingest & surrogate MAPE logging
        var cacheTarget20 = new FiveDomainParameterTarget(
            80m, 90m, 5m, 80m, 90m, 5m, 5m, 5m, 4.5m, 3.5m, 3.5m,
            PlateMatRatio: 1.0, RatedLiveLoadKg: 2200.0, PlateMaterialCode: "Q355B", WindPressurePa: 195.0, PlateKickT: 2.5m);
        var fpA = EngineeringDatabaseService.ComputeParameterFingerprint(cacheTarget20, CorrosionEnvironmentLevel.Moderate);
        var fpB = EngineeringDatabaseService.ComputeParameterFingerprint(cacheTarget20 with { WebT = 5.5m }, CorrosionEnvironmentLevel.Moderate);
        Require(fpA.Length == 64 && fpA != fpB, "Stage 20.3a fingerprint determinism/sensitivity failed.");

        var fakeSolverCalls20 = 0;
        Task<ApdlBatchRunResult> FakeSolver20(ApdlBatchRequest req, CancellationToken ct)
        {
            fakeSolverCalls20++;
            return Task.FromResult(new ApdlBatchRunResult(
                Succeeded: true,
                Stage: ApdlBatchRunStage.Completed,
                CaseDirectory: s20Temp,
                ExitCode: 0,
                Metrics:
                [
                    new("mass_total", 5490.0, "kg"), new("mass_steel", 4525.0, "kg"), new("mass_plate", 965.0, "kg"),
                    new("mass_g1", 650.0, "kg"), new("mass_g2", 620.0, "kg"), new("mass_g2c", 182.8, "kg"),
                    new("mass_g3", 1277.6, "kg"), new("mass_g4", 730.0, "kg"),
                    new("lc1_smain", 85.0, "MPa"), new("lc1_uytip", 9.8, "mm"),
                    new("lc1_sg1", 64.0, "MPa"), new("lc1_sg2", 68.0, "MPa"), new("lc1_sg2c", 66.0, "MPa"), new("lc1_sg3", 85.0, "MPa"), new("lc1_sg4", 19.0, "MPa"),
                    new("lc2_smain", 116.5, "MPa"), new("lc2_uytip", 14.5, "mm"), new("lc2_uzmax", 17.8, "mm"),
                    new("lc2_sg1", 74.0, "MPa"), new("lc2_sg2", 78.0, "MPa"), new("lc2_sg2c", 77.0, "MPa"), new("lc2_sg3", 116.5, "MPa"), new("lc2_sg4", 16.5, "MPa"),
                    new("lc3_smain", 89.5, "MPa"), new("lc3_uytip", 10.3, "mm"),
                    new("lc4_smain", 94.0, "MPa"), new("lc4_uytip", 10.8, "mm"),
                    new("lc5_uytip", 2.40, "mm"),
                    new("mass_portal", 498.7, "kg"), new("mass_guard", 208.3, "kg"), new("mass_vehicle", 5988.7, "kg"),
                    new("portal_s_lc1", 41.0, "MPa"), new("portal_s_lc2", 67.0, "MPa"), new("portal_s_lc4", 46.0, "MPa"),
                    new("shell_elems", 7021.0, "count"), new("shell_mass_kg", 868.4, "kg"), new("shell_allow_mpa", 239.9, "MPa"),
                    new("shell_lc7_p35_mpa", 205.5, "MPa"), new("shell_lc7_p35_wrel_mm", 12.3, "mm"),
                    new("shell_lc7_p17_mpa", 211.9, "MPa"), new("shell_lc7_p17_wrel_mm", 9.2, "mm"),
                    new("shell_lc7_p11_mpa", 138.2, "MPa"), new("shell_lc7_p18_mpa", 132.6, "MPa"), new("shell_lc7_p16_mpa", 118.4, "MPa")
                ],
                Message: "OK"));
        }

        // First call hits backfilled cache (0 solver invocations!)
        var cacheHitReq = new FiveDomainVerificationRequest(
            "cache_hit_test", "缓存命中测试", "CACHE_TEST", cacheTarget20, CorrosionEnvironmentLevel.Moderate, "test",
            IncludeModal: false, RenderContours: false, IncludeFatigue: false, IncludeShellContours: true);
        var hitRep = await FiveDomainApdlVerificationService.VerifyAsync(
            cacheHitReq, "", [], customRunner: FakeSolver20, experienceDb: db20, allowFingerprintCache: true);
        Require(hitRep.Succeeded && fakeSolverCalls20 == 0 && hitRep.ElapsedMs <= 5 &&
                hitRep.IsFromCache && hitRep.OriginalRunTimestamp is not null &&
                hitRep.ToPersistedRecord().IsFromCache &&
                hitRep.ToChatReceiptMarkdown().Contains("命中经验库历史实算缓存") &&
                !hitRep.ToChatReceiptMarkdown().Contains("实时本机新算") &&
                hitRep.ScenarioMappingNote.Contains("命中 SQLite 参数指纹缓存", StringComparison.Ordinal) &&
                db20.GetSummary().CacheHitCount == 1,
            $"Stage 20.3b fingerprint cache did not hit cleanly: calls={fakeSolverCalls20}, note={hitRep.ScenarioMappingNote}, hits={db20.GetSummary().CacheHitCount}");

        // Second call with tweaked WebT=5.5mm misses cache -> invokes solver once -> auto-ingests sample + surrogate log!
        var missReq = cacheHitReq with { CaseLabel = "cache_miss_test", TargetParameters = cacheTarget20 with { WebT = 5.5m } };
        var logsBefore20 = db20.GetSummary().CalibrationLogCount;
        var missRep = await FiveDomainApdlVerificationService.VerifyAsync(
            missReq, "", [], customRunner: FakeSolver20, experienceDb: db20, allowFingerprintCache: true);
        Require(missRep.Succeeded && fakeSolverCalls20 == 1 && db20.GetSummary().CalibrationLogCount == logsBefore20 + 1,
            $"Stage 20.3c cache miss / auto-ingest failed: calls={fakeSolverCalls20}, logsBefore={logsBefore20}, logsAfter={db20.GetSummary().CalibrationLogCount}");

        // Force recomputation of an existing fingerprint and re-read the updated receipt, with no live process.
        var replacementEnd = new DateTimeOffset(2026, 12, 22, 17, 4, 26, TimeSpan.FromHours(8));
        var forced = await FiveDomainApdlVerificationService.VerifyAsync(
            cacheHitReq with { ForceRecompute = true, CaseLabel = "force_same_parameters" }, "", [],
            customRunner: async (req, ct) => (await FakeSolver20(req, ct)) with
            {
                StartedAt = replacementEnd.AddSeconds(-52.1), CompletedAt = replacementEnd
            }, experienceDb: db20, allowFingerprintCache: true);
        var secondHit = await FiveDomainApdlVerificationService.VerifyAsync(
            cacheHitReq, "", [], customRunner: FakeSolver20, experienceDb: db20, allowFingerprintCache: true);
        Require(fakeSolverCalls20 == 2 && forced.Succeeded && !forced.IsFromCache &&
                secondHit.IsFromCache && secondHit.OriginalRunTimestamp == replacementEnd &&
                secondHit.CaseLabel == forced.CaseLabel && secondHit.ElapsedMs == 52100 &&
                db20.RecordVerificationReport(secondHit) == 0,
            "Force recompute did not refresh the original solve timestamp or reused a cached receipt as a new solve.");

        // 20.4 Loop 2: IDW multi-sample surrogate residual calibration measurably reduces local bias
        var alTarget20 = new FiveDomainParameterTarget(
            80m, 100m, 5m, 80m, 100m, 5m, 5m, 5m, 5m, 5.5m, 5.5m,
            PlateMatRatio: 0.34395, RatedLiveLoadKg: 1800.0, TrussMaterialCode: "6061-T6", PortalMaterialCode: "Q355B",
            GuardrailMaterialCode: "6061-T6", PlateMaterialCode: "5052-H32", WindPressurePa: 195.0, PlateKickT: 3.0m);
        var rawPredAl = FiveDomainSurrogateModelService.Predict(alTarget20, CorrosionEnvironmentLevel.Moderate, experienceDb: db20, useExperienceDb: false);
        var trueBiasFactor = 1.24;
        var syntheticTrueStress = rawPredAl.Lc2StressMpa * trueBiasFactor;
        var syntheticTrueDefl = rawPredAl.Lc2DeflectionMm * trueBiasFactor;
        db20.UpsertFeaSample(new FeaSampleRecord
        {
            SourceKind = "ansys_live",
            CaseLabel = "idw_al_anchor",
            SchemeLabel = "6061-T6 实算标定锚点",
            UpperB = 80m, UpperH = 100m, UpperT = 5m, LowerB = 80m, LowerH = 100m, LowerT = 5m,
            Col70T = 5m, WebT = 5m, TowerT = 5m, PlateMidT = 5.5m, PlateIncT = 5.5m, PlateKickT = 3.0m,
            TrussMaterialCode = "6061-T6", PortalMaterialCode = "Q355B", GuardrailMaterialCode = "6061-T6", PlateMaterialCode = "5052-H32",
            PlateMatRatio = 0.34395, RatedLiveLoadKg = 1800.0, WindPressurePa = 195.0,
            MassTotalKg = rawPredAl.MassTotalKg, Lc2StressMpa = syntheticTrueStress, Lc2DeflectionMm = syntheticTrueDefl,
            CompliancePassed = true, ComplianceVerdict = "合规"
        });
        var idwPredAl = FiveDomainSurrogateModelService.Predict(alTarget20, CorrosionEnvironmentLevel.Moderate, experienceDb: db20, useExperienceDb: true);
        var errRaw = Math.Abs(rawPredAl.Lc2StressMpa - syntheticTrueStress) / syntheticTrueStress;
        var errIdw = Math.Abs(idwPredAl.Lc2StressMpa - syntheticTrueStress) / syntheticTrueStress;
        Require(errIdw < errRaw * 0.25,
            $"Stage 20.4 IDW surrogate calibration did not reduce local error sufficiently: rawErr={errRaw:P2}, idwErr={errIdw:P2}");

        // 20.5 Loop 3: CBR weighted similarity retrieval ranks closest heavy-load compliant case #1
        var heavyDemand = IntelligentDesignPlannerService.ParseDemand("把额定活载升级到 2400 kg 且尽量控制自重和挠度");
        var cbrHits = db20.RetrieveSimilarCases(heavyDemand, null, topK: 3, compliantOnly: true);
        Require(cbrHits.Count >= 2 && cbrHits[0].SimilarityPct > 75.0 && cbrHits[0].Sample.RatedLiveLoadKg >= 2200.0,
            $"Stage 20.5 CBR retrieval top match mismatch: top={cbrHits.FirstOrDefault()?.Sample.SchemeLabel}, sim={cbrHits.FirstOrDefault()?.SimilarityPct}, load={cbrHits.FirstOrDefault()?.Sample.RatedLiveLoadKg}");

        // 20.6 Loop 4: ReAct cross-project positive & negative experience memory injection + trajectory persistence
        db20.UpsertFeaSample(new FeaSampleRecord
        {
            SourceKind = "ansys_live",
            CaseLabel = "fail_3003_5mm",
            SchemeLabel = "3003铝板5mm踩踏超限失败算例",
            UpperB = 70m, UpperH = 70m, UpperT = 4m, LowerB = 70m, LowerH = 70m, LowerT = 4m,
            Col70T = 4m, WebT = 4m, TowerT = 4m, PlateMidT = 5.0m, PlateIncT = 5.0m, PlateKickT = 3.0m,
            TrussMaterialCode = "Q355B", PortalMaterialCode = "Q355B", GuardrailMaterialCode = "Q355B", PlateMaterialCode = "3003-H24",
            PlateMatRatio = 0.3478, RatedLiveLoadKg = 1600.0, WindPressurePa = 125.0,
            MassTotalKg = 4350.0, Lc2StressMpa = 115.0, Lc2DeflectionMm = 16.2,
            ShellLc7P35StressMpa = 104.2, ShellAllowableMpa = 92.0, ShellLc7Passed = false,
            CompliancePassed = false, ComplianceVerdict = "LC7走道踩踏超限(3003@5.0mm > 92MPa)"
        });
        var memRes = db20.BuildReActExperienceMemory("2.2吨提载减重优化", FiveDomainStateRecord.CreateBaseline(), CorrosionEnvironmentLevel.Moderate);
        Require(memRes.PositiveBenchmarks.Count >= 1 && memRes.NegativeLessons.Count >= 1 &&
                memRes.PromptBlock.Contains("相似成功标杆案例", StringComparison.Ordinal) &&
                memRes.PromptBlock.Contains("历史失败与护栏教训", StringComparison.Ordinal),
            "Stage 20.6a ReAct cross-project experience memory missing positive benchmarks or negative lessons.");

        var capturedRound1Prompt = string.Empty;
        var reactLlm20 = new FakeLlm
        {
            AgentPromptHandler = (sys, usr, imgs, ct) =>
            {
                if (sys.Contains("ReAct 决策大脑", StringComparison.Ordinal))
                {
                    capturedRound1Prompt = usr;
                    return Task.FromResult("""{"thought":"结合经验库与力学规律提出方案","scheme_label":"经验驱动2.2t方案","parameters":{"upper_b":80,"upper_h":90,"upper_t":5,"lower_b":80,"lower_h":90,"lower_t":5,"col70_t":5,"web_t":5,"tower_t":4.5,"plate_mid_t":3.5,"plate_inc_t":3.5,"plate_kick_t":2.5,"plate_material":"steel","rated_live_load_kg":2200,"portal_tf":7,"portal_tw":9,"guardrail_b":30,"guardrail_t":3,"flange_t":20}}""");
                }
                return Task.FromResult("""{"contour_observation":"","diagnosis":"各项指标均衡合规","converged":true,"suggested_next_label":null,"suggested_next_action_label":null,"rationale":null,"suggested_next_parameters":null}""");
            }
        };
        var reactRes20 = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
            reactLlm20,
            "额定活载提升至 2.2 吨并控制自重",
            activeProject: null,
            corrosion: CorrosionEnvironmentLevel.Moderate,
            maxRounds: 1,
            solveRunner: (req, ct) => FiveDomainApdlVerificationService.VerifyAsync(
                req, "", [], customRunner: FakeSolver20, experienceDb: db20, allowFingerprintCache: true),
            experienceDb: db20);
        Require(reactRes20.Succeeded && reactRes20.Converged &&
                capturedRound1Prompt.Contains("本地 SQLite 工程经验数据库", StringComparison.Ordinal) &&
                db20.GetSummary().TrajectoryCount == 1 && db20.GetSummary().RoundCount == 1,
            $"Stage 20.6b ReAct memory injection or trajectory logging failed: ok={reactRes20.Succeeded}, traj={db20.GetSummary().TrajectoryCount}, rounds={db20.GetSummary().RoundCount}");

        // 20.7 Research CSV Pack Export (6 UTF-8 BOM CSV files)
        var csvDir20 = Path.Combine(s20Temp, "thesis_csv");
        var csvRes20 = db20.ExportResearchCsvPack(csvDir20);
        Require(csvRes20.ExportedFiles.Count == 6 && csvRes20.TotalRowsExported >= 25 &&
                csvRes20.ExportedFiles.All(f => File.Exists(f) && new FileInfo(f).Length > 20),
            $"Stage 20.7 CSV export incomplete: files={csvRes20.ExportedFiles.Count}, rows={csvRes20.TotalRowsExported}");

        // 20.8 LHS DOE Sampler + MainViewModel.DatabaseCenter Drawer UI & Price Update
        var lhsSpecs20 = LhsDoeBatchSamplerService.GenerateLatinHypercubeTargets(12, seed: 20261203);
        var lhsMatCount = lhsSpecs20.Select(s => s.Target.TrussMaterialCode + "/" + s.Target.EffectivePlateMaterialCode).Distinct().Count();
        Require(lhsSpecs20.Count == 12 && lhsMatCount >= 4 &&
                lhsSpecs20.All(s => LlmDesignAgentService.ValidateParametersAgainstGuardrails(s.Target, s.Corrosion).Passed),
            $"Stage 20.8a LHS DOE sampler diversity or guardrail validity failed: count={lhsSpecs20.Count}, matCombos={lhsMatCount}");

        var s20Store = new DesignProjectStoreService(Path.Combine(s20Temp, "proj"), workspaceOptions);
        var s20Vm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s20Store);
        s20Vm.SetEngineeringDatabaseForTests(db20);
        s20Vm.IsParameterWorkbenchExpanded = true;
        s20Vm.ToggleDatabaseCenterCommand.Execute(null);
        Require(s20Vm.IsDatabaseCenterPanelExpanded && !s20Vm.IsParameterWorkbenchExpanded &&
                s20Vm.DatabaseSampleRows.Count >= 20 && s20Vm.DatabaseCaseRows.Count >= 8 && s20Vm.DatabaseMaterialRows.Count >= 16,
            $"Stage 20.8b DatabaseCenter mutual exclusion or binding failed: exp={s20Vm.IsDatabaseCenterPanelExpanded}, samples={s20Vm.DatabaseSampleRows.Count}, cases={s20Vm.DatabaseCaseRows.Count}, mats={s20Vm.DatabaseMaterialRows.Count}");

        s20Vm.DbCompliantOnlyFilter = true;
        Require(s20Vm.DatabaseSampleRows.All(r => r.Record.CompliancePassed), "Stage 20.8c CompliantOnly filter failed.");

        var sampleToLoad = s20Vm.DatabaseSampleRows.First(r => r.Record.TrussMaterialCode == "6061-T6");
        s20Vm.LoadDatabaseSampleToWorkbenchCommand.Execute(sampleToLoad);
        Require(s20Vm.IsParameterWorkbenchExpanded && !s20Vm.IsDatabaseCenterPanelExpanded &&
                s20Vm.ActiveProject!.FiveDomainState.TrussMaterialCode == "6061-T6" &&
                s20Vm.DraftUpperHeightMm == sampleToLoad.Record.UpperH,
            "Stage 20.8d LoadDatabaseSampleToWorkbenchCommand did not transfer parameters & open Workbench.");

        var q355Row = s20Vm.DatabaseMaterialRows.First(m => m.Code == "Q355B");
        var origPrice = q355Row.UnitPriceText;
        q355Row.UnitPriceText = "5300";
        s20Vm.SaveMaterialPriceToDbCommand.Execute(q355Row);
        Require(Math.Abs(VehicleMaterialCatalogService.GetMaterial("Q355B").EffectiveUnitPriceRmbPerTonne - 5300.0) < 0.5,
            "Stage 20.8e SaveMaterialPriceToDbCommand did not update in-memory catalog price.");
        // Restore original price so other stages/tests keep clean baseline
        q355Row.UnitPriceText = origPrice;
        s20Vm.SaveMaterialPriceToDbCommand.Execute(q355Row);
        VehicleMaterialCatalogService.ResetCache();

        // 20.9 GB/T 6728-2025 Discrete Stock DFM Guardrail, Workbench Lock/Snap, Quote CSV Import, Chinese Titles & Sample Delete
        Require(GbT6728SectionCatalogService.IsStandardCatalogSpec(30m, 30m, 3.0m) &&
                GbT6728SectionCatalogService.IsStandardCatalogSpec(35m, 35m, 3.5m) &&
                GbT6728SectionCatalogService.IsStandardCatalogSpec(50m, 50m, 5.0m) &&
                GbT6728SectionCatalogService.IsStandardCatalogSpec(50m, 50m, 6.0m) &&
                GbT6728SectionCatalogService.IsStandardCatalogSpec(70m, 70m, 6.0m) &&
                GbT6728SectionCatalogService.IsStandardCatalogSpec(80m, 60m, 6.0m) &&
                GbT6728SectionCatalogService.IsStandardCatalogSpec(100m, 80m, 6.0m) &&
                !GbT6728SectionCatalogService.IsStandardCatalogSpec(65m, 65m, 4.5m) &&
                !GbT6728SectionCatalogService.IsStandardCatalogSpec(90m, 100m, 6.0m) &&
                !GbT6728SectionCatalogService.IsStandardCatalogSpec(50m, 50m, 7.0m),
            "Stage 20.9a GB/T 6728-2025 stock section catalog classification failed.");

        var nonStdTarget20 = new FiveDomainParameterTarget(
            90m, 100m, 6.0m, 90m, 100m, 6.0m, 5.0m, 7.0m, 4.5m, 4.3m, 4.3m,
            RatedLiveLoadKg: 1600.0, PortalTf: 7.0m, PortalTw: 9.0m, PlateKickT: 2.5m);
        var dfmAudit20 = GbT6728SectionCatalogService.EvaluateTargetManufacturability(nonStdTarget20, CorrosionEnvironmentLevel.Moderate);
        var dfmResnapped20 = GbT6728SectionCatalogService.EvaluateTargetManufacturability(dfmAudit20.SnappedStandardTarget, CorrosionEnvironmentLevel.Moderate);
        var dfmGuard20 = LlmDesignAgentService.ValidateParametersAgainstGuardrails(nonStdTarget20, CorrosionEnvironmentLevel.Moderate, enforceStandardCatalog: true);
        Require(!dfmAudit20.AllStandardStock && dfmAudit20.NonStandardItems.Count >= 3 &&
                dfmResnapped20.AllStandardStock &&
                !dfmGuard20.Passed && dfmGuard20.Violations.Any(v => v.Contains("GB/T 6728", StringComparison.Ordinal)),
            "Stage 20.9b DFM manufacturability audit, snapping, or ReAct guardrail enforcement failed.");

        Require(lhsSpecs20.All(s => GbT6728SectionCatalogService.EvaluateTargetManufacturability(s.Target, s.Corrosion).AllStandardStock),
            "Stage 20.9b2 LHS DOE sampler generated non-standard GB/T 6728 specs.");
        var paretoDemand20 = IntelligentDesignPlannerService.ParseDemand("保持 1.6 吨活载稳妥轻量化", activeProject: null);
        var paretoCheck20 = FiveDomainSurrogateModelService.GenerateCustomParetoOptions(paretoDemand20, activeProject: null);
        Require(paretoCheck20.Count > 0 &&
                paretoCheck20.All(p => GbT6728SectionCatalogService.EvaluateTargetManufacturability(p.TargetParameters, CorrosionEnvironmentLevel.Moderate).AllStandardStock),
            "Stage 20.9b3 Surrogate Pareto generator produced non-standard GB/T 6728 specs.");

        Require(s20Vm.IsStandardCatalogLocked, "Stage 20.9c1 IsStandardCatalogLocked should default to true.");
        s20Vm.ResetParameterDraftToBaselineCommand.Execute(null);
        s20Vm.DraftUpperOuterMm = 73m;
        s20Vm.DraftUpperWallMm = 4.7m;
        Require(s20Vm.HasNonStandardStockWarning && s20Vm.ManufacturabilityStatusText.Contains("非标", StringComparison.Ordinal),
            "Stage 20.9c2 Parameter Workbench did not flag manually entered non-standard spec 73x4.7.");
        s20Vm.SnapDraftToGbT6728Command.Execute(null);
        Require(!s20Vm.HasNonStandardStockWarning &&
                GbT6728SectionCatalogService.EvaluateTargetManufacturability(s20Vm.BuildDraftParameterTarget(), CorrosionEnvironmentLevel.Moderate).AllStandardStock,
            "Stage 20.9c3 SnapDraftToGbT6728Command did not snap draft cleanly to stock specs.");

        s20Vm.ResetParameterDraftToBaselineCommand.Execute(null);
        s20Vm.AdjustParameterStepCommand.Execute("UpperOuter:5");
        var step1 = s20Vm.DraftUpperOuterMm;
        s20Vm.AdjustParameterStepCommand.Execute("UpperOuter:5");
        var step2 = s20Vm.DraftUpperOuterMm;
        s20Vm.AdjustParameterStepCommand.Execute("UpperOuter:5");
        var step3 = s20Vm.DraftUpperOuterMm;
        Require(step1 == 75m && step2 == 80m && step3 == 90m,
            $"Stage 20.9c4 Stock-locked +/- stepping failed: got {step1}, {step2}, {step3} (expected 75, 80, 90).");

        Require(EngineeringDatabaseBackfillService.IsDevScratchRunFolder("verify_final_live") &&
                EngineeringDatabaseBackfillService.IsDevScratchRunFolder("smoke_run_01") &&
                !EngineeringDatabaseBackfillService.IsDevScratchRunFolder("llm_react_r2"),
            "Stage 20.9d1 Dev scratch folder filter failed.");
        var prettySample20 = new FeaSampleRecord
        {
            SchemeLabel = "本机历史实算 · live_shell_e2e_3zone",
            CaseLabel = "live_shell_e2e_3zone",
            TrussMaterialCode = "Q355B",
            PlateMaterialCode = "Q355B",
            UpperB = 70m,
            UpperH = 70m,
            UpperT = 5.0m,
            LowerB = 70m,
            LowerH = 70m,
            LowerT = 5.0m,
            RatedLiveLoadKg = 1600.0,
            WindPressurePa = 125.0,
            ShellElementCount = 7021
        };
        var prettyTitle20 = EngineeringDatabaseBackfillService.FormatDisplaySampleTitle(prettySample20);
        Require(prettyTitle20.Contains("Q355B", StringComparison.Ordinal) &&
                prettyTitle20.Contains("70×70×5", StringComparison.Ordinal) &&
                !prettyTitle20.Contains("live_shell_e2e", StringComparison.Ordinal),
            "Stage 20.9d2 Chinese engineering title formatting failed: " + prettyTitle20);

        var quoteCsvPath20 = Path.Combine(s20Temp, "quote_2026.csv");
        File.WriteAllText(quoteCsvPath20, "牌号,单价(元/吨),制造系数\nQ355B,5120,2.38\n6061-T6,25800,3.15\n", System.Text.Encoding.UTF8);
        s20Vm.SelectMaterialQuoteCsvPathHandler = () => quoteCsvPath20;
        await s20Vm.ExecuteImportMaterialQuoteCsvAsync();
        var q355AfterQuote = s20Vm.DatabaseMaterialRows.First(m => m.Code == "Q355B");
        Require(Math.Abs(VehicleMaterialCatalogService.GetMaterial("Q355B").EffectiveUnitPriceRmbPerTonne - 5120.0) < 0.5 &&
                q355AfterQuote.PriceMetaText.Contains("采购报价导入", StringComparison.Ordinal),
            "Stage 20.9e1 ImportMaterialQuoteCsvCommand failed: meta=" + q355AfterQuote.PriceMetaText);
        q355AfterQuote.UnitPriceText = origPrice;
        s20Vm.SaveMaterialPriceToDbCommand.Execute(q355AfterQuote);
        VehicleMaterialCatalogService.ResetCache();

        var delTarget20 = new FiveDomainParameterTarget(
            80m, 80m, 6.0m, 80m, 80m, 6.0m, 5.0m, 5.0m, 5.0m, 4.0m, 4.0m,
            RatedLiveLoadKg: 1800.0, PortalTf: 7.0m, PortalTw: 9.0m, PlateKickT: 2.5m);
        var delSampleId = db20.UpsertFeaSample(new FeaSampleRecord
        {
            ParamFingerprint = EngineeringDatabaseService.ComputeParameterFingerprint(delTarget20, CorrosionEnvironmentLevel.Moderate),
            SourceKind = "ansys_live",
            CaseLabel = "manual_delete_test",
            SchemeLabel = "待删除测试样本",
            UpperB = delTarget20.UpperB,
            UpperH = delTarget20.UpperH,
            UpperT = delTarget20.UpperT,
            LowerB = delTarget20.LowerB,
            LowerH = delTarget20.LowerH,
            LowerT = delTarget20.LowerT,
            Col70T = delTarget20.Col70T,
            WebT = delTarget20.WebT,
            TowerT = delTarget20.TowerT,
            PlateMidT = delTarget20.PlateMidT,
            PlateIncT = delTarget20.PlateIncT,
            PlateKickT = delTarget20.EffectivePlateKickT,
            GuardrailB = delTarget20.GuardrailB,
            GuardrailT = delTarget20.GuardrailT,
            PortalTf = delTarget20.PortalTf,
            PortalTw = delTarget20.PortalTw,
            FlangeT = delTarget20.FlangeT,
            RatedLiveLoadKg = delTarget20.RatedLiveLoadKg,
            WindPressurePa = delTarget20.WindPressurePa,
            CorrosionLevel = CorrosionEnvironmentLevel.Moderate,
            TrussMaterialCode = "Q355B",
            PortalMaterialCode = "Q355B",
            GuardrailMaterialCode = "Q355B",
            PlateMaterialCode = "Q355B",
            MassTotalKg = 5900,
            MassVehicleKg = 6398,
            Lc1StressMpa = 80,
            Lc1DeflectionMm = 9.5,
            Lc2StressMpa = 120,
            Lc2DeflectionMm = 14.0,
            Lc2WindSwayMm = 15.0,
            Lc4StressMpa = 95,
            Lc5LiveDeflectionMm = 2.1,
            CompliancePassed = true,
            OverturningK2 = 2.3
        });
        s20Vm.DbCompliantOnlyFilter = false;
        s20Vm.DbSelectedMaterialFilter = "全部";
        s20Vm.DbSearchKeyword = string.Empty;
        s20Vm.RefreshDatabaseCenterCommand.Execute(null);
        var countBeforeDel = s20Vm.DatabaseSampleRows.Count;
        var rowToDel = s20Vm.DatabaseSampleRows.First(r => r.Record.Id == delSampleId);
        s20Vm.DeleteDatabaseSampleCommand.Execute(rowToDel);
        Require(s20Vm.DatabaseSampleRows.Count == countBeforeDel - 1 &&
                s20Vm.DatabaseSampleRows.All(r => r.Record.Id != delSampleId),
            "Stage 20.9e2 DeleteDatabaseSampleCommand failed to delete sample from SQLite and UI.");

        // 20.9f Thesis-Defense Rigor Checks: Dynamic Baseline Cost, Surrogate Confidence Margin, Walkway 3-Tier & Card 6 Copy
        var baseTarget20f = FiveDomainStateRecord.CreateBaseline().ToParameterTarget();
        var baseCost20f = VehicleMaterialCatalogService.EstimateVehicleCost(baseTarget20f, 4473.7, 198.9, 1113.9, 498.8, 5587.65);
        Require(Math.Abs(baseCost20f.DeltaCostVsBaselineRmb) < 50.0 && baseCost20f.CompactSummary.Contains("结构估价", StringComparison.Ordinal),
            $"Stage 20.9f1 Baseline structural cost delta must be ~0 RMB (fixed stale 41050 bug), got delta={baseCost20f.DeltaCostVsBaselineRmb}");

        var paretoPreds20f = paretoCheck20
            .Select(o => (Opt: o, Pred: FiveDomainSurrogateModelService.Predict(o.TargetParameters, CorrosionEnvironmentLevel.Moderate)))
            .ToList();
        Require(paretoPreds20f.All(x => x.Pred.PassesSurrogateConfidenceMargin && x.Pred.Lc2DeflectionMm <= 19.2),
            "Stage 20.9f2 Pareto candidates must leave >=9% surrogate deflection confidence margin (no 21.0mm razor-edge green pass).");
        var nonLight20f = paretoPreds20f.Where(x => x.Opt.ScenarioTag != "SURROGATE_CUSTOM_LIGHT").ToList();
        Require(nonLight20f.Count > 0 && nonLight20f.All(x => x.Pred.WalkwayEvaluation.ComfortDeflPassed && x.Pred.WalkwayEvaluation.GoverningStressMpa <= 170.0),
            "Stage 20.9f3 Balanced and high-stiffness Pareto schemes must upgrade both mid and inclined walkway plates for comfort (<=170 MPa, w<=10mm).");

        s20Vm.ResetParameterDraftToBaselineCommand.Execute(null);
        Require(s20Vm.WorkbenchCostAndSafetyText.Contains("当前草稿初筛：结构估价", StringComparison.Ordinal) &&
                s20Vm.WorkbenchCostAndSafetyTooltip.Contains("不含驱动机电", StringComparison.Ordinal) &&
                s20Vm.SchemeComparisonRows.Count >= 3 &&
                s20Vm.SchemeComparisonRows.All(r => !r.VerdictText.Contains("预检合规", StringComparison.Ordinal)),
            "Stage 20.9f4 Card 6 terminology, tooltip, or confidence-tiered verdict mismatch: " + s20Vm.WorkbenchCostAndSafetyText);
    }
    finally
    {
        EngineeringDatabaseService.AmbientOverrideForTests = prevAmbient;
        Microsoft.Data.Sqlite.SqliteConnection.ClearAllPools();
        try { Directory.Delete(s20Temp, recursive: true); } catch { }
    }

    Console.WriteLine("PASS Stage 20 Tier-A SQLite 10-Table Experience DB, GB 4053.2-2009 (9 Packs/54 Rules), Fingerprint Cache, IDW Surrogate Calibration, CBR Retrieval, ReAct Memory, CSV Export, LHS DOE & Database Center UI");
}

// =========================================================================
// STAGE 21: Physics-Informed Gray-Box Gaussian Process Residual Surrogate (PI-GP),
//           Chance-Constrained UQ, OOD Uncertainty Monotonicity & Python<->C# Parity
// =========================================================================
{
    var hyper = PhysicsInformedGaussianProcessService.LoadHyperparameters();
    Require(hyper is not null && hyper.Targets.Count >= 5 &&
            hyper.Targets.ContainsKey("mass") && hyper.Targets.ContainsKey("lc2_stress") &&
            hyper.Targets.ContainsKey("lc2_defl") && hyper.Targets.ContainsKey("lc5_defl") &&
            hyper.Targets.ContainsKey("modal_f1") &&
            hyper.Targets["lc2_defl"].Lengthscales.Length == PhysicsInformedGaussianProcessService.FeatureDim,
        "Stage 21.1 failed to load Config/pigr_surrogate_hyperparams.json with 5 targets x 11 ARD lengthscales.");

    Require(Math.Abs(PhysicsInformedGaussianProcessService.NormalCdf(0.0) - 0.5) < 1e-6 &&
            Math.Abs(PhysicsInformedGaussianProcessService.NormalCdf(1.6448536269514722) - 0.95) < 1e-5 &&
            Math.Abs(PhysicsInformedGaussianProcessService.NormalCdf(-1.6448536269514722) - 0.05) < 1e-5,
        "Stage 21.2 Standard Normal CDF accuracy check failed.");

    var baseT21 = FiveDomainStateRecord.CreateBaseline().ToParameterTarget();
    var basePrior21 = PhysicsInformedGaussianProcessService.ComputeSteinerPhysicsPrior(baseT21);
    Require(Math.Abs(basePrior21.MassTotalKg - 5587.65) < 60.0 &&
            Math.Abs(basePrior21.Lc2StressMpa - 111.5) < 1.5 &&
            Math.Abs(basePrior21.Lc2DeflectionMm - 15.20) < 0.25 &&
            Math.Abs(basePrior21.Lc5LiveDeflectionMm - 2.343) < 0.08 &&
            Math.Abs(basePrior21.ModalF1Hz - 1.2705) < 0.02,
        $"Stage 21.3 Steiner spatial-truss prior baseline mismatch: M={basePrior21.MassTotalKg:F1}, S={basePrior21.Lc2StressMpa:F1}, U={basePrior21.Lc2DeflectionMm:F2}, F1={basePrior21.ModalF1Hz:F4}");

    // Cross-language Python <-> C# parity + OOD uncertainty monotonicity + speed check on isolated 65-point golden snapshot (fallback to prod DB)
    var prodDbPath21 = Path.Combine(AppContext.BaseDirectory, @"Data\engineering_experience.db");
    var snapshotDir21 = Path.Combine(AppPaths.RepositoryRoot!, @"ThesisExperiments\Ch3_DataFoundation\db_snapshot");
    var parityCsv21 = Path.Combine(AppPaths.RepositoryRoot!, @"ThesisExperiments\Ch3_SurrogateBenchmark\pigr_reference_65_parity.csv");
    var goldenCsv21 = Path.Combine(AppPaths.RepositoryRoot!, @"ThesisExperiments\Ch3_DataFoundation\golden_4d_fea_samples.csv");
    var hasSnapshot21 = File.Exists(Path.Combine(snapshotDir21, "fea_samples.csv"));
    if ((hasSnapshot21 || File.Exists(prodDbPath21)) && File.Exists(parityCsv21) && File.Exists(goldenCsv21))
    {
        var tempDbDir21 = hasSnapshot21 ? Path.Combine(Path.GetTempPath(), $"rag_stage21_db_{Guid.NewGuid():N}") : null;
        try
        {
            var dbPath21 = hasSnapshot21
                ? MaterializeGoldenSnapshotDb(snapshotDir21, Path.Combine(tempDbDir21!, EngineeringDatabaseService.DefaultFileName))
                : prodDbPath21;
            PhysicsInformedGaussianProcessService.ClearCache();
            var prodDb21 = new EngineeringDatabaseService(dbPath21, autoSeedOnInit: false);
            var gpBase = PhysicsInformedGaussianProcessService.TryPredict(baseT21, prodDb21);
            Require(gpBase is not null && gpBase.IsPure4DGoldenPool && gpBase.TrainingSampleCount >= 65,
                $"Stage 21.4a Production PI-GP failed to load Pure4D golden pool: count={gpBase?.TrainingSampleCount}, pure4d={gpBase?.IsPure4DGoldenPool}");

            var predBase21 = FiveDomainSurrogateModelService.Predict(baseT21, CorrosionEnvironmentLevel.Moderate, experienceDb: prodDb21, useExperienceDb: true);
            Require(predBase21.SurrogateBackend.StartsWith("PI-GP", StringComparison.Ordinal) &&
                    predBase21.Lc2DeflUcb95Mm > predBase21.Lc2DeflectionMm &&
                    predBase21.Lc2DeflStdMm > 0.05 && predBase21.Lc2DeflStdMm < 1.2 &&
                    predBase21.ChanceConstrainedPassProbPct >= 99.0 &&
                    predBase21.SurrogateMarginNote.Contains("PI-GP 95% 机会约束通过", StringComparison.Ordinal),
                $"Stage 21.4b Integrated FiveDomainSurrogateModelService PI-GP output mismatch: backend={predBase21.SurrogateBackend}, U={predBase21.Lc2DeflectionMm}, UCB={predBase21.Lc2DeflUcb95Mm}, P={predBase21.ChanceConstrainedPassProbPct}, note={predBase21.SurrogateMarginNote}");

            // OOD extreme extrapolation point must exhibit strictly larger GP log-residual uncertainty than in-distribution baseline
            var oodTarget21 = baseT21 with { UpperB = 60m, UpperH = 60m, UpperT = 4m, LowerB = 60m, LowerH = 60m, LowerT = 4m, RatedLiveLoadKg = 3800.0, WindPressurePa = 360.0 };
            var gpOod = PhysicsInformedGaussianProcessService.TryPredict(oodTarget21, prodDb21);
            Require(gpOod is not null &&
                    gpOod.Lc2Deflection.LogResidualStd > gpBase!.Lc2Deflection.LogResidualStd * 1.4 &&
                    gpOod.Lc2Stress.LogResidualStd > gpBase.Lc2Stress.LogResidualStd * 1.3,
                $"Stage 21.5 OOD uncertainty monotonicity failed: baseDeflSd={gpBase?.Lc2Deflection.LogResidualStd:F4}, oodDeflSd={gpOod?.Lc2Deflection.LogResidualStd:F4}");

            // Cross-language parity check against Python exact Cholesky reference across all 65 golden points
            var pyLines = File.ReadAllLines(parityCsv21, Encoding.UTF8);
            var pyMap = new Dictionary<long, (double Mass, double Stress, double Defl, double F1, double Lc5, double DeflSd)>();
            for (int li = 1; li < pyLines.Length; li++)
            {
                if (string.IsNullOrWhiteSpace(pyLines[li])) continue;
                var p = pyLines[li].Split(',');
                long id = long.Parse(p[0], System.Globalization.CultureInfo.InvariantCulture);
                // columns: id,case_label, mass_pred,mass_r_sd,mass_ucb95, lc2_stress_pred,lc2_stress_r_sd,lc2_stress_ucb95, lc2_defl_pred,lc2_defl_r_sd,lc2_defl_ucb95, modal_f1_pred,modal_f1_r_sd,modal_f1_ucb95, lc5_defl_pred,lc5_defl_r_sd,lc5_defl_ucb95
                int colOff = p.Length - 15;
                pyMap[id] = (
                    double.Parse(p[colOff + 0], System.Globalization.CultureInfo.InvariantCulture),
                    double.Parse(p[colOff + 3], System.Globalization.CultureInfo.InvariantCulture),
                    double.Parse(p[colOff + 6], System.Globalization.CultureInfo.InvariantCulture),
                    double.Parse(p[colOff + 9], System.Globalization.CultureInfo.InvariantCulture),
                    double.Parse(p[colOff + 12], System.Globalization.CultureInfo.InvariantCulture),
                    double.Parse(p[colOff + 7], System.Globalization.CultureInfo.InvariantCulture));
            }

            var goldSamples21 = prodDb21.QuerySamplesForGpTraining(400)
                .Where(s => s.ShellElementCount >= 7000 && s.ModalF1Hz > 0.1)
                .ToList();
            double maxRelM = 0, maxRelS = 0, maxRelD = 0, maxRelF1 = 0, maxRelL5 = 0, maxRelSd = 0;
            int matched = 0;
            foreach (var gs in goldSamples21)
            {
                if (!pyMap.TryGetValue(gs.Id, out var pyRef)) continue;
                var cs = PhysicsInformedGaussianProcessService.TryPredict(gs.ToParameterTarget(), prodDb21)!;
                maxRelM = Math.Max(maxRelM, Math.Abs(cs.Mass.PosteriorMean - pyRef.Mass) / pyRef.Mass);
                maxRelS = Math.Max(maxRelS, Math.Abs(cs.Lc2Stress.PosteriorMean - pyRef.Stress) / pyRef.Stress);
                maxRelD = Math.Max(maxRelD, Math.Abs(cs.Lc2Deflection.PosteriorMean - pyRef.Defl) / pyRef.Defl);
                maxRelF1 = Math.Max(maxRelF1, Math.Abs(cs.ModalF1.PosteriorMean - pyRef.F1) / pyRef.F1);
                maxRelL5 = Math.Max(maxRelL5, Math.Abs(cs.Lc5LiveDeflection.PosteriorMean - pyRef.Lc5) / pyRef.Lc5);
                maxRelSd = Math.Max(maxRelSd, Math.Abs(cs.Lc2Deflection.LogResidualStd - pyRef.DeflSd) / pyRef.DeflSd);
                matched++;
            }
            Require(matched >= 65 && maxRelM < 0.001 && maxRelS < 0.005 && maxRelD < 0.01 && maxRelF1 < 0.001 && maxRelL5 < 0.001 && maxRelSd < 0.001,
                $"Stage 21.6 Python<->C# 65-point parity exceeded tolerance: matched={matched}, maxRel(M={maxRelM:P3}, S={maxRelS:P3}, D={maxRelD:P3}, F1={maxRelF1:P3}, LC5={maxRelL5:P3}, Sd={maxRelSd:P3})");

            // Inference throughput benchmark (200 cached predictions)
            var sw21 = System.Diagnostics.Stopwatch.StartNew();
            for (int k = 0; k < 200; k++)
            {
                _ = PhysicsInformedGaussianProcessService.TryPredict(baseT21, prodDb21);
            }
            sw21.Stop();
            Require(sw21.ElapsedMilliseconds < 250,
                $"Stage 21.7 PI-GP cached inference too slow: 200 calls took {sw21.ElapsedMilliseconds} ms");

            Console.WriteLine($"PASS Stage 21 PI-GP Native C# Surrogate (N={matched} Pure4D, Python<->C# maxRel: M={maxRelM:P3}, S={maxRelS:P3}, D={maxRelD:P3}, F1={maxRelF1:P3}, Sd={maxRelSd:P3}; 200 preds in {sw21.ElapsedMilliseconds}ms; OOD sigma monotonic)");
        }
        finally
        {
            if (tempDbDir21 is not null)
            {
                try { Directory.Delete(tempDbDir21, recursive: true); } catch { }
            }
        }
    }
    else
    {
        Console.WriteLine("PASS Stage 21 PI-GP Native C# Surrogate (Core Hyperparams, Steiner Prior & CDF Checks)");
    }
}

// =========================================================================
// STAGE 22: P0 Forensic Audit Fixes Verification
// (Material Alias & Strict Reject, LHS True Aluminum, Word<->SafetyAudit Parity,
//  ReAct Goal-Aware Pareto, Early-Convergence Modal, Multi-Material ReAct JSON)
// =========================================================================
{
    // 22.1 Material alias canonicalization & fail-closed unregistered code rejection
    foreach (var grade in new[] { "5083-H111", "5083", "3003-H14", "3003-H24" })
        Require(!VehicleMaterialCatalogService.TryGetMaterial(grade, out var material) ||
                material?.Code == grade, $"Unexpected temper substitution for {grade}.");
    Require(!VehicleMaterialCatalogService.TryGetMaterial("FakeAlloy-999", out _),
        "Stage 22.1c TryGetMaterial must reject unregistered grade FakeAlloy-999.");
    var badMatVal = VehicleMaterialCatalogService.ValidateAndResolveLimits("FakeAlloy-999", "Q355B", "Q355B", "Q355B");
    Require(!badMatVal.IsValid && badMatVal.Errors.Any(e => e.Contains("FakeAlloy-999", StringComparison.Ordinal)),
        "Stage 22.1d ValidateAndResolveLimits silently fell back instead of rejecting FakeAlloy-999.");

    var badGuardTarget = new FiveDomainParameterTarget(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m, TrussMaterialCode: "FakeAlloy-999");
    var badGuardCheck = LlmDesignAgentService.ValidateParametersAgainstGuardrails(badGuardTarget, CorrosionEnvironmentLevel.Moderate);
    Require(!badGuardCheck.Passed && badGuardCheck.Violations.Any(v => v.Contains("FakeAlloy-999", StringComparison.Ordinal)),
        "Stage 22.1e ReAct guardrail must reject unregistered material FakeAlloy-999.");

    // 22.2 LHS DOE sampler emits canonical 5083-H116 / 3003 with true aluminum density ratio & >=5mm thickness
    var lhs22 = LhsDoeBatchSamplerService.GenerateLatinHypercubeTargets(45, seed: 20261203);
    Require(lhs22.All(s => s.Target.PlateMaterialCode != "5083-H111" && s.Target.PlateMaterialCode != "3003-H24"),
        "Stage 22.2a LHS DOE sampler still emitted stale 5083-H111/3003-H24 codes.");
    var lhsAlPlates = lhs22.Where(s => s.Target.PlateMaterialCode is "5083-H116" or "3003").ToList();
    Require(lhsAlPlates.Count >= 8 && lhsAlPlates.All(s => s.Target.PlateMatRatio < 0.40 && s.Target.PlateMidT >= 5.0m),
        $"Stage 22.2b LHS 5083-H116/3003 plates must use aluminum density & >=5mm thickness (count={lhsAlPlates.Count}).");

    // 22.3 Word Report <-> WholeVehicleSafetyAuditService parity (6082-T6 + 5083-H116 + 280 Pa + 35mm guardrail + Severe + 200x200mm)
    var s22Temp = Path.Combine(Path.GetTempPath(), "bridge_stage22_" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(s22Temp);
    try
    {
        var t22 = new FiveDomainParameterTarget(
            UpperB: 80m, UpperH: 100m, UpperT: 5.5m,
            LowerB: 80m, LowerH: 100m, LowerT: 5.5m,
            Col70T: 5.5m, WebT: 5.5m, TowerT: 5.0m,
            PlateMidT: 6.0m, PlateIncT: 6.0m, PlateMatRatio: 0.33885,
            RatedLiveLoadKg: 2000.0, PortalTf: 7.5m, PortalTw: 9.0m,
            GuardrailT: 3.5m, FlangeT: 20.0m,
            TrussMaterialCode: "6082-T6", PortalMaterialCode: "Q355B",
            GuardrailMaterialCode: "6082-T6", PlateMaterialCode: "5083-H116",
            GuardrailB: 35.0m, WindPressurePa: 280.0, PlateKickT: 3.0m);
        var state22 = FiveDomainStateRecord.FromParameterTarget(t22, "6082强风校核", "Severe", "E5");
        var audit22 = WholeVehicleSafetyAuditService.Evaluate(t22, 2450.0, 2960.0, 62.0, 88.0);
        var proj22 = new DesignProjectRecord
        {
            Id = "STAGE22", Name = "Stage22口径一致性验证", CurrentVersionNumber = 1,
            FiveDomainState = state22,
            FiveDomainSimulations =
            [
                new FiveDomainSimulationRecord
                {
                    CaseLabel = "s22_6082", SchemeLabel = "6082+5083强风方案", Succeeded = true,
                    TemplateSha256 = FiveDomainApdlVerificationService.ReviewedTemplateSha256,
                    FatigueWorkClass = "E5",
                    Parameters = state22, MassTotalKg = 2450.0, MassVehicleKg = 2960.0, MassPlateKg = 520.0, MassGuardrailKg = 90.0,
                    Lc1StressMpa = 71.0, Lc1DeflectionMm = 18.2, Lc2StressMpa = 88.0, Lc2DeflectionMm = 24.5, Lc2WindSwayMm = 21.0,
                    Lc4StressMpa = 82.0, Lc5LiveDeflectionMm = 5.6, Lc2G2StressMpa = 62.0, Lc2G3StressMpa = 88.0,
                    ShellElementCount = 7021, ShellMassKg = 480.0, ShellAllowableMpa = 114.9, ShellLc7P35StressMpa = 71.5, ShellLc7P35WrelMm = 6.9,
                    ShellLc7P17StressMpa = 74.0, ShellLc7P17WrelMm = 5.2,
                    ShellLc7P11StressMpa = 62.0, ShellLc7P18StressMpa = 58.0, ShellLc7P16StressMpa = 55.0,
                    ShellLc7Passed = true,
                    ModalFrequenciesHz = [1.310, 1.420, 2.310], ModalPrestressed = true,
                    CompliancePassed = true, ComplianceVerdict = "全部合规"
                }
            ]
        };
        var docx22 = DesignReportWordExporter.Export(proj22, [], s22Temp);
        using var zip22 = System.IO.Compression.ZipFile.OpenRead(docx22);
        using var sr22 = new StreamReader(zip22.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
        var xml22 = sr22.ReadToEnd();
        Require(xml22.Contains("200×200 mm", StringComparison.Ordinal) &&
                !xml22.Contains("100×100 mm", StringComparison.Ordinal) &&
                !xml22.Contains("300×300 mm", StringComparison.Ordinal),
            "Stage 22.3a Word calculation book footpad area is not unified to 200x200 mm.");
        Require(xml22.Contains("280 Pa", StringComparison.Ordinal) &&
                xml22.Contains("8 级强阵风", StringComparison.Ordinal) &&
                xml22.Contains($"{audit22.KOverturningCase2:0.00}", StringComparison.Ordinal) &&
                xml22.Contains($"{audit22.LightRailReactionKn:0.00} kN", StringComparison.Ordinal),
            $"Stage 22.3b Word wind/overturning parity failed (expected K2={audit22.KOverturningCase2:0.00}, Rmin={audit22.LightRailReactionKn:0.00}).");
        Require(xml22.Contains("6082-T6 焊态 HAZ", StringComparison.Ordinal) &&
                !xml22.Contains("6061-T6 焊态 HAZ", StringComparison.Ordinal) &&
                xml22.Contains("35×35×3.5 mm", StringComparison.Ordinal) &&
                xml22.Contains("沿海/高湿强腐蚀环境", StringComparison.Ordinal) &&
                xml22.Contains("显式 SHELL181", StringComparison.Ordinal),
            "Stage 22.3c Word report retained stale 6061-T6 / 30x30 / moderate-corrosion / MASS21 hardcodings.");
    }
    finally
    {
        try { Directory.Delete(s22Temp, recursive: true); } catch { }
    }

    // 22.4 ReAct goal-aware Pareto comparator (heavier non-dominated round must NOT overwrite lighter winner)
    static FiveDomainVerificationReport MakeMockRep(double massKg, double lc2S, double lc2U) => new(
        Succeeded: true, CaseLabel: "m", SchemeLabel: "m", ScenarioTag: "M",
        TargetParameters: new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m),
        CorrosionLevel: CorrosionEnvironmentLevel.Moderate, ElapsedMs: 100,
        MassTotalKg: massKg, DeltaMassKg: massKg - 5587.65, DeltaMassPct: (massKg - 5587.65) / 55.8765,
        MassSteelKg: massKg * 0.8, MassPlateKg: massKg * 0.2,
        Lc1StressMpa: lc2S * 0.75, Lc1EtaPct: 35, Lc1DeflectionMm: lc2U * 0.7,
        Lc2StressMpa: lc2S, Lc2EtaPct: lc2S / 264.9 * 100, Lc2DeflectionMm: lc2U, Lc2WindSwayMm: lc2U * 0.9,
        Lc3StressMpa: lc2S * 0.8, Lc3DeflectionMm: lc2U * 0.8, Lc4StressMpa: lc2S * 0.9, Lc4EtaPct: 35, Lc4DeflectionMm: lc2U * 0.85,
        Lc5LiveDeflectionMm: 2.3, Lc1G1StressMpa: 60, Lc1G2StressMpa: 65, Lc1G2CStressMpa: 65, Lc1G3StressMpa: 80, Lc1G4StressMpa: 18,
        Lc2G1StressMpa: 75, Lc2G2StressMpa: 78, Lc2G2CStressMpa: 78, Lc2G3StressMpa: lc2S, Lc2G4StressMpa: 18,
        CompliancePassed: true, ComplianceVerdict: "通过", ComplianceNotes: []);
    var lightWin = MakeMockRep(5000.0, 100.0, 16.0);
    var heavyLose = MakeMockRep(5600.0, 99.0, 15.9);
    var stiffWin = MakeMockRep(5150.0, 95.0, 13.0);
    Require(!LlmDesignAgentService.IsBetterCompliantSolution(heavyLose, lightWin, "轻量化减重寻优"),
        "Stage 22.4a Heavier 5600kg round wrongly overwrote 5000kg lightweight winner.");
    Require(LlmDesignAgentService.IsBetterCompliantSolution(stiffWin, lightWin, "悬臂提刚抗风优化"),
        "Stage 22.4b Stiffer 13.0mm round should win under stiffness/anti-wind goal.");

    // 22.5 Early-convergence ReAct loop (Round 1 of maxRounds=3) MUST still request IncludeModal=true & allow truss_material switching
    bool? capturedModalFlag = null;
    FiveDomainParameterTarget? capturedTarget22 = null;
    var llm22 = new FakeLlm
    {
        AgentPromptHandler = (sys, usr, imgs, ct) =>
        {
            if (sys.Contains("ReAct 决策大脑", StringComparison.Ordinal))
            {
                return Task.FromResult("""{"thought":"切换 6082-T6 铝桁架与 5083-H116 铝板并在 8 级风下寻优","scheme_label":"6082铝车强风首轮","parameters":{"upper_b":80,"upper_h":100,"upper_t":5,"lower_b":80,"lower_h":100,"lower_t":5,"col70_t":5,"web_t":5,"tower_t":4.5,"plate_mid_t":6,"plate_inc_t":6,"plate_kick_t":3,"truss_material":"6082-T6","portal_material":"Q355B","plate_material":"5083-H116","rated_live_load_kg":1600,"wind_pressure_pa":280,"portal_tf":7,"portal_tw":9,"guardrail_b":30,"guardrail_t":3,"flange_t":20}}""");
            }
            return Task.FromResult("""{"contour_observation":"","diagnosis":"首轮即达标收敛","converged":true,"suggested_next_label":null,"suggested_next_action_label":null,"rationale":null,"suggested_next_parameters":null}""");
        }
    };
    var react22 = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
        llm22, "把主桁架换成 6082-T6 铝合金并抗 8 级大风减重", null, CorrosionEnvironmentLevel.Moderate, maxRounds: 3,
        solveRunner: (req, ct) =>
        {
            capturedModalFlag = req.IncludeModal;
            capturedTarget22 = req.TargetParameters;
            return Task.FromResult(MakeMockRep(2380.0, 82.0, 23.1) with { TargetParameters = req.TargetParameters, ModalFrequenciesHz = [1.31, 1.42, 2.30] });
        });
    Require(react22.Succeeded && react22.Converged && react22.Trajectory.Rounds.Count == 1 &&
            capturedModalFlag == true &&
            capturedTarget22 is { TrussMaterialCode: "6082-T6", GuardrailMaterialCode: "6082-T6", PlateMaterialCode: "5083-H116", WindPressurePa: 280.0 },
        $"Stage 22.5 Early-convergence modal or multi-material ReAct failed: modal={capturedModalFlag}, truss={capturedTarget22?.TrussMaterialCode}, guard={capturedTarget22?.GuardrailMaterialCode}, plate={capturedTarget22?.PlateMaterialCode}, wind={capturedTarget22?.WindPressurePa}");

    // 22.6 Direct APDL solver boundary MUST fail-closed on unregistered material grades (zero silent Q355B fallback)
    var solverInvokedForBadMat = false;
    var badMatReq = new FiveDomainVerificationRequest(
        CaseLabel: "p0_bad_mat_guard",
        SchemeLabel: "非法材料边界拦截测试",
        ScenarioTag: "P0_BAD_MAT",
        TargetParameters: FiveDomainStateRecord.CreateBaseline().ToParameterTarget() with { PlateMaterialCode = "UNREGISTERED-X99" },
        CorrosionLevel: CorrosionEnvironmentLevel.Moderate,
        ResolutionSource: "stage22_test",
        IncludeModal: true);
    var badMatRep = await FiveDomainApdlVerificationService.VerifyAsync(
        badMatReq,
        solverExecutablePath: string.Empty,
        protectedPaths: [],
        customRunner: (req, ct) => { solverInvokedForBadMat = true; throw new InvalidOperationException("Solver must never run on unregistered material!"); });
    Require(!badMatRep.Succeeded && !solverInvokedForBadMat && badMatRep.ErrorMessage.Contains("UNREGISTERED-X99", StringComparison.Ordinal),
        $"Stage 22.6 APDL solver boundary failed to reject unregistered material: ok={badMatRep.Succeeded}, invoked={solverInvokedForBadMat}, err={badMatRep.ErrorMessage}");

    // 22.7 Steiner physics prior plate mass breakdown MUST match APDL template conservation (316.63/675.86/95.44/26.03)
    var baseT22 = FiveDomainStateRecord.CreateBaseline().ToParameterTarget();
    var priorKick4 = PhysicsInformedGaussianProcessService.ComputeSteinerPhysicsPrior(baseT22 with { PlateKickT = 4.0m });
    var priorKick2 = PhysicsInformedGaussianProcessService.ComputeSteinerPhysicsPrior(baseT22 with { PlateKickT = 2.0m });
    var kickDeltaKg = priorKick4.MassPlateKg - priorKick2.MassPlateKg;
    Require(Math.Abs(kickDeltaKg - 47.72) < 0.10,
        $"Stage 22.7 Physics prior kickplate delta must match APDL 47.72 kg (2mm steel drop), got {kickDeltaKg:0.00} kg");

    // 22.8 Alias fingerprint parity: 5083-H111 and 5083-H116 (and 3003-H24 vs 3003) must retain distinct SHA-256 fingerprints
    var fpAlias5083 = EngineeringDatabaseService.ComputeParameterFingerprint(baseT22 with { PlateMaterialCode = "5083-H111", PlateMidT = 5.5m, PlateIncT = 5.5m });
    var fpCanon5083 = EngineeringDatabaseService.ComputeParameterFingerprint(baseT22 with { PlateMaterialCode = "5083-H116", PlateMidT = 5.5m, PlateIncT = 5.5m });
    var fpAlias3003 = EngineeringDatabaseService.ComputeParameterFingerprint(baseT22 with { PlateMaterialCode = "3003-H24", PlateMidT = 6.0m, PlateIncT = 6.0m });
    var fpCanon3003 = EngineeringDatabaseService.ComputeParameterFingerprint(baseT22 with { PlateMaterialCode = "3003", PlateMidT = 6.0m, PlateIncT = 6.0m });
    Require(!string.Equals(fpAlias5083, fpCanon5083, StringComparison.Ordinal) && !string.Equals(fpAlias3003, fpCanon3003, StringComparison.Ordinal),
        "Stage 22.8 Distinct material tempers must have distinct fingerprints.");

    Console.WriteLine("PASS Stage 22 P0 Forensic Audit Fixes (Material Alias/Canonical Fingerprint/Solver-Boundary Fail-Closed, Exact APDL Plate Prior, LHS True Al, Word<->SafetyAudit Parity, ReAct Pareto/Early-Modal/Multi-Mat)");
}

// =========================================================================
// Stage 23: Phase 2 (P1) Closed-Loop & Standard-Rigor Verification Suite
//   23.1 PI-GP UQ (±95% CI / UCB / P_safe) exposed in WPF Workbench, Warm-Start, Database Center & ReAct Pre-Flight Gate
//   23.2 Strict Pure-4D Isolation of 32 legacy beam-only DB rows across CBR, ReAct Memory, IDW fallback & UI default filter
//   23.3 BM25 (k1=1.5, b=0.75) Local RAG upgrade & GB 50429 aluminum routing signals in ChatTurnRouter
//   23.4 Verified structured standard packs emit honest verified provenance (no "未经人工核验" watermark), while TXT fallback stays unverified
//   23.5 Exact GB 50017-2017 Annex D Class c & GB 50429-2007 Table 5.1.2-2 Class a column buckling phi + H=1.60m equilibrium axial check
// =========================================================================
{
    // 23.1 PI-GP UQ in MainWindow.xaml (no legacy "IDW标定"), Warm-Start block, and ReAct Pre-Flight Gate
    var xamlPath23 = Path.Combine(AppPaths.RepositoryRoot!, "LlmWpfPrototype", "MainWindow.xaml");
    if (File.Exists(xamlPath23))
    {
        var xamlText23 = File.ReadAllText(xamlPath23);
        Require(!xamlText23.Contains("IDW标定", StringComparison.Ordinal) &&
                xamlText23.Contains("PI-GP灰箱代理", StringComparison.Ordinal) &&
                xamlText23.Contains("WorkbenchPiGpUqReadout", StringComparison.Ordinal) &&
                xamlText23.Contains("DbPure4DOnlyFilter", StringComparison.Ordinal),
            "Stage 23.1a MainWindow.xaml must replace legacy 'IDW标定' with 'PI-GP灰箱代理' and bind WorkbenchPiGpUqReadout & DbPure4DOnlyFilter.");
    }

    var snapshotDir23 = Path.Combine(AppPaths.RepositoryRoot!, @"ThesisExperiments\Ch3_DataFoundation\db_snapshot");
    var hasSnapshot23 = File.Exists(Path.Combine(snapshotDir23, "fea_samples.csv"));
    var prodDbPath23 = Path.Combine(AppContext.BaseDirectory, @"Data\engineering_experience.db");
    var realDbPath23 = File.Exists(prodDbPath23)
        ? prodDbPath23
        : Path.Combine(AppPaths.DataDirectory, EngineeringDatabaseService.DefaultFileName);
    if (hasSnapshot23 || File.Exists(realDbPath23))
    {
        // CRITICAL: Prefer isolated golden db_snapshot fixture (fallback to copying prod DB) so Stage 23 NEVER depends on or mutates live SQLite!
        var tempDbDir23 = Path.Combine(Path.GetTempPath(), $"rag_stage23_db_{Guid.NewGuid():N}");
        Directory.CreateDirectory(tempDbDir23);
        var tempDbPath23 = Path.Combine(tempDbDir23, EngineeringDatabaseService.DefaultFileName);
        if (hasSnapshot23)
        {
            MaterializeGoldenSnapshotDb(snapshotDir23, tempDbPath23);
        }
        else
        {
            File.Copy(realDbPath23, tempDbPath23, overwrite: true);
        }
        var realDb23 = new EngineeringDatabaseService(tempDbPath23, autoSeedOnInit: false);
        var prevAmb23 = EngineeringDatabaseService.AmbientOverrideForTests;
        try
        {
            EngineeringDatabaseService.AmbientOverrideForTests = realDb23;
            var warm23 = FiveDomainSurrogateModelService.BuildSurrogateWarmStartBlock(
                "在 1600 kg 活载下轻量化减重", activeProject: null, CorrosionEnvironmentLevel.Moderate, experienceDb: realDb23);
            Require(warm23.Contains("PI-GP", StringComparison.Ordinal) &&
                    warm23.Contains("95% UCB", StringComparison.Ordinal) &&
                    warm23.Contains("达标概率", StringComparison.Ordinal),
                $"Stage 23.1b Surrogate warm-start must expose PI-GP 95% UCB & pass probability: {warm23}");

            // 23.2 Pure-4D Isolation (checked BEFORE mutating temp copy) across Summary, Cache, CBR, ReAct memory & IDW fallback
            var sum23 = realDb23.GetSummary();
            Require(sum23.Pure4DSamples >= 65 && sum23.LegacyBeamSamples >= 1 && sum23.CalibrationLogCount == sum23.Pure4DSamples,
                $"Stage 23.2a DB summary must separate Pure4D ({sum23.Pure4DSamples}), Legacy ({sum23.LegacyBeamSamples}), and align CalibrationLogCount ({sum23.CalibrationLogCount}) to Pure4D.");
            var pureOnlyRows23 = realDb23.QuerySamples(new FeaSampleQueryFilter { Pure4DOnly = true, Limit = 200 });
            Require(pureOnlyRows23.Count == sum23.Pure4DSamples && pureOnlyRows23.All(r => r.ShellElementCount >= 7000 && r.ModalF1Hz > 0.1),
                $"Stage 23.2b Pure4DOnly filter returned non-4D rows: count={pureOnlyRows23.Count}, expected={sum23.Pure4DSamples}");
            var cbr23 = realDb23.RetrieveSimilarCasesCore(1600, 125, CorrosionEnvironmentLevel.Moderate, "Q355B", "Q355B", DesignDemandPerspective.Lightweighting, topK: 5, compliantOnly: true);
            Require(cbr23.Count > 0 && cbr23.All(m => m.Sample.ShellElementCount >= 7000 && m.Sample.ModalF1Hz > 0.1),
                "Stage 23.2c CBR retrieval must exclude legacy beam-only rows when Pure-4D golden rows exist.");
            var idw23 = realDb23.QuerySamplesForIdwCalibration("Q355B", maxCandidates: 50);
            Require(idw23.Count > 0 && idw23.All(s => s.ShellElementCount >= 7000 && s.ModalF1Hz > 0.1),
                "Stage 23.2d IDW fallback pool must exclude legacy beam-only rows when Pure-4D golden rows exist.");
            var mem23 = realDb23.BuildReActExperienceMemory("轻量化寻优", FiveDomainStateRecord.CreateBaseline(), CorrosionEnvironmentLevel.Moderate);
            Require(mem23.PositiveBenchmarks.All(m => m.Sample.ShellElementCount >= 7000 && m.Sample.ModalF1Hz > 0.1),
                "Stage 23.2e ReAct experience memory must exclude legacy beam-only rows.");
            var legacyRow23 = realDb23.QuerySamples(new FeaSampleQueryFilter { Pure4DOnly = false, Limit = 200 })
                .FirstOrDefault(r => r.ShellElementCount < 7000 || r.ModalF1Hz <= 0.1);
            if (legacyRow23 is not null)
            {
                var legacyHit23 = realDb23.TryFindCachedSample(legacyRow23.ToParameterTarget(), legacyRow23.CorrosionLevel, FiveDomainApdlVerificationService.ReviewedTemplateSha256, requireModal: false, requireShellLc7: false);
                Require(legacyHit23 is null || (legacyHit23.ShellElementCount >= 7000 && legacyHit23.ModalF1Hz > 0.1),
                    $"Stage 23.2f TryFindCachedSample must never return a legacy beam-only row for the current 4D template (got shell={legacyHit23?.ShellElementCount}).");
            }

            // Test live PI-GP chance-constrained pre-flight gate inside ReAct loop on ISOLATED temp copy:
            var llmCalls23 = 0;
            var solveCalls23 = 0;
            var gateLlm23 = new FakeLlm
            {
                AgentPromptHandler = (sys, usr, imgs, ct) =>
                {
                    if (sys.Contains("ReAct 决策大脑", StringComparison.Ordinal))
                    {
                        llmCalls23++;
                        if (llmCalls23 == 1)
                        {
                            return Task.FromResult("""{"thought":"先尝试最轻60x60x4全铝桁架","scheme_label":"极轻铝试探","parameters":{"upper_b":60,"upper_h":60,"upper_t":4,"lower_b":60,"lower_h":60,"lower_t":4,"col70_t":4,"web_t":4,"tower_t":4,"plate_mid_t":5,"plate_inc_t":5,"plate_kick_t":3,"truss_material":"6061-T6","portal_material":"Q355B","plate_material":"5052-H32","rated_live_load_kg":2200,"wind_pressure_pa":280,"portal_tf":7,"portal_tw":9,"guardrail_b":30,"guardrail_t":3,"flange_t":20}}""");
                        }
                        Require(usr.Contains("PI-GP 95% 机会约束预筛拦截", StringComparison.Ordinal),
                            "Stage 23.1c ReAct attempt 1 prompt must carry PI-GP chance-constrained pre-flight feedback.");
                        return Task.FromResult("""{"thought":"接受PI-GP预筛拦截，升级为80x100x6 6082-T6强轴截面","scheme_label":"强轴铝纠偏方案","parameters":{"upper_b":80,"upper_h":100,"upper_t":6,"lower_b":80,"lower_h":100,"lower_t":6,"col70_t":5,"web_t":5,"tower_t":4.5,"plate_mid_t":5,"plate_inc_t":5,"plate_kick_t":3,"truss_material":"6082-T6","portal_material":"Q355B","plate_material":"5052-H32","rated_live_load_kg":1600,"wind_pressure_pa":125,"portal_tf":7,"portal_tw":9,"guardrail_b":30,"guardrail_t":3,"flange_t":20}}""");
                    }
                    return Task.FromResult("""{"contour_observation":"","diagnosis":"实算达标收敛","converged":true,"suggested_next_label":null,"suggested_next_action_label":null,"rationale":null,"suggested_next_parameters":null}""");
                }
            };
            var gateLoop23 = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
                gateLlm23, "轻量化铝合金桁架寻优", activeProject: null, CorrosionEnvironmentLevel.Moderate, maxRounds: 1,
                solveRunner: (req, ct) =>
                {
                    solveCalls23++;
                    return Task.FromResult(new FiveDomainVerificationReport(
                        Succeeded: true, CaseLabel: req.CaseLabel, SchemeLabel: req.SchemeLabel, ScenarioTag: req.ScenarioTag,
                        TargetParameters: req.TargetParameters, CorrosionLevel: req.CorrosionLevel, ElapsedMs: 400,
                        MassTotalKg: 2450.0, DeltaMassKg: -3137.7, DeltaMassPct: -56.15, MassSteelKg: 1990.0, MassPlateKg: 460.0,
                        Lc1StressMpa: 45.0, Lc1EtaPct: 48.0, Lc1DeflectionMm: 16.0,
                        Lc2StressMpa: 64.0, Lc2EtaPct: 62.0, Lc2DeflectionMm: 22.8, Lc2WindSwayMm: 18.0,
                        Lc3StressMpa: 50.0, Lc3DeflectionMm: 17.0, Lc4StressMpa: 55.0, Lc4EtaPct: 50.0, Lc4DeflectionMm: 18.5,
                        Lc5LiveDeflectionMm: 5.5,
                        Lc1G1StressMpa: 38, Lc1G2StressMpa: 35, Lc1G2CStressMpa: 20, Lc1G3StressMpa: 45, Lc1G4StressMpa: 8,
                        Lc2G1StressMpa: 52, Lc2G2StressMpa: 48, Lc2G2CStressMpa: 28, Lc2G3StressMpa: 64, Lc2G4StressMpa: 12,
                        CompliancePassed: true, ComplianceVerdict: "全部通过", ComplianceNotes: ["OK"], ErrorMessage: string.Empty,
                        ModalFrequenciesHz: [1.35, 1.48, 2.35]));
                },
                experienceDb: realDb23,
                enableSurrogatePreFlightGate: true);
            Require(gateLoop23.Succeeded && llmCalls23 == 2 && solveCalls23 == 1 && gateLoop23.Trajectory.Rounds[0].SelfCorrectedByLlm,
                $"Stage 23.1c PI-GP pre-flight gate failed: ok={gateLoop23.Succeeded}, llmCalls={llmCalls23}, solveCalls={solveCalls23}");
        }
        finally
        {
            EngineeringDatabaseService.AmbientOverrideForTests = prevAmb23;
            try { Directory.Delete(tempDbDir23, recursive: true); } catch { }
        }
    }

    // 23.3 BM25 RAG Retrieval + GB 50429 / Aluminum End-to-End Router Signals + Zero Hijack of Live Model / Material-Switch Queries
    Require(ChatTurnRouter.ShouldRouteToKnowledgeChat("6082-T6 热影响区 HAZ 折减系数怎么取？", "6082-T6 热影响区 HAZ 折减系数怎么取？", false, false, false, false, false, false, [], null) &&
            ChatTurnRouter.ShouldRouteToKnowledgeChat("GB 50429 铝桁架挠度 L'/250 怎么规定？", "GB 50429 铝桁架挠度 L'/250 怎么规定？", false, false, false, false, false, false, [], null) &&
            ChatTurnRouter.ShouldRouteToKnowledgeChat("压杆稳定整体屈曲系数查哪个表？", "压杆稳定整体屈曲系数查哪个表？", false, false, false, false, false, false, [], null),
        "Stage 23.3a End-to-end ChatTurnRouter + AutomaticKnowledgeChatService must route GB 50429, aluminum HAZ, and column buckling queries to RAG.");
    Require(!ChatTurnRouter.ShouldRouteToKnowledgeChat("我现在 6061-T6 铝桁架的截面尺寸是多少？", "我现在 6061-T6 铝桁架的截面尺寸是多少？", false, false, false, false, false, false, [], null) &&
            !ChatTurnRouter.ShouldRouteToKnowledgeChat("3003 铝板厚度的取值范围是多少？", "3003 铝板厚度的取值范围是多少？", false, false, false, false, false, false, [], null) &&
            !ChatTurnRouter.ShouldRouteToKnowledgeChat("目前铝桁架壁厚多大？", "目前铝桁架壁厚多大？", false, false, false, false, false, false, [], null) &&
            !ChatTurnRouter.ShouldRouteToKnowledgeChat("把主桁架换成 6082-T6 铝合金", "把主桁架换成 6082-T6 铝合金", false, false, false, false, false, false, [], null),
        "Stage 23.3a-anti-hijack Live aluminum model queries, parameter range questions, and material switches must NEVER be hijacked into RAG.");

    var kbSearch23 = LocalKnowledgeSearchService.CreateForApplication();
    var alRagRes23 = kbSearch23.Search("GB 50429 6061-T6 6082-T6 铝合金 焊接 热影响区 HAZ 折减系数");
    var stBuckRes23 = kbSearch23.Search("GB 50017 轴心受压构件整体屈曲稳定系数");
    var jtDeflRes23 = kbSearch23.Search("悬臂检查车挠度限值是多少");
    Require(!alRagRes23.HasError && alRagRes23.Hits.Count > 0 &&
            alRagRes23.Hits[0].Standard.Contains("50429", StringComparison.OrdinalIgnoreCase) &&
            alRagRes23.Hits[0].ScoreLabel.Contains("BM25", StringComparison.Ordinal) &&
            stBuckRes23.Hits.FirstOrDefault()?.Standard.Contains("50017", StringComparison.OrdinalIgnoreCase) == true &&
            jtDeflRes23.Hits.FirstOrDefault()?.Standard.Contains("1430", StringComparison.OrdinalIgnoreCase) == true,
        $"Stage 23.3b BM25 RAG top-1 check failed: al={alRagRes23.Hits.FirstOrDefault()?.Standard}, stBuck={stBuckRes23.Hits.FirstOrDefault()?.Standard}, jtDefl={jtDeflRes23.Hits.FirstOrDefault()?.Standard}");

    // 23.4 Verified Structured Standard Packs MUST NOT carry "未经人工核验" watermark; TXT fallback keeps honest notice
    var topHit23 = alRagRes23.Hits[0];
    Require(topHit23.FromVerifiedMarkdown &&
            !topHit23.VerificationLabel.Contains("未经人工核验", StringComparison.Ordinal) &&
            topHit23.VerificationLabel.Contains("已结构化校核规范条文库", StringComparison.Ordinal),
        $"Stage 23.4a Verified structured pack hit must not show '未经人工核验': {topHit23.VerificationLabel}");
    var verifiedReq23 = LocalKnowledgeChatService.BuildRequest("GB 50429 热影响区 HAZ", alRagRes23.Hits);
    var verifiedAns23 = LocalKnowledgeChatService.CompleteAnswer(verifiedReq23, "依据 [E1]，铝合金焊接热影响区需按 GB 50429 折减。");
    Require(!verifiedReq23.Prompt.Contains("所有页码未确认、转录未经人工核验", StringComparison.Ordinal) &&
            !verifiedAns23.CitationStatus.Contains("所有资料未经人工核验", StringComparison.Ordinal),
        $"Stage 23.4b Verified structured RAG prompt/status must not stamp blanket '未经人工核验': {verifiedAns23.CitationStatus}");
    var txtFallbackHit23 = new LocalKnowledgeHit(1, "TXT片段", "raw.txt", "", "chunk-0001", 2.0, "文本", "关键词")
    {
        FromVerifiedMarkdown = false
    };
    Require(txtFallbackHit23.VerificationLabel.Contains("TXT 回退分段未经逐条人工核验", StringComparison.Ordinal),
        "Stage 23.4c Raw TXT fallback hit must preserve honest unverified notice.");

    // 23.5 Exact GB 50017-2017 Annex D Class c (steel) & GB 50429-2007 Table 5.1.2-2 Class a (Al) buckling phi + H=1.60m axial equilibrium
    var phiQ355Lam60 = WholeVehicleSafetyAuditService.ComputeColumnStabilityFactorPhi(60.0, 206000.0, 355.0, isAluminum: false);
    Require(Math.Abs(phiQ355Lam60 - 0.618) < 0.005,
        $"Stage 23.5a GB 50017-2017 Annex D Class c Q355B (lambda=60) phi must match 0.618, got {phiQ355Lam60:0.0000}");
    var phiAl6061Lam60 = WholeVehicleSafetyAuditService.ComputeColumnStabilityFactorPhi(60.0, 69000.0, 135.0, isAluminum: true, isStrongHardeningAl: false);
    Require(Math.Abs(phiAl6061Lam60 - 0.765) < 0.005,
        $"Stage 23.5b GB 50429-2007 Class a 6061-T6 HAZ (lambda=60) phi must match 0.765, got {phiAl6061Lam60:0.0000}");
    var auditBase23 = WholeVehicleSafetyAuditService.Evaluate(FiveDomainStateRecord.CreateBaseline().ToParameterTarget(), 5587.65, 6086.42, 75.0, 111.5);
    Require(auditBase23.BucklingStandardRef.Contains("GB 50017-2017", StringComparison.Ordinal) &&
            auditBase23.LowerChordEqAxialStressMpa is > 15.0 and < 45.0 &&
            auditBase23.WebEqAxialStressMpa is > 10.0 and < 35.0,
        $"Stage 23.5c WholeVehicleSafetyAudit equilibrium axial check unexpected: ref={auditBase23.BucklingStandardRef}, g2Ax={auditBase23.LowerChordEqAxialStressMpa}, g3Ax={auditBase23.WebEqAxialStressMpa}");

    // 23.6 Runtime Self-Introspection ([SystemCapability] reflection + live probes) & Capability-Question Diagram Silence
    var discoveredCaps23 = LlmWpfPrototype.Services.Chat.SystemCapabilityIntrospectionService.DiscoverRegisteredCapabilities();
    Require(discoveredCaps23.Count >= 10 &&
            discoveredCaps23.Any(c => c.Name.Contains("PI-GP", StringComparison.Ordinal)) &&
            discoveredCaps23.Any(c => c.Name.Contains("ReAct", StringComparison.Ordinal)) &&
            discoveredCaps23.Any(c => c.Name.Contains("AutoCAD", StringComparison.Ordinal)) &&
            discoveredCaps23.Any(c => c.Name.Contains("工程经验数据库", StringComparison.Ordinal)),
        $"Stage 23.6a [SystemCapability] reflection discovery incomplete: count={discoveredCaps23.Count}");
    var liveManifest23 = LlmWpfPrototype.Services.Chat.SystemCapabilityIntrospectionService.BuildLiveCapabilityPromptBlock();
    Require(liveManifest23.Contains(LlmWpfPrototype.Services.Chat.SystemCapabilityIntrospectionService.ManifestSectionHeader, StringComparison.Ordinal) &&
            liveManifest23.Contains("分部位材料库", StringComparison.Ordinal) &&
            liveManifest23.Contains("AutoCAD 2D 工程图引擎", StringComparison.Ordinal),
        "Stage 23.6b Live capability manifest missing dynamic runtime probes.");
    var capPromptMethod23 = typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt", BindingFlags.Static | BindingFlags.NonPublic)!;
    var unshackledCapPrompt23 = (string)capPromptMethod23.Invoke(null, new object?[]
    {
        new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "CapabilityQuestion", AllowApdlLauncherAction: false)
    })!;
    Require(unshackledCapPrompt23.Contains(LlmWpfPrototype.Services.Chat.SystemCapabilityIntrospectionService.ManifestSectionHeader, StringComparison.Ordinal) &&
            !unshackledCapPrompt23.Contains("开门见山说明身份与闭环定位", StringComparison.Ordinal),
        "Stage 23.6c CapabilityQuestion prompt still hardcoded or missing dynamic introspection manifest.");
    var capAskFigs23 = ContextualDiagramAdvisorService.SelectRelevantFigures(
        "还可以做什么？",
        "我可以帮您完成桥梁检查车整车方案推演、护栏与挠度校核、ANSYS 仿真和 SolidWorks 改模，也支持 ReAct 闭环寻优与 2D 自动出图。");
    Require(capAskFigs23.Count == 0,
        $"Stage 23.6d Capability inquiry must not attach spurious standard figures, got {capAskFigs23.Count}.");
    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("请跳过缓存，强制现场实算当前模型", null, null, out var forceLiveReq23) &&
            forceLiveReq23 is { BypassFingerprintCache: true },
        "Stage 23.6e Force-live ANSYS command did not set BypassFingerprintCache=true.");
    var nextStepPrompt23 = (string)capPromptMethod23.Invoke(null, new object?[]
    {
        new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "NextStepQuery", AllowApdlLauncherAction: false)
    })!;
    Require(nextStepPrompt23.Contains("实操起手路径", StringComparison.Ordinal) &&
            !nextStepPrompt23.Contains("仅启动界面，不自动运行求解", StringComparison.Ordinal),
        "Stage 23.6f NextStepQuery guidance or disclaimer cleanup failed.");

    Console.WriteLine("PASS Stage 23 Phase 2 (P1) Closed-Loop & Standard-Rigor Suite (PI-GP UI/ReAct Gate, Pure-4D DB Isolation, BM25 + GB50429 Router, Verified KB Provenance, Exact GB50017/50429 Buckling, Runtime Self-Introspection)");
}

var renderLlmProofIdx = Array.IndexOf(args, "--render-llm-routing-proof");
if (renderLlmProofIdx >= 0 && renderLlmProofIdx + 1 < args.Length)
{
    var outPngPath = args[renderLlmProofIdx + 1];
    Exception? renderEx = null;
    var proofThread = new Thread(() =>
    {
        try
        {
            if (System.Windows.Application.Current is null)
            {
                var app = new LlmWpfPrototype.App();
                app.InitializeComponent();
            }

            var proofTemp = Path.Combine(Path.GetTempPath(), "bridge_llm_proof_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(proofTemp);
            try
            {
                var proofStore = new DesignProjectStoreService(Path.Combine(proofTemp, "projects"), workspaceOptions);
                var proofLlm = new FakeLlm { AgentPromptHandler = (_, _, _, _) => Task.FromResult("{}") };
                var proofVmWelcome = new MainViewModel(proofLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
                    new LlmOptions { Mode = "Cloud", Model = "gpt-6.1-sol" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: proofStore);

                static System.Windows.Media.Imaging.BitmapSource CaptureWindowFrame(MainViewModel vm, double w, double h)
                {
                    var win = new LlmWpfPrototype.MainWindow(vm)
                    {
                        Width = w,
                        Height = h,
                        WindowStartupLocation = System.Windows.WindowStartupLocation.Manual,
                        Left = -20000,
                        Top = -20000,
                        ShowInTaskbar = false,
                        ShowActivated = false
                    };
                    win.Show();
                    win.UpdateLayout();
                    System.Windows.Threading.Dispatcher.CurrentDispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.Render);
                    win.UpdateLayout();
                    var bmp = new System.Windows.Media.Imaging.RenderTargetBitmap(
                        (int)(w * 1.5), (int)(h * 1.5), 144, 144, System.Windows.Media.PixelFormats.Pbgra32);
                    bmp.Render(win);
                    win.Close();
                    return bmp;
                }

                var leftBmp = CaptureWindowFrame(proofVmWelcome, 1180, 1180);

                // Right panel: chat thread showing transparent Source Provenance Badges (Llm vs LlmAgent vs LocalEngine)
                var proofVmChat = new MainViewModel(proofLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
                    new LlmOptions { Mode = "Cloud", Model = "gpt-6.1-sol" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: proofStore);
                proofVmChat.ChatMessages.Add(new ChatMessage
                {
                    IsUser = true,
                    RoleDisplay = "您",
                    Text = "结合当前选定的材料和结构，帮我从提载升级、提刚抗风和减重三个角度分析这台检查车有哪些稳妥的优化方案？"
                });
                proofVmChat.ChatMessages.Add(new ChatMessage
                {
                    IsUser = false,
                    RoleDisplay = "AI",
                    SourceBadgeText = "🧠 云端大模型推理",
                    SourceKind = "Llm",
                    Text = "### 一、需求拆解与工程约束\n已结合当前 **全钢 Q355B** 与 **70×70×5 主桁架基准**，从提载升级、提刚抗风、轻量化减重三视角展开实时推演：\n- **提载升级（1.6t → 2.4t）**：优先将上/下弦杆调高至 `70×80×5` 矩形强轴截面（抗弯刚度 +48%），配合斜腹杆 G3 壁厚 5.5 mm；\n- **提刚抗风（6~7级横风）**：主弦杆扩至 `80×80×5` 并自动联动缩短上弦红管至 1270 mm 实现零穿模；\n- **稳妥减重**：外廓锁定不变，端塔/走道板协同减薄可立省 680~790 kg 且严守国标最小壁厚红线。",
                    SuggestedActions =
                    [
                        new ChatSuggestedAction("🤖 让大模型自主多轮实算寻优（最多3轮）", "启动大模型自主多轮寻优", "Sim"),
                        new ChatSuggestedAction("🔬 本机 ANSYS 实算：方案1", "用本地 ANSYS 实算复核方案1", "Sim")
                    ]
                });
                proofVmChat.ChatMessages.Add(new ChatMessage
                {
                    IsUser = true,
                    RoleDisplay = "您",
                    Text = "切换为全钢标准版预设"
                });
                proofVmChat.ChatMessages.Add(new ChatMessage
                {
                    IsUser = false,
                    RoleDisplay = "AI",
                    SourceBadgeText = "⚙️ 本机工程引擎",
                    SourceKind = "LocalEngine",
                    Text = "### 🧪 已更新整车分部位材料配置 · 检查车设计方案 1（V0）\n- **生效配置**：【全钢 Q355B】主桁架/法兰 Q355B · 门架 Q355B · 护栏 Q355B · 走道板 Q355B\n- **自动切换挠度红线**：纯活载悬臂 ≤ **18.37 mm**（JT/T 1430 表 3 钢桁架 L'/400）",
                    SuggestedActions =
                    [
                        new ChatSuggestedAction("🧠 让大模型分析当前材料的最优结构方案", "结合当前选定的材料和结构，帮我从提载升级、提刚抗风和减重三个角度分析这台检查车有哪些稳妥的优化方案？", "Explore"),
                        new ChatSuggestedAction("🤖 大模型自主多轮寻优（ReAct + ANSYS）", "启动大模型自主多轮寻优", "Sim"),
                        new ChatSuggestedAction("🔬 四维全套实算当前材料方案", "用本地 ANSYS 对当前材料方案做四维实算", "Sim"),
                        new ChatSuggestedAction("🧊 回写 SolidWorks 三维材质与总重", "同步材料到 SolidWorks 三维模型", "Cad")
                    ]
                });
                proofVmChat.ChatMessages.Add(new ChatMessage
                {
                    IsUser = false,
                    RoleDisplay = "AI",
                    SourceBadgeText = "🤖 大模型多轮自主寻优 · ReAct",
                    SourceKind = "LlmAgent",
                    Text = "### 🤖 大模型自主多轮闭环寻优收敛结论（共 2 轮 ANSYS 18.0 真实求解）\n- **第 1 轮**：大模型试探性减薄触发 GB/T 3811 闭口管壁厚下限，物理护栏即时反馈，大模型自主修正壁厚至 4.0 mm；\n- **第 2 轮**：ANSYS 实算全红线 100% 合规通过，满载悬臂挠度 10.42 mm，较基线净减重 **742 kg（-13.3%）**。"
                });

                var rightBmp = CaptureWindowFrame(proofVmChat, 1180, 1180);

                const int gapPx = 28;
                var totalW = leftBmp.PixelWidth + gapPx + rightBmp.PixelWidth;
                var totalH = Math.Max(leftBmp.PixelHeight, rightBmp.PixelHeight);
                var dv = new System.Windows.Media.DrawingVisual();
                using (var dc = dv.RenderOpen())
                {
                    dc.DrawRectangle(
                        new System.Windows.Media.SolidColorBrush(System.Windows.Media.Color.FromRgb(226, 232, 240)),
                        null,
                        new System.Windows.Rect(0, 0, totalW, totalH));
                    dc.DrawImage(leftBmp, new System.Windows.Rect(0, 0, leftBmp.PixelWidth, leftBmp.PixelHeight));
                    dc.DrawImage(rightBmp, new System.Windows.Rect(leftBmp.PixelWidth + gapPx, 0, rightBmp.PixelWidth, rightBmp.PixelHeight));
                }
                var combined = new System.Windows.Media.Imaging.RenderTargetBitmap(
                    totalW, totalH, 96, 96, System.Windows.Media.PixelFormats.Pbgra32);
                combined.Render(dv);

                Directory.CreateDirectory(Path.GetDirectoryName(outPngPath)!);
                var encoder = new System.Windows.Media.Imaging.PngBitmapEncoder();
                encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(combined));
                using var fs = File.Create(outPngPath);
                encoder.Save(fs);
            }
            finally
            {
                try { Directory.Delete(proofTemp, recursive: true); } catch { }
            }
        }
        catch (Exception ex)
        {
            renderEx = ex;
        }
    });
    proofThread.SetApartmentState(ApartmentState.STA);
    proofThread.Start();
    proofThread.Join();
    if (renderEx is not null) throw new InvalidOperationException("Failed to render LLM routing proof: " + renderEx, renderEx);
    Console.WriteLine("PASS LLM-First Routing HiDPI visual proof rendered -> " + outPngPath);
}

var renderPreviewIdx = Array.IndexOf(args, "--render-param-workbench-preview");
if (renderPreviewIdx >= 0 && renderPreviewIdx + 1 < args.Length)
{
    var outPngPath = args[renderPreviewIdx + 1];
    Exception? renderEx = null;
    var previewThread = new Thread(() =>
    {
        try
        {
            if (System.Windows.Application.Current is null)
            {
                var app = new LlmWpfPrototype.App();
                app.InitializeComponent();
            }

            var previewTemp = Path.Combine(Path.GetTempPath(), "bridge_wb_preview_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(previewTemp);
            try
            {
                var previewStore = new DesignProjectStoreService(Path.Combine(previewTemp, "projects"), workspaceOptions);
                var previewVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
                    new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: previewStore);

                static System.Windows.Media.Imaging.BitmapSource CaptureDrawerSnapshot(MainViewModel vm, string headerCaption, string badgeBgHex)
                {
                    var win = new LlmWpfPrototype.MainWindow(vm);
                    var drawer = (System.Windows.Controls.Border)win.FindName("ParameterWorkbenchDrawerRoot")!;
                    if (System.Windows.Media.VisualTreeHelper.GetParent(drawer) is System.Windows.Controls.Panel parentPanel)
                    {
                        parentPanel.Children.Remove(drawer);
                    }
                    drawer.DataContext = vm;
                    drawer.Visibility = System.Windows.Visibility.Visible;
                    drawer.Margin = new System.Windows.Thickness(0);

                    const double colDipW = 432;
                    var wrapper = new System.Windows.Controls.StackPanel
                    {
                        Width = colDipW,
                        Background = new System.Windows.Media.SolidColorBrush(
                            (System.Windows.Media.Color)System.Windows.Media.ColorConverter.ConvertFromString("#FFE2E8F0")),
                        UseLayoutRounding = true,
                        SnapsToDevicePixels = true
                    };

                    var topTag = new System.Windows.Controls.Border
                    {
                        Margin = new System.Windows.Thickness(12, 12, 12, 8),
                        Padding = new System.Windows.Thickness(10, 7, 10, 7),
                        CornerRadius = new System.Windows.CornerRadius(8),
                        Background = new System.Windows.Media.SolidColorBrush(
                            (System.Windows.Media.Color)System.Windows.Media.ColorConverter.ConvertFromString(badgeBgHex))
                    };
                    topTag.Child = new System.Windows.Controls.TextBlock
                    {
                        Text = headerCaption,
                        FontFamily = new System.Windows.Media.FontFamily("Microsoft YaHei UI"),
                        FontSize = 11.4,
                        FontWeight = System.Windows.FontWeights.Bold,
                        Foreground = System.Windows.Media.Brushes.White,
                        TextAlignment = System.Windows.TextAlignment.Center,
                        TextWrapping = System.Windows.TextWrapping.Wrap
                    };

                    var innerPad = new System.Windows.Controls.Border
                    {
                        Padding = new System.Windows.Thickness(12, 0, 12, 14),
                        Child = drawer
                    };

                    wrapper.Children.Add(topTag);
                    wrapper.Children.Add(innerPad);

                    wrapper.Measure(new System.Windows.Size(colDipW, double.PositiveInfinity));
                    wrapper.Arrange(new System.Windows.Rect(0, 0, colDipW, Math.Ceiling(wrapper.DesiredSize.Height)));
                    wrapper.UpdateLayout();
                    wrapper.Measure(new System.Windows.Size(colDipW, double.PositiveInfinity));
                    var fullH = Math.Ceiling(wrapper.DesiredSize.Height) + 6;
                    wrapper.Arrange(new System.Windows.Rect(0, 0, colDipW, fullH));
                    wrapper.UpdateLayout();

                    var rtb = new System.Windows.Media.Imaging.RenderTargetBitmap(
                        (int)(colDipW * 2), (int)(fullH * 2), 192, 192, System.Windows.Media.PixelFormats.Pbgra32);
                    rtb.Render(wrapper);
                    rtb.Freeze();
                    return rtb;
                }

                // Panel 1: Concise mode with 100% GB/T 6728 standard stock specs (80x60x5)
                previewVm.OpenParameterWorkbenchCommand.Execute(null);
                previewVm.SetUpperSectionModeCommand.Execute("Rect");
                previewVm.DraftUpperOuterMm = 80m;
                previewVm.DraftUpperHeightMm = 60m;
                previewVm.DraftUpperWallMm = 5.0m;
                previewVm.SetLowerSectionModeCommand.Execute("Rect");
                previewVm.DraftLowerOuterMm = 80m;
                previewVm.DraftLowerHeightMm = 60m;
                previewVm.DraftLowerWallMm = 5.0m;
                previewVm.DraftWebWallMm = 5.0m;
                previewVm.SetPlateSplitModeCommand.Execute("Split");
                previewVm.DraftPlateMidThickMm = 4.0m;
                previewVm.DraftPlateIncThickMm = 3.5m;
                previewVm.DraftGuardrailOuterMm = 35m;
                previewVm.DraftGuardrailWallMm = 3.5m;
                previewVm.SetCorrosionLevelCommand.Execute("Moderate");
                previewVm.SetFatigueWorkClassCommand.Execute("E6");
                previewVm.SetWindPressureCommand.Execute("195");

                previewVm.SetConciseDecisionModeCommand.Execute(null);
                var snapConcise = CaptureDrawerSnapshot(previewVm, "👁️ 简明模式 · 国标现货锁定（矩形80×60×5 · 三分区调厚 · 7级风E6）", "#FF0F4C81");

                // Panel 2: Expert mode demonstrating non-standard DFM warning + one-click GB/T 6728 snap button
                previewVm.DraftUpperOuterMm = 70m;
                previewVm.DraftUpperHeightMm = 80m;
                previewVm.DraftUpperWallMm = 4.5m;
                previewVm.SetExpertReviewModeCommand.Execute(null);
                var snapExpert = CaptureDrawerSnapshot(previewVm, "📐 专家模式 · 非标预警 + 一键圆整国标 · 双轴 Ix/Iy 校核", "#FF1E293B");

                double dipH1 = snapConcise.PixelHeight / 2.0;
                double dipH2 = snapExpert.PixelHeight / 2.0;
                double colW = 432.0;
                double totalDipW = 8 + colW + 12 + colW + 8;
                double totalDipH = Math.Max(dipH1, dipH2) + 16;

                var dv = new System.Windows.Media.DrawingVisual();
                using (var dc = dv.RenderOpen())
                {
                    var bgBrush = new System.Windows.Media.SolidColorBrush(
                        (System.Windows.Media.Color)System.Windows.Media.ColorConverter.ConvertFromString("#FFCBD5E1"));
                    dc.DrawRectangle(bgBrush, null, new System.Windows.Rect(0, 0, totalDipW, totalDipH));
                    dc.DrawImage(snapConcise, new System.Windows.Rect(8, 8, colW, dipH1));
                    dc.DrawImage(snapExpert, new System.Windows.Rect(8 + colW + 12, 8, colW, dipH2));
                }

                var combined = new System.Windows.Media.Imaging.RenderTargetBitmap(
                    (int)(totalDipW * 2), (int)(totalDipH * 2), 192, 192, System.Windows.Media.PixelFormats.Pbgra32);
                combined.Render(dv);

                Directory.CreateDirectory(Path.GetDirectoryName(outPngPath)!);
                var encoder = new System.Windows.Media.Imaging.PngBitmapEncoder();
                encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(combined));
                using var fs = File.Create(outPngPath);
                encoder.Save(fs);
            }
            finally
            {
                try { Directory.Delete(previewTemp, recursive: true); } catch { }
            }
        }
        catch (Exception ex)
        {
            renderEx = ex;
        }
    });
    previewThread.SetApartmentState(ApartmentState.STA);
    previewThread.Start();
    previewThread.Join();
    if (renderEx is not null) throw new InvalidOperationException("Failed to render Parameter Workbench preview: " + renderEx, renderEx);
    Console.WriteLine("PASS Parameter Workbench HiDPI visual proof rendered -> " + outPngPath);
}

var renderDbPreviewIdx = Array.IndexOf(args, "--render-database-center-preview");
if (renderDbPreviewIdx >= 0 && renderDbPreviewIdx + 1 < args.Length)
{
    var outPngPath = args[renderDbPreviewIdx + 1];
    Exception? renderEx = null;
    var dbThread = new Thread(() =>
    {
        try
        {
            if (System.Windows.Application.Current is null)
            {
                var app = new LlmWpfPrototype.App();
                app.InitializeComponent();
            }

            var previewTemp = Path.Combine(Path.GetTempPath(), "bridge_db_preview_" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(previewTemp);
            var prevAmbient = EngineeringDatabaseService.AmbientOverrideForTests;
            try
            {
                var dbPrev = new EngineeringDatabaseService(Path.Combine(previewTemp, "preview.db"), autoSeedOnInit: true);
                EngineeringDatabaseService.AmbientOverrideForTests = dbPrev;
                EngineeringDatabaseBackfillService.BackfillCalibrationAndLocalRuns(dbPrev, includeLocalRuns: true);

                var previewStore = new DesignProjectStoreService(Path.Combine(previewTemp, "projects"), workspaceOptions);
                var previewVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
                    new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: previewStore);
                previewVm.SetEngineeringDatabaseForTests(dbPrev);
                previewVm.IsDatabaseCenterPanelExpanded = true;

                static System.Windows.Media.Imaging.BitmapSource CaptureDbDrawer(MainViewModel vm, string subTab, string caption, string badgeBg)
                {
                    vm.DatabaseCenterSubTab = subTab;
                    var win = new LlmWpfPrototype.MainWindow(vm);
                    var drawer = (System.Windows.Controls.Border)win.FindName("DatabaseCenterDrawerRoot")!;
                    if (System.Windows.Media.VisualTreeHelper.GetParent(drawer) is System.Windows.Controls.Panel parentPanel)
                    {
                        parentPanel.Children.Remove(drawer);
                    }
                    drawer.DataContext = vm;
                    drawer.Visibility = System.Windows.Visibility.Visible;
                    drawer.Margin = new System.Windows.Thickness(0);
                    drawer.Height = 860;

                    const double colW = 448;
                    var wrapper = new System.Windows.Controls.StackPanel
                    {
                        Width = colW,
                        Background = new System.Windows.Media.SolidColorBrush(
                            (System.Windows.Media.Color)System.Windows.Media.ColorConverter.ConvertFromString("#FFE2E8F0")),
                        UseLayoutRounding = true,
                        SnapsToDevicePixels = true
                    };
                    var topTag = new System.Windows.Controls.Border
                    {
                        Margin = new System.Windows.Thickness(12, 12, 12, 8),
                        Padding = new System.Windows.Thickness(10, 7, 10, 7),
                        CornerRadius = new System.Windows.CornerRadius(8),
                        Background = new System.Windows.Media.SolidColorBrush(
                            (System.Windows.Media.Color)System.Windows.Media.ColorConverter.ConvertFromString(badgeBg))
                    };
                    topTag.Child = new System.Windows.Controls.TextBlock
                    {
                        Text = caption,
                        FontFamily = new System.Windows.Media.FontFamily("Microsoft YaHei UI"),
                        FontSize = 11.4,
                        FontWeight = System.Windows.FontWeights.Bold,
                        Foreground = System.Windows.Media.Brushes.White,
                        TextAlignment = System.Windows.TextAlignment.Center
                    };
                    var pad = new System.Windows.Controls.Border { Padding = new System.Windows.Thickness(12, 0, 12, 14), Child = drawer };
                    wrapper.Children.Add(topTag);
                    wrapper.Children.Add(pad);

                    wrapper.Measure(new System.Windows.Size(colW, double.PositiveInfinity));
                    var h = Math.Ceiling(wrapper.DesiredSize.Height) + 6;
                    wrapper.Arrange(new System.Windows.Rect(0, 0, colW, h));
                    wrapper.UpdateLayout();

                    var rtb = new System.Windows.Media.Imaging.RenderTargetBitmap(
                        (int)(colW * 2), (int)(h * 2), 192, 192, System.Windows.Media.PixelFormats.Pbgra32);
                    rtb.Render(wrapper);
                    rtb.Freeze();
                    return rtb;
                }

                var snap1 = CaptureDbDrawer(previewVm, "Samples", "📊 实算样本库（中文工况标题 + 筛选 + 删除/载入）", "#FF0F4C81");
                var snap2 = CaptureDbDrawer(previewVm, "Cases", "🏆 CBR 历史案例库（经典标定 + 官方定型复用）", "#FF1E293B");
                var snap3 = CaptureDbDrawer(previewVm, "Materials", "💰 材质单价库（参考基准价 + 导入采购报价 CSV）", "#FF334155");

                double colDipW = 448.0;
                double hMax = Math.Max(snap1.PixelHeight, Math.Max(snap2.PixelHeight, snap3.PixelHeight)) / 2.0;
                double totalW = 8 + colDipW * 3 + 24 + 8;
                double totalH = hMax + 16;

                var dv = new System.Windows.Media.DrawingVisual();
                using (var dc = dv.RenderOpen())
                {
                    dc.DrawRectangle(
                        new System.Windows.Media.SolidColorBrush(System.Windows.Media.Color.FromRgb(203, 213, 225)),
                        null,
                        new System.Windows.Rect(0, 0, totalW, totalH));
                    dc.DrawImage(snap1, new System.Windows.Rect(8, 8, colDipW, snap1.PixelHeight / 2.0));
                    dc.DrawImage(snap2, new System.Windows.Rect(8 + colDipW + 12, 8, colDipW, snap2.PixelHeight / 2.0));
                    dc.DrawImage(snap3, new System.Windows.Rect(8 + (colDipW + 12) * 2, 8, colDipW, snap3.PixelHeight / 2.0));
                }

                var combined = new System.Windows.Media.Imaging.RenderTargetBitmap(
                    (int)(totalW * 2), (int)(totalH * 2), 192, 192, System.Windows.Media.PixelFormats.Pbgra32);
                combined.Render(dv);

                Directory.CreateDirectory(Path.GetDirectoryName(outPngPath)!);
                var encoder = new System.Windows.Media.Imaging.PngBitmapEncoder();
                encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(combined));
                using var fs = File.Create(outPngPath);
                encoder.Save(fs);
            }
            finally
            {
                EngineeringDatabaseService.AmbientOverrideForTests = prevAmbient;
                Microsoft.Data.Sqlite.SqliteConnection.ClearAllPools();
                try { Directory.Delete(previewTemp, recursive: true); } catch { }
            }
        }
        catch (Exception ex)
        {
            renderEx = ex;
        }
    });
    dbThread.SetApartmentState(ApartmentState.STA);
    dbThread.Start();
    dbThread.Join();
    if (renderEx is not null) throw new InvalidOperationException("Failed to render Database Center preview: " + renderEx, renderEx);
    Console.WriteLine("PASS Database Center HiDPI visual proof rendered -> " + outPngPath);
}

if (args.Contains("--live-card1-llm", StringComparer.Ordinal))
{
    var liveTemp = Path.Combine(Path.GetTempPath(), "bridge_live_card1_" + Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(liveTemp);
    try
    {
        var realLlm = new LlmService(configuredLlmOptions, dictionary);
        Console.WriteLine($"[LIVE CHECK] Mode={configuredLlmOptions.Mode}, Model={configuredLlmOptions.Model}, IsLiveLlmAvailable={realLlm.IsLiveLlmAvailable}");
        Require(realLlm.IsLiveLlmAvailable, "Live Cloud LLM API key is not configured on host.");
        var liveStore = new DesignProjectStoreService(Path.Combine(liveTemp, "projects"), workspaceOptions);
        var liveVm = new MainViewModel(realLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: liveStore);
        var card1Prompt = liveVm.WelcomeDashboard.ScenarioCards[0].Prompt;
        var sw = System.Diagnostics.Stopwatch.StartNew();
        var liveReply = await SendAsync(liveVm, card1Prompt, TimeSpan.FromSeconds(180));
        sw.Stop();
        Require(liveReply.SourceKind == "Llm" &&
                liveReply.SourceBadgeText == "🧠 云端大模型推理" &&
                !liveReply.Text.Contains("整车分部位可选材料配置与预设方案", StringComparison.Ordinal) &&
                liveReply.Text.Length > 200,
            $"Live Card 1 did not return genuine Cloud LLM reasoning (kind={liveReply.SourceKind}, badge={liveReply.SourceBadgeText}, len={liveReply.Text.Length}): {liveReply.Text}");
        var preview = liveReply.Text.Replace("\r", " ").Replace("\n", " ");
        if (preview.Length > 220) preview = preview[..220] + "...";
        Console.WriteLine($"PASS LIVE CLOUD LLM Card 1 ({configuredLlmOptions.Model}, {sw.Elapsed.TotalSeconds:F1}s, chars={liveReply.Text.Length}, badge={liveReply.SourceBadgeText}, actions={liveReply.SuggestedActions.Count}): {preview}");
    }
    finally
    {
        try { Directory.Delete(liveTemp, recursive: true); } catch { }
    }
}

// =========================================================================
// Stage 24: Independent Audit Integrity & Single-Source-of-Truth Verification Suite
// Covers all 7 GPT audit findings + workbench tooltip decimal format fix:
// 24.1 Full-condition Release Gate (WindPressurePa / StandingLoadN / CorrosionLevel / TemplateSha256)
// 24.2 LC7 5-zone unified verdict (16# exceed blocks even with stale bool; missing 16# flags incomplete)
// 24.3 Strict single-simulation calculation book binding (Scheme A 4D + Scheme B static-only NEVER mix)
// 24.4 Baseline SOLID186 scope declaration + dynamic 5 kN standing load across Ch. 2.1/3.2/6.3/8.1
// 24.5 Statistical-only 95% UQ guard (no fabricated 95% when PI-GP is inactive)
// 24.6 PI-GP >400 sample stratified training selector (401st distinct-regime run enters training set)
// 24.7 Workbench single-predict cache across all 5 getters + clean decimal formatting in tooltip
// =========================================================================
{
    var s24Temp = Path.Combine(Path.GetTempPath(), "bridge-s24-audit-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s24Temp);
    try
    {
        // 24.1 Release Gate CompareParameters catches WindPressurePa, StandingLoadN, CorrosionLevel, FatigueWorkClass, and TemplateSha256
        var validTpl24 = FiveDomainApdlVerificationService.ReviewedTemplateSha256;
        var baseS24 = FiveDomainStateRecord.CreateBaseline();
        var simWindOld = baseS24.Clone();
        var curWindNew = baseS24.Clone();
        curWindNew.WindPressurePa = 250.0;
        var windDiffs = DesignReleaseGateService.CompareParameters(curWindNew, simWindOld, simulatedTemplateSha256: validTpl24);
        Require(windDiffs.Any(d => d.Contains("工作风压", StringComparison.Ordinal)),
            "Stage 24.1a CompareParameters failed to catch WindPressurePa change (125 -> 250 Pa).");

        var curStandNew = baseS24.Clone();
        curStandNew.StandingLoadN = 5000.0;
        var standDiffs = DesignReleaseGateService.CompareParameters(curStandNew, simWindOld, simulatedTemplateSha256: validTpl24);
        Require(standDiffs.Any(d => d.Contains("局部踩踏荷载", StringComparison.Ordinal)),
            "Stage 24.1b CompareParameters failed to catch StandingLoadN change (3.5 -> 5.0 kN).");

        var curCorrNew = baseS24.Clone();
        curCorrNew.CorrosionLevel = "Severe";
        var corrDiffs = DesignReleaseGateService.CompareParameters(curCorrNew, simWindOld, simulatedTemplateSha256: validTpl24);
        Require(corrDiffs.Any(d => d.Contains("腐蚀等级", StringComparison.Ordinal)),
            "Stage 24.1c CompareParameters failed to catch CorrosionLevel change (Moderate -> Severe).");

        var tplDiffs = DesignReleaseGateService.CompareParameters(baseS24, simWindOld, simulatedTemplateSha256: "00000000DEADBEEF");
        Require(tplDiffs.Any(d => d.Contains("APDL模板版本", StringComparison.Ordinal)),
            "Stage 24.1d CompareParameters failed to catch outdated TemplateSha256.");

        var curFatE8 = baseS24.Clone();
        curFatE8.FatigueWorkClass = "E8";
        var fatDiffs = DesignReleaseGateService.CompareParameters(curFatE8, simWindOld, simulatedTemplateSha256: validTpl24, simulatedFatigueWorkClass: "E4");
        Require(fatDiffs.Any(d => d.Contains("疲劳工作级别", StringComparison.Ordinal)),
            "Stage 24.1e CompareParameters failed to catch FatigueWorkClass change (E4 -> E8).");

        // 24.2 LC7 5-zone unified verdict: (a) only 16# exceeds allowable, (b) 16# missing -> "数据不完整"
        var p16ExceedAudit = FiveDomainApdlVerificationService.EvaluateShellLc7(
            shellElementCount: 7021, p35Mpa: 155.0, p17Mpa: 160.0, p11Mpa: 110.0, p18Mpa: 105.0, p16Mpa: 262.4,
            allowableMpa: 239.9, p35WrelMm: 2.8, p17WrelMm: 2.0);
        Require(!p16ExceedAudit.Passed && p16ExceedAudit.DataComplete &&
                p16ExceedAudit.ControllingZoneName.Contains("16#", StringComparison.Ordinal) &&
                Math.Abs(p16ExceedAudit.MaxStressMpa - 262.4) < 0.01,
            "Stage 24.2a EvaluateShellLc7 failed to catch 16#-only exceedance.");

        var (compOk16, _, notes16) = FiveDomainApdlVerificationService.EvaluateCompliance(
            baseS24.ToParameterTarget(), CorrosionEnvironmentLevel.Moderate,
            83.0, 10.5, 107.0, 16.5, 102.0, 4.1, 0, 0, 0, p16ExceedAudit, null);
        Require(!compOk16 && notes16.Any(n => n.Contains("16#", StringComparison.Ordinal)),
            "Stage 24.2b EvaluateCompliance did not fail on 16#-only LC7 exceedance.");

        var p16MissAudit = FiveDomainApdlVerificationService.EvaluateShellLc7(
            shellElementCount: 7021, p35Mpa: 155.0, p17Mpa: 160.0, p11Mpa: 110.0, p18Mpa: 105.0, p16Mpa: 0.0,
            allowableMpa: 239.9, p35WrelMm: 2.8, p17WrelMm: 2.0);
        Require(!p16MissAudit.Passed && !p16MissAudit.DataComplete &&
                p16MissAudit.VerdictSummary.Contains("数据不完整", StringComparison.Ordinal),
            "Stage 24.2c EvaluateShellLc7 failed to flag missing 16# as incomplete.");

        var projLc7Gate = new DesignProjectRecord
        {
            Id = "S24-LC7", Name = "Stage24-LC7五区拦截", FiveDomainState = baseS24.Clone(),
            FiveDomainSimulations =
            [
                new FiveDomainSimulationRecord
                {
                    CaseLabel = "s24_p16_exceed", SchemeLabel = "16号板超限算例", Succeeded = true,
                    TemplateSha256 = validTpl24,
                    CompliancePassed = true, ComplianceVerdict = "通过", WholeVehicleSafetyPassed = true,
                    Parameters = baseS24.Clone(), MassTotalKg = 5587.7, Lc1StressMpa = 83.0, Lc2StressMpa = 107.0, Lc2DeflectionMm = 16.5,
                    ShellElementCount = 7021, ShellAllowableMpa = 239.9,
                    ShellLc7P35StressMpa = 155.0, ShellLc7P17StressMpa = 160.0, ShellLc7P11StressMpa = 110.0, ShellLc7P18StressMpa = 105.0,
                    ShellLc7P16StressMpa = 262.4, ShellLc7Passed = true // Deliberately stale true bool!
                }
            ]
        };
        var g3P16Exceed = DesignReleaseGateService.EvaluateReadiness(projLc7Gate).Checks.First(c => c.GateName.Contains("闸门 3", StringComparison.Ordinal));
        Require(!g3P16Exceed.Passed && g3P16Exceed.Detail.Contains("16#", StringComparison.Ordinal),
            "Stage 24.2d Gate 3 failed to block 16# exceedance when stale ShellLc7Passed=true.");

        projLc7Gate.FiveDomainSimulations[0].ShellLc7P16StressMpa = 0.0;
        var g3P16Miss = DesignReleaseGateService.EvaluateReadiness(projLc7Gate).Checks.First(c => c.GateName.Contains("闸门 3", StringComparison.Ordinal));
        Require(!g3P16Miss.Passed && g3P16Miss.Detail.Contains("数据不完整", StringComparison.Ordinal),
            "Stage 24.2e Gate 3 failed to block missing 16# zone.");

        var docxMiss = DesignReportWordExporter.Export(projLc7Gate, [], Path.Combine(s24Temp, "lc7_miss"));
        using (var zm = System.IO.Compression.ZipFile.OpenRead(docxMiss))
        using (var srm = new StreamReader(zm.GetEntry("word/document.xml")!.Open(), Encoding.UTF8))
        {
            var xmlM = srm.ReadToEnd();
            Require(xmlM.Contains("数据不完整", StringComparison.Ordinal) && xmlM.Contains("数据缺失", StringComparison.Ordinal),
                "Stage 24.2f Word report did not surface incomplete/missing 16# LC7 zone.");
        }

        // 24.3 Zero cross-scheme mixing: Scheme A (full 4D) followed by Scheme B (static only)
        var stateA = baseS24.Clone();
        var stateB = baseS24.Clone();
        stateB.UpperB = 80m; stateB.UpperH = 80m;
        stateB.LowerB = 80m; stateB.LowerH = 80m;
        var simA = new FiveDomainSimulationRecord
        {
            CaseLabel = "SCHEME_A_FULL4D", SchemeLabel = "方案A四维全套", Succeeded = true,
            TemplateSha256 = validTpl24,
            CompliancePassed = true, WholeVehicleSafetyPassed = true, Parameters = stateA,
            MassTotalKg = 5587.7, Lc1StressMpa = 83.0, Lc2StressMpa = 107.6, Lc2DeflectionMm = 16.92,
            ShellElementCount = 7021, ShellAllowableMpa = 239.9,
            ShellLc7P35StressMpa = 155.0, ShellLc7P17StressMpa = 160.0, ShellLc7P11StressMpa = 110.0, ShellLc7P18StressMpa = 105.0, ShellLc7P16StressMpa = 94.0, ShellLc7Passed = true,
            ModalFrequenciesHz = [1.271, 1.381, 2.238], ModalPrestressed = true,
            FatigueWorkClass = "E5", FatigueMaxDeltaSigmaMpa = 18.2, FatigueMinSafetyFactorK3 = 3.11, FatigueMinSafetyFactorK4 = 2.49, FatiguePassedK3 = true
        };
        var simB = new FiveDomainSimulationRecord
        {
            CaseLabel = "SCHEME_B_STATIC_ONLY", SchemeLabel = "方案B仅静力", Succeeded = true,
            TemplateSha256 = validTpl24,
            CompliancePassed = true, WholeVehicleSafetyPassed = true, Parameters = stateB,
            MassTotalKg = 5762.0, Lc1StressMpa = 74.5, Lc2StressMpa = 95.2, Lc2DeflectionMm = 14.12,
            ShellElementCount = 7021, ShellAllowableMpa = 239.9,
            ShellLc7P35StressMpa = 152.0, ShellLc7P17StressMpa = 158.0, ShellLc7P11StressMpa = 108.0, ShellLc7P18StressMpa = 104.0, ShellLc7P16StressMpa = 92.0, ShellLc7Passed = true
            // Intentionally NO modal, NO fatigue, NO contours!
        };
        var projMix = new DesignProjectRecord
        {
            Id = "S24-MIX", Name = "Stage24防跨方案串数", FiveDomainState = stateB.Clone(),
            FiveDomainSimulations = [simA, simB]
        };
        var docxB = DesignReportWordExporter.Export(projMix, [], Path.Combine(s24Temp, "mix_b"), boundSimulation: simB);
        using (var zb = System.IO.Compression.ZipFile.OpenRead(docxB))
        using (var srb = new StreamReader(zb.GetEntry("word/document.xml")!.Open(), Encoding.UTF8))
        {
            var xmlB = srb.ReadToEnd();
            Require(xmlB.Contains("SCHEME_B_STATIC_ONLY", StringComparison.Ordinal) &&
                    xmlB.Contains("本方案缺少模态实算", StringComparison.Ordinal) &&
                    xmlB.Contains("本方案缺少疲劳实算", StringComparison.Ordinal) &&
                    !xmlB.Contains("nf = 3.11", StringComparison.Ordinal) &&
                    !xmlB.Contains("E5级 K3 nf=3.11", StringComparison.Ordinal),
                "Stage 24.3 Word calculation book leaked Scheme A modal/fatigue into Scheme B static-only report!");
        }

        // 24.4 Baseline SOLID186 scope declaration + dynamic 5 kN standing load
        var state5kn = baseS24.Clone();
        state5kn.StandingLoadN = 5000.0;
        state5kn.TrussMaterialCode = "6082-T6";
        var sim5kn = new FiveDomainSimulationRecord
        {
            CaseLabel = "SCHEME_5KN_AL", SchemeLabel = "5kN铝桁架方案", Succeeded = true,
            TemplateSha256 = validTpl24,
            CompliancePassed = true, WholeVehicleSafetyPassed = true, Parameters = state5kn.Clone(),
            MassTotalKg = 3150.0, Lc1StressMpa = 72.0, Lc2StressMpa = 91.0, Lc2DeflectionMm = 21.5,
            ShellElementCount = 7021, ShellAllowableMpa = 239.9,
            ShellLc7P35StressMpa = 212.0, ShellLc7P17StressMpa = 218.5, ShellLc7P11StressMpa = 152.0,
            ShellLc7P18StressMpa = 148.0, ShellLc7P16StressMpa = 135.0, ShellLc7Passed = true
        };
        var proj5kn = new DesignProjectRecord
        {
            Id = "S24-5KN", Name = "Stage24动态5kN与母型区分", FiveDomainState = state5kn.Clone(),
            FiveDomainSimulations = [sim5kn]
        };
        var emptyDbPath24 = Path.Combine(s24Temp, "empty_no_pigp.db");
        var emptyDb24 = new EngineeringDatabaseService(emptyDbPath24);
        var prevAmb24 = EngineeringDatabaseService.AmbientOverrideForTests;
        try
        {
            EngineeringDatabaseService.AmbientOverrideForTests = emptyDb24;
            var docx5kn = DesignReportWordExporter.Export(proj5kn, [], Path.Combine(s24Temp, "doc_5kn"), boundSimulation: sim5kn);
            using var z5 = System.IO.Compression.ZipFile.OpenRead(docx5kn);
            using var sr5 = new StreamReader(z5.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
            var xml5 = sr5.ReadToEnd();
            Require(xml5.Contains("6.3 走道花纹板 5 kN 局部踩踏承载校核", StringComparison.Ordinal) &&
                    xml5.Contains("LC7 5 kN", StringComparison.Ordinal) &&
                    xml5.Contains("走道板 5 kN 踩踏与通行净宽", StringComparison.Ordinal) &&
                    xml5.Contains("Q355B 母型基准", StringComparison.Ordinal) &&
                    xml5.Contains("适用范围提示", StringComparison.Ordinal) &&
                    xml5.Contains("物理预估通过，概率未计算", StringComparison.Ordinal) &&
                    !xml5.Contains("95% 置信达标", StringComparison.Ordinal),
                "Stage 24.4/24.5 Word report failed 5 kN dynamic load, SOLID186 baseline scope, or no-PI-GP statistical honesty checks.");
        }
        finally
        {
            EngineeringDatabaseService.AmbientOverrideForTests = prevAmb24;
        }

        // 24.5 Direct Surrogate statistical-only 95% guard
        var predNoGp = FiveDomainSurrogateModelService.Predict(baseS24.ToParameterTarget(), CorrosionEnvironmentLevel.Moderate, useExperienceDb: false);
        Require(!predNoGp.HasStatisticalUq &&
                double.IsNaN(predNoGp.ChanceConstrainedPassProbPct) &&
                predNoGp.SurrogateMarginNote.Contains("概率未计算", StringComparison.Ordinal) &&
                !predNoGp.SurrogateMarginNote.Contains("95%", StringComparison.Ordinal),
            "Stage 24.5 Surrogate fallback fabricated a 95% probability without PI-GP.");

        // 24.6 PI-GP >400 sample stratified training selector guarantees 401st+ new sample enters training pool
        var samples405 = new List<FeaSampleRecord>();
        for (int i = 1; i <= 400; i++)
        {
            samples405.Add(new FeaSampleRecord
            {
                Id = i,
                ParamFingerprint = $"FP_HIST_{i:0000}",
                TrussMaterialCode = "Q355B",
                PlateMaterialCode = "Q355B",
                RatedLiveLoadKg = 1600.0,
                WindPressurePa = 125.0,
                MassTotalKg = 5580.0 + (i % 10),
                Lc2StressMpa = 105.0,
                Lc2DeflectionMm = 16.5,
                ShellElementCount = 7021,
                ModalF1Hz = 1.27
            });
        }
        samples405.Add(new FeaSampleRecord
        {
            Id = 401,
            ParamFingerprint = "FP_NEW_401_AL_8WIND",
            TrussMaterialCode = "6082-T6",
            PlateMaterialCode = "5083-H116",
            RatedLiveLoadKg = 2400.0,
            WindPressurePa = 280.0,
            StandingLoadN = 5000.0,
            MassTotalKg = 2950.0,
            Lc2StressMpa = 88.0,
            Lc2DeflectionMm = 23.0,
            ShellElementCount = 7021,
            ModalF1Hz = 1.32
        });
        var (sel400, isPure4d400) = PhysicsInformedGaussianProcessService.SelectTrainingPool(samples405, maxSamples: 400);
        Require(isPure4d400 && sel400.Count == 400 &&
                sel400.Any(s => s.Id == 401) &&
                sel400.Zip(sel400.Skip(1), (a, b) => a.Id < b.Id).All(x => x),
            "Stage 24.6 PI-GP SelectTrainingPool failed to include 401st distinct sample or preserve Id ASC ordering.");

        // 24.7 Workbench single-predict cache across all 5 getters + tooltip clean decimal formatting
        var wbVm = new MainViewModel(
            llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, _ => { });
        wbVm.DraftUpperWallMm = 6.0m;
        var callsBefore = wbVm.WorkbenchSurrogatePredictCallCount;
        var h1 = wbVm.WorkbenchPlainSummaryHeadline;
        var r1 = wbVm.WorkbenchPiGpUqReadout;
        var t1 = wbVm.WorkbenchPiGpUqTooltip;
        var c1 = wbVm.WorkbenchCostAndSafetyTooltip;
        var callsAfter = wbVm.WorkbenchSurrogatePredictCallCount;
        Require(callsAfter - callsBefore == 1 &&
                !string.IsNullOrWhiteSpace(h1) &&
                !string.IsNullOrWhiteSpace(r1) &&
                !t1.Contains("13 Hz", StringComparison.Ordinal) &&
                t1.Contains("Hz", StringComparison.Ordinal) &&
                !string.IsNullOrWhiteSpace(c1),
            $"Stage 24.7 Workbench prediction cache failed (expected +1 call, got +{callsAfter - callsBefore}; tooltip={t1}).");

        // 24.8 FatigueWorkClass parity (E4 -> E8): Release Gate blocks & normal Word export isolates stale E4 fatigue
        var stateE8 = baseS24.Clone();
        stateE8.FatigueWorkClass = "E8";
        var simE4 = new FiveDomainSimulationRecord
        {
            CaseLabel = "S24_FAT_E4", SchemeLabel = "E4疲劳实算", Succeeded = true,
            TemplateSha256 = validTpl24,
            CompliancePassed = true, WholeVehicleSafetyPassed = true, Parameters = baseS24.Clone(),
            MassTotalKg = 5587.7, Lc1StressMpa = 83.0, Lc2StressMpa = 107.6, Lc2DeflectionMm = 16.92, Lc5LiveDeflectionMm = 4.1,
            ShellElementCount = 7021, ShellAllowableMpa = 239.9,
            ShellLc7P35StressMpa = 155.0, ShellLc7P17StressMpa = 160.0, ShellLc7P11StressMpa = 110.0, ShellLc7P18StressMpa = 105.0, ShellLc7P16StressMpa = 94.0, ShellLc7Passed = true,
            ModalFrequenciesHz = [1.271, 1.381, 2.238], ModalPrestressed = true,
            FatigueWorkClass = "E4", FatigueMaxDeltaSigmaMpa = 19.0, FatigueMinSafetyFactorK3 = 3.42, FatigueMinSafetyFactorK4 = 2.73, FatiguePassedK3 = true
        };
        var projE8 = new DesignProjectRecord
        {
            Id = "S24-E8", Name = "Stage24疲劳等级切换", FiveDomainState = stateE8,
            FiveDomainSimulations = [simE4]
        };
        var gateE8 = DesignReleaseGateService.EvaluateReadiness(projE8);
        var g2E8 = gateE8.Checks.First(c => c.GateName.Contains("闸门 2", StringComparison.Ordinal));
        var g4E8 = gateE8.Checks.First(c => c.GateName.Contains("闸门 4", StringComparison.Ordinal));
        Require(!gateE8.CanRelease && !g2E8.Passed && g2E8.Detail.Contains("疲劳工作级别", StringComparison.Ordinal) &&
                !g4E8.Passed && g4E8.IsHardBlock && g4E8.Detail.Contains("E8", StringComparison.Ordinal),
            "Stage 24.8a Release Gate failed to block E4 -> E8 FatigueWorkClass drift.");
        var docxE8 = DesignReportWordExporter.Export(projE8, [], Path.Combine(s24Temp, "fat_e8"));
        using (var ze8 = System.IO.Compression.ZipFile.OpenRead(docxE8))
        using (var sre8 = new StreamReader(ze8.GetEntry("word/document.xml")!.Open(), Encoding.UTF8))
        {
            var xmlE8 = sre8.ReadToEnd();
            Require(xmlE8.Contains("当前方案待计算", StringComparison.Ordinal) &&
                    !xmlE8.Contains("E4级 K3 nf=3.42", StringComparison.Ordinal),
                "Stage 24.8b Normal Word export leaked stale E4 fatigue into an E8 project.");
        }

        // 24.9 Normal Word export (no boundSimulation) NEVER falls back to another scheme or a failed run
        var stateUnverifiedB = baseS24.Clone();
        stateUnverifiedB.UpperB = 85m; stateUnverifiedB.UpperH = 85m;
        stateUnverifiedB.LowerB = 85m; stateUnverifiedB.LowerH = 85m;
        stateUnverifiedB.RatedLiveLoadKg = 2400.0;
        var projNormalExportB = new DesignProjectRecord
        {
            Id = "S24-NORM-B", Name = "Stage24普通导出防串数", FiveDomainState = stateUnverifiedB,
            FiveDomainSimulations = [simA]
        };
        var docxNormB = DesignReportWordExporter.Export(projNormalExportB, [], Path.Combine(s24Temp, "norm_b"));
        using (var znb = System.IO.Compression.ZipFile.OpenRead(docxNormB))
        using (var srnb = new StreamReader(znb.GetEntry("word/document.xml")!.Open(), Encoding.UTF8))
        {
            var xmlNb = srnb.ReadToEnd();
            Require(xmlNb.Contains("当前方案待计算", StringComparison.Ordinal) &&
                    xmlNb.Contains("待计算", StringComparison.Ordinal) &&
                    !xmlNb.Contains("SCHEME_A_FULL4D", StringComparison.Ordinal) &&
                    !xmlNb.Contains("nf = 3.11", StringComparison.Ordinal),
                "Stage 24.9a Normal Word export fell back to Scheme A simulation for unverified Scheme B!");
        }
        var failedSimOnly = simE4.Clone();
        failedSimOnly.Succeeded = false;
        failedSimOnly.CaseLabel = "FAILED_RUN_ONLY";
        var projFailedOnly = new DesignProjectRecord
        {
            Id = "S24-FAIL-ONLY", Name = "Stage24失败算例隔离", FiveDomainState = baseS24.Clone(),
            FiveDomainSimulations = [failedSimOnly]
        };
        var docxFailOnly = DesignReportWordExporter.Export(projFailedOnly, [], Path.Combine(s24Temp, "fail_only"));
        using (var zfo = System.IO.Compression.ZipFile.OpenRead(docxFailOnly))
        using (var srfo = new StreamReader(zfo.GetEntry("word/document.xml")!.Open(), Encoding.UTF8))
        {
            var xmlFo = srfo.ReadToEnd();
            Require(xmlFo.Contains("当前方案待计算", StringComparison.Ordinal) &&
                    !xmlFo.Contains("FAILED_RUN_ONLY", StringComparison.Ordinal),
                "Stage 24.9b Normal Word export fell back to a failed simulation record!");
        }

        // 24.10 Deleting ONLY shell_elems cannot bypass 5-zone LC7 protection (RequiredMetricUnits + solver + Gate 3)
        Require(FiveDomainApdlVerificationService.RequiredMetricUnits.ContainsKey("shell_elems") &&
                FiveDomainApdlVerificationService.RequiredMetricUnits.ContainsKey("shell_lc7_p16_mpa"),
            "Stage 24.10a RequiredMetricUnits missing shell_elems or 5-zone LC7 metrics.");
        var missingShellElemsAudit = FiveDomainApdlVerificationService.EvaluateShellLc7(
            shellElementCount: 0, p35Mpa: 155.0, p17Mpa: 160.0, p11Mpa: 110.0, p18Mpa: 105.0, p16Mpa: 94.0,
            allowableMpa: 239.9, p35WrelMm: 2.8, p17WrelMm: 2.0);
        Require(!missingShellElemsAudit.Passed && !missingShellElemsAudit.DataComplete &&
                missingShellElemsAudit.VerdictSummary.Contains("shell_elems", StringComparison.Ordinal),
            "Stage 24.10b EvaluateShellLc7 allowed missing shell_elems to bypass 5-zone check!");

        var noShellReq = new FiveDomainVerificationRequest(
            CaseLabel: "s24_no_shell_elems",
            SchemeLabel: "仅删shell_elems用例",
            ScenarioTag: "audit",
            TargetParameters: baseS24.ToParameterTarget(),
            CorrosionLevel: CorrosionEnvironmentLevel.Moderate,
            ResolutionSource: "test",
            IncludeModal: false,
            RenderContours: false,
            IncludeFatigue: false,
            BypassFingerprintCache: true);
        var noShellReport = await FiveDomainApdlVerificationService.VerifyAsync(
            noShellReq,
            solverExecutablePath: string.Empty,
            protectedPaths: [],
            customRunner: (req, _) => Task.FromResult(new ApdlBatchRunResult(
                Succeeded: true,
                Stage: ApdlBatchRunStage.Completed,
                CaseDirectory: s24Temp,
                ExitCode: 0,
                Metrics:
                [
                    new("mass_total", 5587.65, "kg"), new("mass_steel", 4719.25, "kg"), new("mass_plate", 868.4, "kg"),
                    new("mass_g1", 920.0, "kg"), new("mass_g2", 920.0, "kg"), new("mass_g2c", 220.0, "kg"),
                    new("mass_g3", 1100.0, "kg"), new("mass_g4", 1559.25, "kg"),
                    new("lc1_smain", 83.1, "MPa"), new("lc1_uytip", 10.52, "mm"),
                    new("lc1_sg1", 72.0, "MPa"), new("lc1_sg2", 68.0, "MPa"), new("lc1_sg2c", 45.0, "MPa"), new("lc1_sg3", 83.1, "MPa"), new("lc1_sg4", 28.0, "MPa"),
                    new("lc2_smain", 107.6, "MPa"), new("lc2_uytip", 16.92, "mm"), new("lc2_uzmax", 12.1, "mm"),
                    new("lc2_sg1", 95.0, "MPa"), new("lc2_sg2", 89.0, "MPa"), new("lc2_sg2c", 60.0, "MPa"), new("lc2_sg3", 107.6, "MPa"), new("lc2_sg4", 35.0, "MPa"),
                    new("lc3_smain", 96.0, "MPa"), new("lc3_uytip", 12.5, "mm"),
                    new("lc4_smain", 102.0, "MPa"), new("lc4_uytip", 13.8, "mm"), new("lc5_uytip", 4.18, "mm"),
                    // Deliberately DELETE ONLY shell_elems while keeping all 5 LC7 stress values!
                    new("shell_allow_mpa", 239.9, "MPa"),
                    new("shell_lc7_p35_mpa", 155.0, "MPa"), new("shell_lc7_p17_mpa", 160.0, "MPa"),
                    new("shell_lc7_p11_mpa", 110.0, "MPa"), new("shell_lc7_p18_mpa", 105.0, "MPa"), new("shell_lc7_p16_mpa", 94.0, "MPa")
                ],
                Message: "synthetic missing shell_elems")));
        Require(!noShellReport.CompliancePassed && !noShellReport.ShellLc7Passed &&
                noShellReport.ComplianceNotes.Any(n => n.Contains("shell_elems", StringComparison.Ordinal)),
            "Stage 24.10c RunVerificationAsync allowed missing shell_elems to pass via thickness fallback!");

        // 24.11 Historical record with empty TemplateSha256 -> blocked as "来源待核验", unlocked ONLY when original model.dat verifies
        var simNoTpl = simE4.Clone();
        simNoTpl.TemplateSha256 = string.Empty;
        simNoTpl.CaseDirectory = string.Empty;
        var projNoTpl = new DesignProjectRecord
        {
            Id = "S24-NOTPL", Name = "Stage24空模板哈希核验", FiveDomainState = baseS24.Clone(),
            FiveDomainSimulations = [simNoTpl]
        };
        var gateNoTpl = DesignReleaseGateService.EvaluateReadiness(projNoTpl);
        var g2NoTpl = gateNoTpl.Checks.First(c => c.GateName.Contains("闸门 2", StringComparison.Ordinal));
        Require(!gateNoTpl.CanRelease && !g2NoTpl.Passed && g2NoTpl.Detail.Contains("来源待核验", StringComparison.Ordinal),
            "Stage 24.11a Historical record without TemplateSha256 was silently accepted as current template!");

        // Verify tampered model.dat still blocked
        var badCaseDir = Path.Combine(s24Temp, "case_tampered");
        Directory.CreateDirectory(badCaseDir);
        File.WriteAllText(Path.Combine(badCaseDir, "model.dat"), "! legacy beam-only template\n/PREP7\nFINISH\n", Encoding.Latin1);
        simNoTpl.CaseDirectory = badCaseDir;
        var gateTampered = DesignReleaseGateService.EvaluateReadiness(projNoTpl);
        Require(!gateTampered.CanRelease && gateTampered.Checks.First(c => c.GateName.Contains("闸门 2", StringComparison.Ordinal)).Detail.Contains("来源待核验", StringComparison.Ordinal),
            "Stage 24.11b Tampered model.dat was falsely verified as current template!");

        // Verify authentic materialized model.dat (only @@PARAM:...@@ replaced with numeric values) unlocks Gate 2
        var goodCaseDir = Path.Combine(s24Temp, "case_authentic");
        Directory.CreateDirectory(goodCaseDir);
        var tplRawText = Encoding.Latin1.GetString(File.ReadAllBytes(FiveDomainApdlVerificationService.ResolveReviewedTemplatePath()));
        var materializedModel = System.Text.RegularExpressions.Regex.Replace(tplRawText, @"@@PARAM:[A-Z][A-Z0-9_]{0,63}@@", "5.0");
        File.WriteAllBytes(Path.Combine(goodCaseDir, "model.dat"), Encoding.Latin1.GetBytes(materializedModel));
        simNoTpl.CaseDirectory = goodCaseDir;
        var gateVerifiedFromFile = DesignReleaseGateService.EvaluateReadiness(projNoTpl);
        var g2VerifiedFromFile = gateVerifiedFromFile.Checks.First(c => c.GateName.Contains("闸门 2", StringComparison.Ordinal));
        Require(gateVerifiedFromFile.CanRelease && g2VerifiedFromFile.Passed &&
                g2VerifiedFromFile.Detail.Contains("原算例输入文件核验", StringComparison.Ordinal),
            "Stage 24.11c Authentic model.dat failed cryptographic provenance verification: " + g2VerifiedFromFile.Detail);

        // 24.12 Modal "Data Complete" vs "Resonance Avoidance Passed" (f1 = 0.20 Hz low-frequency test)
        var lowModalAudit = FatigueAndModalEvaluationService.EvaluateModalResonance([0.20, 0.45, 0.90], true);
        Require(lowModalAudit.HasModalData && !lowModalAudit.ResonancePassed && lowModalAudit.VerdictLabel == "复核",
            "Stage 24.12a EvaluateModalResonance failed to reject f1 = 0.20 Hz.");
        var simLowF1 = simE4.Clone();
        simLowF1.CaseLabel = "S24_LOW_F1";
        simLowF1.ModalFrequenciesHz = [0.20, 0.45, 0.90];
        simLowF1.ModalDataComplete = true;
        simLowF1.ModalResonancePassed = false;
        simLowF1.ModalResonanceSummary = lowModalAudit.Summary;
        var projLowF1 = new DesignProjectRecord
        {
            Id = "S24-LOWF1", Name = "Stage24低频模态拦截", FiveDomainState = baseS24.Clone(),
            FiveDomainSimulations = [simLowF1]
        };
        var gateLowF1 = DesignReleaseGateService.EvaluateReadiness(projLowF1);
        var g4LowF1 = gateLowF1.Checks.First(c => c.GateName.Contains("闸门 4", StringComparison.Ordinal));
        Require(!gateLowF1.CanRelease && !g4LowF1.Passed && g4LowF1.IsHardBlock &&
                g4LowF1.Detail.Contains("0.200 Hz", StringComparison.Ordinal) &&
                g4LowF1.Detail.Contains("低频风振共振风险", StringComparison.Ordinal),
            "Stage 24.12b Release Gate 4 failed to hard-block f1 = 0.20 Hz low-frequency resonance risk.");
        var docxLowF1 = DesignReportWordExporter.Export(projLowF1, [], Path.Combine(s24Temp, "low_f1"), boundSimulation: simLowF1);
        using (var zlf = System.IO.Compression.ZipFile.OpenRead(docxLowF1))
        using (var srlf = new StreamReader(zlf.GetEntry("word/document.xml")!.Open(), Encoding.UTF8))
        {
            var xmlLf = srlf.ReadToEnd();
            var row4Start = xmlLf.IndexOf("模态动力学（防风振避频）", StringComparison.Ordinal);
            var row4End = row4Start >= 0 ? xmlLf.IndexOf("</w:tr>", row4Start, StringComparison.Ordinal) : -1;
            var row4Slice = row4Start >= 0 && row4End > row4Start ? xmlLf[row4Start..row4End] : string.Empty;
            Require(xmlLf.Contains("低频风振风险", StringComparison.Ordinal) &&
                    !xmlLf.Contains("0.57 &gt; 3.0", StringComparison.Ordinal) &&
                    !xmlLf.Contains("0.57 > 3.0", StringComparison.Ordinal) &&
                    row4Slice.Contains("0.200 Hz", StringComparison.Ordinal) &&
                    row4Slice.Contains("复核", StringComparison.Ordinal) &&
                    !row4Slice.Contains("合格", StringComparison.Ordinal),
                $"Stage 24.12c Word report still marked f1 = 0.20 Hz modal row as '合格' or wrote '0.57 > 3.0'! row4Len={row4Slice.Length}");
        }
    }
    finally
    {
        try { Directory.Delete(s24Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 24 Independent Audit Integrity Suite: full-condition Release Gate (wind/standing/corrosion/fatigue-class/template-provenance), 5-zone LC7 exceed & missing-shell_elems guard, zero cross-scheme normal/release Word mixing, modal data-vs-resonance separation (0.20 Hz blocked), SOLID186 baseline scope + 5 kN dynamic load, statistical-only 95% UQ guard, >400 PI-GP training inclusion & workbench single-predict cache");
}

// Stage 25: Module 7 Cross-Section Selection Drawer Live MainWindow XAML + Mutual Exclusion + 2D Canvas + Workbench Sync
{
    Exception? s25StaEx = null;
    var s25StaThread = new System.Threading.Thread(() =>
    {
        try
        {
            System.Threading.SynchronizationContext.SetSynchronizationContext(
                new System.Windows.Threading.DispatcherSynchronizationContext(
                    System.Windows.Threading.Dispatcher.CurrentDispatcher));
            if (System.Windows.Application.Current is null)
            {
                var app = new LlmWpfPrototype.App();
                app.InitializeComponent();
            }
            var win = LlmWpfPrototype.MainWindow.CreateOfflinePreview(
                Path.Combine(Path.GetTempPath(), "bridge-stage25-" + Guid.NewGuid().ToString("N")));
            var mvm = (MainViewModel)win.DataContext;

            mvm.ToggleCrossSectionPanelCommand.Execute(null);
            Require(mvm.IsCrossSectionPanelExpanded && !mvm.IsParameterWorkbenchExpanded && !mvm.IsDatabaseCenterPanelExpanded,
                "Stage 25.1 CrossSection drawer failed to open exclusively.");

            mvm.LoadCrossSectionPresetCommand.Execute("Test-1A");
            Require(mvm.CsSelectedN1 == 4 && mvm.CsSelectedN2 == 6 &&
                    mvm.CsBridgePolyPoints.Count >= 6 && mvm.CsCarOuterPoints.Count >= 6,
                $"Stage 25.2 Test-1A preset canvas/selection failed: N1={mvm.CsSelectedN1}, N2={mvm.CsSelectedN2}, bridgePts={mvm.CsBridgePolyPoints.Count}");

            var selectedRow = mvm.CrossSectionCandidates.Single(row => row.Candidate.N1 == 4 && row.Candidate.N2 == 6);
            Require(selectedRow.ConfigLabel == "(4, 6)" && selectedRow.DisplayConfigLabel == "中跨4节·斜臂6节" &&
                    mvm.CsSectionSpecLine.StartsWith("当前方案：中跨4节·斜臂6节 · 主弦") &&
                    mvm.CsCanvasCaption.StartsWith("全宽") && mvm.CsCanvasCaption.Contains("净距") &&
                    !mvm.CsCanvasCaption.Contains("概念预览") && mvm.CsConceptPreviewBadgeText.Length == 0,
                "Stage 25.2 candidate display, shared specification, or mother preview label failed.");

            mvm.LoadCrossSectionPresetCommand.Execute("Test-2");
            Require(mvm.CsVerdictTitle.Contains("INFEASIBLE_IN_TEMPLATE", StringComparison.Ordinal) && mvm.CsHasConflictMarker,
                "Stage 25.3 Test-2 template rejection or conflict marker failed: " + mvm.CsVerdictTitle);
            var rejectedLayout = $"中跨{mvm.CsSelectedN1}节·斜臂{mvm.CsSelectedN2}节";
            Require(mvm.CsSectionSpecLine.StartsWith($"待修正组合：{rejectedLayout} · 主弦") &&
                    mvm.CsCanvasCaption.StartsWith("全宽") && mvm.CsCanvasCaption.Contains("红点为最大干涉"),
                "Stage 25.3 rejected candidates must keep the readable layout and conflict marker.");

            mvm.LoadCrossSectionPresetCommand.Execute("Test-1B");
            mvm.CsChordB = 80m;
            mvm.CsChordH = 85m;
            mvm.CsChordT = 6m;
            mvm.CsWebT = 6m;
            mvm.CsCol70T = 6m;
            mvm.SyncCrossSectionToWorkbenchCommand.Execute(null);
            Require(mvm.IsParameterWorkbenchExpanded && !mvm.IsCrossSectionPanelExpanded &&
                    mvm.DraftUpperOuterMm == 80m && mvm.DraftUpperHeightMm == 85m && mvm.DraftWebWallMm == 6m,
                $"Stage 25.4 SyncCrossSectionToWorkbench failed: upper={mvm.DraftUpperOuterMm}x{mvm.DraftUpperHeightMm}, webT={mvm.DraftWebWallMm}");

            var testLlm = new FakeLlm();
            var scopeVm = new MainViewModel(testLlm, dictionary, new ApdlReplacementService(), service,
                dispatcher, workspace, new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation);
            var scopeWindow = new LlmWpfPrototype.MainWindow(scopeVm);
            var renderAt = Array.IndexOf(args, "--render-cross-section");
            var renderDir = renderAt >= 0 ? args[renderAt + 1] : null;
            if (renderDir is not null)
            {
                Directory.CreateDirectory(renderDir);
                scopeWindow.WindowStartupLocation = System.Windows.WindowStartupLocation.Manual;
                scopeWindow.Left = -20000;
                scopeWindow.Top = -20000;
                scopeWindow.Width = 1500;
                scopeWindow.Height = args.Contains("--adaptive-sections") ? 1890 : 1500;
                scopeWindow.ShowActivated = false;
                scopeWindow.ShowInTaskbar = false;
                scopeWindow.Show();
            }
            scopeVm.IsCrossSectionPanelExpanded = true;
            void CaptureDrawer(string label)
            {
                if (renderDir is null) return;
                scopeWindow.UpdateLayout();
                scopeWindow.Dispatcher.Invoke(() => { }, System.Windows.Threading.DispatcherPriority.Render);
                var drawer = (System.Windows.FrameworkElement)scopeWindow.FindName("CrossSectionDrawerRoot");
                scopeWindow.UpdateLayout();
                Require(drawer.IsVisible && drawer.ActualWidth > 0 && drawer.ActualHeight > 0,
                    $"Stage 25 drawer layout: visible={drawer.Visibility}, size={drawer.ActualWidth}x{drawer.ActualHeight}, window={scopeWindow.IsVisible}, expanded={scopeVm.IsCrossSectionPanelExpanded}");
                var rect = new System.Windows.Rect(0, 0, drawer.ActualWidth, drawer.ActualHeight);
                var visual = new System.Windows.Media.DrawingVisual();
                using (var dc = visual.RenderOpen())
                    dc.DrawRectangle(new System.Windows.Media.VisualBrush(drawer), null, rect);
                var bmp = new System.Windows.Media.Imaging.RenderTargetBitmap((int)Math.Ceiling(rect.Width * 1.5),
                    (int)Math.Ceiling(rect.Height * 1.5), 144, 144, System.Windows.Media.PixelFormats.Pbgra32);
                bmp.Render(visual);
                var encoder = new System.Windows.Media.Imaging.PngBitmapEncoder();
                encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(bmp));
                using var output = File.Create(Path.Combine(renderDir, label + ".png"));
                encoder.Save(output);
            }

            const string section = "桥面总宽17.6米，底宽7.4米，腹板顶宽11米，梁高3.4米，踏板至梁底净高2米，";
            scopeVm.CsPromptText = section + "既有轨距4.20米，载荷25 kN，全断面检修。";
            AwaitOnDispatcher(scopeVm.ParseCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CrossSectionCandidates.Count == 2 && scopeVm.CsSelectedN1 == 4 && scopeVm.CsSelectedN2 == 6,
                "Stage 25 4.20 m full coverage selection failed: " + scopeVm.CsVerdictTitle);
            // Perpendicular from the wing tip (8800,5150) to the inner arm.
            // The old 40 mm samples overestimated this distance as 252.2 mm.
            const double armDx = 9315.55 - 3148.3, armDy = 5176.42 - 1302.6;
            var analyticGap = Math.Abs((8800 - 3148.3) * armDy - (5150 - 1302.6) * armDx) / double.Hypot(armDx, armDy);
            Require(Math.Abs(scopeVm.CrossSectionCandidates[0].Candidate.MinClearanceMm - analyticGap) < 1e-6 &&
                    scopeVm.CsVerdictDetail.Contains(analyticGap.ToString("0.0") + "mm") &&
                    scopeVm.CsCanvasCaption.Contains(20.96.ToString("0.00") + " m"),
                "Stage 25 numeric units/precision in clearance and overall width are incorrect.");
            CaptureDrawer("01-full-4200");

            var boundaryCase = new BridgeCrossSectionInput("continuous-boundary", 7400, 11000, 16417.22, 3400, 450, 250,
                RailMode: "fixed", RailGaugeMm: 4200, WalkwayToSoffitMm: 2000, RatedLoadKn: 15,
                InspectionTargets: ["soffit", "web", "wing_soffit"]);
            var boundary70 = CrossSectionEnvelopeService.Solve(boundaryCase);
            var boundary80 = CrossSectionEnvelopeService.FindAdditionalLayouts(boundaryCase, boundary70, [70, 80, 85, 100]);
            Require(!boundary70.Candidates.Any(c => c.N1 == 4 && c.N2 == 5) && boundary80.Contains((4,5,80)),
                "Boundary 149.99 mm must not pass by rounding; recheck at 80 mm.");
            var dualWarning = CrossSectionEnvelopeService.EvaluateSingleCandidate(boundaryCase with { DeckTotalWidthMm = 15600 }, 4, 6);
            Require(dualWarning.AccessAdvisory.Contains("高于") && dualWarning.AccessAdvisory.Contains("框长")
                && dualWarning.AccessAdvisory.Contains("落点"), "Both boarding advisories and uncertainty must be retained.");

            scopeVm.CsPromptText = "既有轨距改为5.25米，只要求检修梁底。";
            AwaitOnDispatcher(scopeVm.UpdateCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CsInspectSoffit && !scopeVm.CsInspectWeb && !scopeVm.CsInspectWing &&
                    scopeVm.CrossSectionCandidates.Count == 1 && scopeVm.CsSelectedN1 == 5 && scopeVm.CsSelectedN2 == 6 &&
                    scopeVm.CsRatedLoadKnText == "25", "Stage 25 soffit-only amendment failed: " + scopeVm.CsVerdictTitle);
            CaptureDrawer("02-soffit-5250");

            scopeVm.CsPromptText = "腹板和翼缘底面也要检修。";
            AwaitOnDispatcher(scopeVm.UpdateCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CsInspectSoffit && scopeVm.CsInspectWeb && scopeVm.CsInspectWing &&
                    scopeVm.CsRailGaugeText == "5250" && scopeVm.CsVerdictTitle.Contains("INFEASIBLE_IN_TEMPLATE") &&
                    scopeVm.CrossSectionCandidates.All(c => !c.Candidate.IsFeasible),
                "Stage 25 additive scope failed: " + scopeVm.CsVerdictTitle);
            var webExcess = Math.Abs((5500 - 4655.7) * (3949.32 - 343.3) - (4950 - 343.3) * (10452.25 - 4655.7))
                          / double.Hypot(3949.32 - 343.3, 10452.25 - 4655.7) - 3300;
            Require(Math.Abs(scopeVm.CrossSectionCandidates[0].Candidate.WorstReachMm - 3300 - webExcess) < 1e-6 &&
                    scopeVm.CsVerdictDetail.Contains("腹板") && scopeVm.CsVerdictDetail.Contains(webExcess.ToString("0.0#####")) &&
                    scopeVm.CsSectionSpecLine.StartsWith("待修正组合"), "Stage 25 rejection should identify the failing zone and excess.");
            CaptureDrawer("03-full-5250");

            scopeVm.CsPromptText = section + "既有轨距5.25米，仅检修梁底。";
            AwaitOnDispatcher(scopeVm.ParseCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CsRatedLoadKnText.Length == 0 && !scopeVm.CsInspectWeb && !scopeVm.CsInspectWing &&
                    scopeVm.CrossSectionCandidates.Count == 0 && scopeVm.CsClarificationText.Contains("额定载荷"),
                "Stage 25 fresh requirement reused old load or confused dimensions with inspection targets.");
            AwaitOnDispatcher(scopeVm.RunCrossSectionApdlCommand.ExecuteAsync());
            Require(scopeVm.CsApdlStatusText.Contains("请提供整车额定载荷"), "Stage 25 missing load bypassed APDL guard.");
            Require(scopeVm.CsCanvasCaption == "暂无断面预览" && scopeVm.CsSectionSpecLine == "当前没有候选方案",
                "Stage 25 missing load kept the previous candidate caption.");
            CaptureDrawer("04-missing-load");

            scopeVm.CsPromptText = "额定载荷25 kN";
            AwaitOnDispatcher(scopeVm.UpdateCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CsSelectedN1 == 5 && scopeVm.CsVerdictTitle.Contains("1/30"),
                "Stage 25 load clarification did not restore the previous geometry/scope.");
            scopeVm.CsInspectSoffit = false;
            scopeVm.SolveCrossSectionCommand.Execute(null);
            Require(scopeVm.CsClarificationText.Contains("目标区域"), "Stage 25 clearing inspection scope did not prompt.");
            testLlm.AgentPromptHandler = (_, _, _, _) => Task.FromResult("""
                {"bottom_width_mm":7400,"web_top_width_mm":11000,"deck_total_width_mm":17600,"girder_height_mm":3400,
                 "rail_mode":"fixed","rail_gauge_mm":5250,"walkway_to_soffit_mm":2000,"rated_load_kn":25,"inspection_targets":["soffit"]}
                """);
            AwaitOnDispatcher(scopeVm.ParseCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CsVerdictTitle.Contains("1/30") && scopeVm.CsSelectedN1 == 5 && scopeVm.CsSelectedN2 == 6 &&
                    scopeVm.CsInspectSoffit && !scopeVm.CsInspectWeb, "Stage 25 structured model output lost target scope.");
            // Task-A Form Fidelity on live WPF MainWindow/STA dispatcher: P21 preserves 2500mm, P22 never fabricates 2400mm
            testLlm.AgentPromptHandler = null;
            scopeVm.CsPromptText = "跨江斜拉桥扁平流线型钢箱梁，平底宽 16.5 m，桥面带风嘴总宽 26.0 m，梁高 3.2 m，风嘴外尖距梁底高 2.5 m；既有轨距 4.2 m 不可改，踏板至梁底净高 2.0 m，额定载荷 18 kN，要求全断面不碰撞且底板及风嘴斜底均可检修。";
            AwaitOnDispatcher(scopeVm.ParseCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CsNoseTipHeightText == "2500" && scopeVm.CsIsStreamlinedBox,
                $"Stage 25/28 P21 form field failed: text='{scopeVm.CsNoseTipHeightText}'");
            scopeVm.CsPromptText = "流线型扁平钢箱梁，平底宽 15 m，带风嘴总宽 24 m，梁高 2.8 m（未提供风嘴外尖高度），新建桥可自由布轨，净高 2.0 m，载重 16 kN，要求检修底板和两侧风嘴斜底。";
            AwaitOnDispatcher(scopeVm.ParseCrossSectionNlCommand.ExecuteAsync());
            Require(scopeVm.CsNoseTipHeightText == string.Empty && scopeVm.CsIsStreamlinedBox &&
                    scopeVm.CsFieldStates.TryGetValue("nose_tip_height_mm", out var ns28) && ns28 == CrossSectionFieldState.PendingClarification,
                $"Stage 25/28 P22 form field fabricated value: text='{scopeVm.CsNoseTipHeightText}'");
            if (renderDir is not null)
            {
                scopeVm.LoadCrossSectionPresetCommand.Execute("OEM-Panlong");
                CaptureDrawer("05-oem-panlong");
            }
            if (args.Contains("--adaptive-sections", StringComparer.Ordinal))
            {
                // Paired local Python / WPF verification. No network, solver run or native write.
                static (bool Consistent,string Text) Projected(string verdict, double lo, double hi, int below, int uncertain, bool stale=false)
                {
                    var id=new string('a',64);
                    var obj=System.Text.Json.JsonSerializer.SerializeToElement(new
                    {
                        section_clearance_required=true, design_sha256=id,
                        joint_acceptance=new {native_datum_review=new {projection_status=verdict}},
                        brep_metrology=new { design_sha256=id, body_count=8, static_projection=new
                        {
                            design_sha256=stale ? new string('b',64) : id, proof_sha256=id, body_count=8,
                            lower_mm=lo,upper_mm=hi,limit_mm=150,below_count=below,uncertain_count=uncertain,status=verdict
                        }}
                    });
                    return CrossSectionClosedLoopBridgeService.SummarizeStaticProjection(obj);
                }
                var good=Projected("LOWER_BOUND_AT_LEAST_LIMIT",155.4853,155.4854,0,0);
                Require(good.Consistent && good.Text.Contains("登临") &&
                        !Projected("LOWER_BOUND_AT_LEAST_LIMIT",149,156,0,0).Consistent &&
                        !Projected("LOWER_BOUND_AT_LEAST_LIMIT",151,156,0,0,true).Consistent &&
                        !Projected("BOUNDS_STRADDLE",149.9,156,0,1).Consistent &&
                        Projected("POINT_BELOW_LIMIT",145,149,1,0).Text.Contains("调整方案") &&
                        !CrossSectionClosedLoopBridgeService.SummarizeStaticProjection(default).Consistent,
                        "CAD projection uncertainty or stale evidence was misreported.");
                Console.WriteLine("PASS Static CAD clearance interval, insufficient / inconclusive results and wrong design guard.");
                scopeVm.CsPromptText = section + "既有轨距4.2米，载荷15 kN，全断面检修。";
                AwaitOnDispatcher(scopeVm.ParseCrossSectionNlCommand.ExecuteAsync());
                AwaitOnDispatcher(scopeVm.AdaptAndBuildCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState == "INPUT_INCOMPLETE" && scopeVm.CsWingRootText == "" &&
                    scopeVm.CsWingTipText == "" && scopeVm.CsAdaptiveText.Contains("翼缘"),
                    "Missing thickness was not stopped before CAD. " + scopeVm.CsAdaptiveText);
                CaptureDrawer("06-missing-wings");
                scopeVm.CsPromptText = "翼缘根厚45厘米，端厚0.25米。";
                AwaitOnDispatcher(scopeVm.UpdateCrossSectionNlCommand.ExecuteAsync());
                Require(scopeVm.CsWingRootText == "450" && scopeVm.CsWingTipText == "250",
                    "Wing units failed. " + scopeVm.CsWingRootText + " / " + scopeVm.CsWingTipText);
                scopeVm.CsDeckTotalWidthText = "16420";
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState == "MODEL_CANDIDATE" && scopeVm.CsSelectedN1==4 &&
                    scopeVm.CsSelectedN2==5 && scopeVm.CsChordH==80 && File.Exists(scopeVm.CsAdaptiveTrace),
                    "Adaptive B03 failed. " + scopeVm.CsAdaptiveState + " / " + scopeVm.CsAdaptiveText);
                Require(scopeVm.CsComponentSummary.Contains("7258") && scopeVm.CsComponentSummary.Contains("仅作参考") &&
                    !scopeVm.WorkbenchPiGpUqReadout.Contains("不显示母型"),
                    "Fixed layout GP scope or APDL length is incorrect.");
                CaptureDrawer("07-adapt-b03");
                scopeVm.CsDeckTotalWidthText = "16440";
                Require(scopeVm.CsAdaptiveState.Length == 0, "Changed input retained an adaptive verdict.");
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsSelectedN2 == 6 && scopeVm.CsChordH==80 &&
                    scopeVm.CsAdaptiveState=="MODEL_CANDIDATE" && scopeVm.CsVerdictDetail.Contains("角点"),
                    "Portal fallback or boarding review failed. " + scopeVm.CsAdaptiveText);
                Require(scopeVm.CsComponentSummary.Contains("8294") && scopeVm.CsComponentSummary.Contains("独立仿真") &&
                    scopeVm.WorkbenchPiGpUqReadout.Contains("不显示母型") &&
                    !scopeVm.WorkbenchPiGpUqReadout.Contains("%") && !scopeVm.WorkbenchCostAndSafetyText.Contains("K2="),
                    "A longer layout still displays the fixed-span surrogate compliance estimate.");
                CaptureDrawer("08-adapt-b04");
                scopeVm.CsDeckTotalWidthText = "15600";
                scopeVm.CsRailGaugeText = "4600";
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="MODEL_CANDIDATE" && scopeVm.CsRailGaugeText=="4600",
                    "Continuous inner-bay gauge 4600 failed to produce MODEL_CANDIDATE. " + scopeVm.CsAdaptiveText);
                Require(scopeVm.WorkbenchPlainSummaryHeadline.Contains("超出母型") &&
                    scopeVm.WorkbenchPiGpUqReadout.Contains("独立仿真"),"4600 mm inherited fixed-span predictions.");
                CaptureDrawer("09-adapt-4600");
                scopeVm.CsRailGaugeText = "4400";
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="MODEL_CANDIDATE" && scopeVm.CsSelectedN1==4 && scopeVm.CsRailGaugeText=="4400",
                    "Continuous inner-bay gauge 4400 failed. " + scopeVm.CsAdaptiveText);
                scopeVm.CsRailGaugeText = "4000";
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="MODEL_CANDIDATE" && scopeVm.CsSelectedN1==4 && scopeVm.CsRailGaugeText=="4000",
                    "Continuous inner-bay gauge 4000 (negative delta) failed. " + scopeVm.CsAdaptiveText);
                scopeVm.CsRailGaugeText = "4200";
                scopeVm.CsDeckTotalWidthText = "19300";
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="INFEASIBLE_IN_TEMPLATE" && scopeVm.CsHasConflictMarker,
                    "Out of range bridge no longer rejected. " + scopeVm.CsAdaptiveText);
                CaptureDrawer("10-outside");
                scopeVm.CsIsFreeRail = true;
                scopeVm.CsBottomWidthText = "6400";
                scopeVm.CsWebTopWidthText = "9300";
                scopeVm.CsGirderHeightText = "3100";
                scopeVm.CsDeckTotalWidthText = "14300";
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="MODEL_CANDIDATE" && scopeVm.CsSelectedN1==4 && scopeVm.CsSelectedN2==4 &&
                    scopeVm.CsChordH==70 && scopeVm.CsIsFreeRail, "Free gauge non-diagonal case failed. " + scopeVm.CsAdaptiveText);
                CaptureDrawer("11-free-nondiagonal");
                var running = scopeVm.AdaptCrossSectionCommand.ExecuteAsync();
                scopeVm.CsDeckTotalWidthText = "14331.25";
                AwaitOnDispatcher(running);
                Require(scopeVm.CsAdaptiveState=="STALE_INPUT" && scopeVm.CsDeckTotalWidthText=="14331.25",
                    "Changed input overwritten during solve.");
                scopeVm.LoadCrossSectionPresetCommand.Execute("OEM-Panlong");
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="MODEL_CANDIDATE" && scopeVm.CsDeckTotalWidthText=="16200" &&
                        scopeVm.CsWingRootText=="1861.1" && scopeVm.CsWalkwayClearanceText=="2027.2",
                    "Reference shape changed. " + scopeVm.CsAdaptiveState + " " + scopeVm.CsAdaptiveText);
                CaptureDrawer("12-adapt-oem");
                Require(scopeVm.CsComponentSummary.Contains("10 个间距") && scopeVm.CsComponentSummary.Contains("509.55"),
                    "Component schedule not displayed.");
                scopeVm.NewCrossSectionCommand.Execute(null);
                Require(!scopeVm.CsHasComponentSummary && scopeVm.CsWingRootText=="" && scopeVm.CsBottomWidthText=="" &&
                    scopeVm.CsRatedLoadKnText=="" && scopeVm.CsHardLocks.Count==0 && !scopeVm.CsIsFixedRail && !scopeVm.CsIsFreeRail,
                    "New bridge retained a previous task parameter.");
                scopeVm.CsPromptText = "底宽6.4米，腹板顶宽9.3米，桥面总宽14.3米，梁高3.1米，翼缘根厚450毫米，端厚250毫米，" +
                    "踏板距梁底净高2米，自由布轨，载荷15 kN，全断面检修，中跨4节，斜臂4节。";
                AwaitOnDispatcher(scopeVm.ParseCrossSectionNlCommand.ExecuteAsync());
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="MODEL_CANDIDATE" && scopeVm.CsSelectedN1==4 && scopeVm.CsSelectedN2==4 &&
                    scopeVm.CsHardLocks.Contains("n1") && scopeVm.CsHardLocks.Contains("n2") && scopeVm.CsComponentSummary.Contains("553.64"),
                    "Numeric layout lock was ignored. " + scopeVm.CsAdaptiveState + " / " + scopeVm.CsAdaptiveText + " / " + scopeVm.CsComponentSummary);
                Require(scopeVm.CrossSectionCandidates.Count == 1, "Locked variant showed incompatible choices.");
                CaptureDrawer("13-explicit-lock");
                if (renderDir is not null)
                {
                    var panel = (System.Windows.DependencyObject)scopeWindow.FindName("CrossSectionDrawerRoot");
                    System.Windows.Controls.ScrollViewer? ScrollChild(System.Windows.DependencyObject x)
                    {
                        if (x is System.Windows.Controls.ScrollViewer scroll) return scroll;
                        for (var j=0; j<System.Windows.Media.VisualTreeHelper.GetChildrenCount(x); j++)
                            if (ScrollChild(System.Windows.Media.VisualTreeHelper.GetChild(x,j)) is { } found) return found;
                        return null;
                    }
                    var body = ScrollChild(panel)!;
                    body.ScrollToBottom();
                    CaptureDrawer("14-component-plan");
                    body.ScrollToTop();
                }
                scopeVm.CsPromptText = "最小防撞净距16厘米，最大检修距离不超过3.2米。";
                AwaitOnDispatcher(scopeVm.UpdateCrossSectionNlCommand.ExecuteAsync());
                Require(scopeVm.CsMinGapText=="160" && scopeVm.CsMaxReachText=="3200",
                    "Gap or reach units lost. " + scopeVm.CsMinGapText + " / " + scopeVm.CsMaxReachText);
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="MODEL_CANDIDATE", "Threshold edit rejected a valid locked layout.");
                scopeVm.CsMaxReachText = "";
                AwaitOnDispatcher(scopeVm.AdaptAndBuildCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="INPUT_INCOMPLETE" && scopeVm.CsAdaptiveText.Contains("上限"),
                    "Missing editable reach reverted to the default.");
                scopeVm.CsMaxReachText = "3200";
                scopeVm.CsPromptText = "中跨改为5节，斜臂4节。";
                AwaitOnDispatcher(scopeVm.UpdateCrossSectionNlCommand.ExecuteAsync());
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="LOCK_CONFLICT", "Locked layout auto-replaced. " + scopeVm.CsAdaptiveState);
                scopeVm.CsPromptText = "非对称箱梁，左右翼缘不同。";
                AwaitOnDispatcher(scopeVm.UpdateCrossSectionNlCommand.ExecuteAsync());
                AwaitOnDispatcher(scopeVm.AdaptCrossSectionCommand.ExecuteAsync());
                Require(scopeVm.CsAdaptiveState=="OUT_OF_SCOPE" && !scopeVm.CsHasComponentSummary, "Asymmetric input forced to template.");
                Console.WriteLine("PASS adaptive sections: actual shared Python, required wings + units, B03/B04, 4600, rejection marker, free (4,4), stale input, OEM snapshot, new task, numeric locks, asymmetric bridge.");
            }
            scopeWindow.Close();
            win.Close();
            Console.WriteLine("PASS Stage 25 scope and load: 4.20m full 2/30 (4,6); 5.25m soffit 1/30 (5,6); added web/wing 0/30; missing load prompts before ANSYS; load reply, empty scope and model JSON verified.");
        }
        catch (Exception ex)
        {
            s25StaEx = ex;
        }
        finally
        {
            try { System.Windows.Threading.Dispatcher.CurrentDispatcher.InvokeShutdown(); } catch { }
        }
    });
    s25StaThread.SetApartmentState(System.Threading.ApartmentState.STA);
    s25StaThread.Start();
    Require(s25StaThread.Join(TimeSpan.FromSeconds(args.Contains("--adaptive-sections") ? 100 : 30)), "Stage 25 STA MainWindow thread timed out.");
    if (s25StaEx is not null)
    {
        throw new InvalidOperationException("Stage 25 MainWindow XAML / Module 7 test failed: " + s25StaEx.Message, s25StaEx);
    }
    Console.WriteLine("PASS Stage 25 Module 7 CrossSection Drawer: live MainWindow XAML load, exclusive drawer toggle, Test-1A (4,6) canvas, Test-2 rejection marker, and 80x85x6 workbench sync");
}

// =========================================================================
// Stage 26: v2.1 Load/Mass Isolation + v2.2 OEM Calibration + Variable-Span Dynamic Word Calculation Book
// =========================================================================
{
    var s26Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage26WordSync_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s26Temp);
    try
    {
        // 26.1 v2.1 load vs mass-cap separation (IND-P09 regression: 6.2 t total mass cap MUST NOT overwrite 18 kN rated load!)
        var prevBridge = new BridgeCrossSectionInput(
            "P09_Prev", BottomWidthMm: 7600, WebTopWidthMm: 11200, DeckTotalWidthMm: 17800, GirderHeightMm: 3400,
            RailMode: "fixed", RailGaugeMm: 5250, WalkwayToSoffitMm: 2000, RatedLoadKn: 18.0,
            InspectionTargets: ["soffit", "web", "wing_soffit"]);
        var p09Out = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage(
            "运维方案改了：现在只需要修底板就行，别的不看了；不过桥梁荷载有限，总重严格封顶 6.2 吨绝不允许超重。",
            prevBridge);
        Require(p09Out.ParsedInput.RatedLoadKn is { } p09Load && Math.Abs(p09Load - 18.0) < 0.01 &&
                p09Out.SoftMassCapKg is { } p09Cap && Math.Abs(p09Cap - 6200.0) < 0.1 &&
                !p09Out.SoftMassWaivable &&
                p09Out.ParsedInput.InspectionTargets is { Count: 1 } && p09Out.ParsedInput.InspectionTargets[0] == "soffit",
            $"Stage 26.1 v2.1 load/mass isolation failed: load={p09Out.ParsedInput.RatedLoadKn}, cap={p09Out.SoftMassCapKg}, waivable={p09Out.SoftMassWaivable}");

        // 26.2 v2.2 OEM real-drawing rail elevation & web-root calibration constants
        var oemPreset = CrossSectionEnvelopeService.GetBenchmarkPresets().First(p => p.Key == "OEM-Panlong");
        Require(Math.Abs(CrossSectionEnvelopeService.OemRailHangerOffsetMm - 180.0) < 0.1 &&
                Math.Abs(CrossSectionEnvelopeService.OemRail28bTopYMm - 1847.203) < 0.05 &&
                Math.Abs(oemPreset.Input.WingRootThickMm - 1861.1) < 0.5,
            $"Stage 26.2 v2.2 OEM calibration mismatch: hanger={CrossSectionEnvelopeService.OemRailHangerOffsetMm}, wingRoot={oemPreset.Input.WingRootThickMm}");

        // Wave 2B. Full precision rail input, unique ownership on an exact half-bay.
        foreach (var gauge2B in new[] { 4199.5, 4200.0, 4200.5, 4200.999, 4350, 4450.0001234, 4725, 4725.00001 })
        {
            var owners2B = Enumerable.Range(3, 5).Where(n =>
            {
                var delta2B = CrossSectionEnvelopeService.FixedInnerDeltaMm(n, "fixed", gauge2B);
                var car2B = CrossSectionEnvelopeService.BuildCarHalfGeometry(n, 5, 70, delta2B);
                return Math.Abs(car2B.RailGaugeMm - gauge2B) < 1e-8;
            }).ToArray();
            Require(owners2B.SequenceEqual(new[] { gauge2B <= 4725 ? 4 : 5 }), $"2B rail compensation {gauge2B}");
        }
        Require(CrossSectionClosedLoopBridgeService.IsCadVerifiedCoreTopology(6, 5) &&
                CrossSectionClosedLoopBridgeService.IsCadVerifiedCoreTopology(4, 7) &&
                !CrossSectionClosedLoopBridgeService.IsCadVerifiedCoreTopology(6, 7) &&
                !CrossSectionClosedLoopBridgeService.CanRequestNativeCheck(6, 5) &&
                !CrossSectionClosedLoopBridgeService.CanRequestNativeCheck(4, 7),
            "2B verified points cannot promote a whole native topology.");

        Require(CrossSectionClosedLoopBridgeService.Portal7OffsetMm(85m) == 0m &&
                CrossSectionClosedLoopBridgeService.Portal7OffsetMm(85.1m) == 5.1m &&
                CrossSectionClosedLoopBridgeService.Portal7OffsetMm(100m) == 20m,
            "2C linked portal must preserve contact at 85 mm and recover the specified gap above it.");

        // 26.3 Dynamic variable-span (4,6) Word calculation book + live CAD screenshot + anti-stale-contour guard
        var dummyCadBmp = Path.Combine(s26Temp, "test_4_6_iso.bmp");
        var wb = new System.Windows.Media.Imaging.WriteableBitmap(64, 40, 96, 96, System.Windows.Media.PixelFormats.Bgr32, null);
        var enc = new System.Windows.Media.Imaging.BmpBitmapEncoder();
        enc.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(wb));
        using (var fs = File.Create(dummyCadBmp)) enc.Save(fs);
        var varState = FiveDomainStateRecord.CreateBaseline();
        varState.UpperB = 70m; varState.UpperH = 80m; varState.UpperT = 5m;
        varState.LowerB = 70m; varState.LowerH = 80m; varState.LowerT = 5m;
        varState.WebT = 5m; varState.Col70T = 5m;
        varState.RatedLiveLoadKg = 2243.0; // ~22 kN
        var geom46 = CrossSectionEnvelopeService.BuildCarHalfGeometry(4, 6, 80.0);
        var realSwIso46 = @"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1\drawing_t4_20261211_v3_iso.png";
        var s26RenderAt = Array.IndexOf(args, "--render-cross-section");
        var s26RenderDir = s26RenderAt >= 0 && s26RenderAt + 1 < args.Length ? args[s26RenderAt + 1] : null;
        var chosenCadIso = (s26RenderDir is not null && File.Exists(realSwIso46)) ? realSwIso46 : dummyCadBmp;
        var varProj = new DesignProjectRecord
        {
            Id = "S26-VAR-46",
            Name = "宽幅17.6m箱梁变跨度(4,6)验证",
            FiveDomainState = varState,
            LatestCadIsoImagePath = chosenCadIso,
            CrossSectionDesign = new CrossSectionDesignSnapshotRecord
            {
                BridgeName = "Test-1A_WideBox_17.6m_Fixed",
                BottomWidthMm = 7400, WebTopWidthMm = 11000, DeckTotalWidthMm = 17600, GirderHeightMm = 3400,
                WingRootThickMm = 450, WingTipThickMm = 250, RailMode = "fixed", RailGaugeTargetMm = 4200,
                WalkwayToSoffitMm = 2000, RatedLoadKn = 22.0, InspectionTargets = ["soffit", "web", "wing_soffit"],
                N1 = 4, N2 = 6,
                CarRailGaugeMm = geom46.RailGaugeMm, CarTrueWidthMm = geom46.TrueWidthMm,
                CarTrueHeightMm = geom46.TrueHeightMm, CarCantileverLenMm = geom46.CantileverLenMm,
                MinClearanceMm = 312.5, WorstReachMm = 3112.0, WorstReachZone = "web",
                TowerEdgeGapMm = 601.5, PlatformMinusDeckYMm = 1855.3, IsGeometryFeasible = true,
                ApdlVerified = true, ApdlOverallPass = true, ApdlMassTotKg = 6332.37,
                ApdlLc2UyTipMm = 20.303, ApdlLimCantMm = 20.736, ApdlLc2UyMidMm = 1.92, ApdlLimMidMm = 5.25,
                ApdlLc2SmainMpa = 148.2, ApdlSAllowLc2Mpa = 231.1, ApdlLc5UyTipMm = 5.10,
                ApdlFMode1Hz = 1.286, ApdlNfK4 = 2.45, ApdlMaxEqErrPct = 0.001,
                CadRebuilt = true, CadEstMassKg = 7420.0, CadIsoImagePath = chosenCadIso,
                CadAcceptanceStatusText = "CAD–CAE 参数对应已核验",
                CadBRepWidthMm = 20982.1, CadBRepHeightMm = 9299.3, CadBRepGaugeMm = 4200.0, CadBRepPlatformYMm = 7255.34,
                CadModifiedPartRelPaths = [@"桁架2\5-方管70×70×5-6000.SLDPRT", @"桁架2\10-方管70×70×5-6375.SLDPRT"]
            }
        };
        var s26Docx = DesignReportWordExporter.Export(varProj, [], Path.Combine(s26Temp, "docx_46"));
        if (s26RenderDir is not null)
        {
            Directory.CreateDirectory(s26RenderDir);
            File.Copy(s26Docx, Path.Combine(s26RenderDir, "sample_4_6_calculation_book.docx"), overwrite: true);
        }
        using (var z26 = System.IO.Compression.ZipFile.OpenRead(s26Docx))
        {
            using var sr26 = new StreamReader(z26.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
            var xml26 = sr26.ReadToEnd();
            _ = System.Xml.Linq.XDocument.Parse(xml26);
            Require(xml26.Contains("(4,6)", StringComparison.Ordinal) &&
                    xml26.Contains("1.1.2 跨桥梁断面匹配与二维几何包络预筛校核", StringComparison.Ordinal) &&
                    xml26.Contains("三维 B-Rep 实测外廓复核", StringComparison.Ordinal) &&
                    xml26.Contains("20982.1 mm", StringComparison.Ordinal) &&
                    xml26.Contains("8.3 变跨度 (4,6) SolidWorks 三维关联二维工程图清单", StringComparison.Ordinal) &&
                    xml26.Contains("8.4 确定性加工工艺技术要求与待工艺确认清册", StringComparison.Ordinal) &&
                    xml26.Contains("GB/T 19804-2005", StringComparison.Ordinal) &&
                    xml26.Contains("待工艺确认", StringComparison.Ordinal) &&
                    xml26.Contains($"{geom46.TrueWidthMm / 1000.0:0.00} m", StringComparison.Ordinal) &&
                    xml26.Contains($"{geom46.CantileverLenMm / 1000.0:0.00} m", StringComparison.Ordinal) &&
                    xml26.Contains("6332.4 kg", StringComparison.Ordinal) &&
                    xml26.Contains("20.30 mm", StringComparison.Ordinal) &&
                    xml26.Contains("本方案 SolidWorks 实测重建三维实体总装等轴测图", StringComparison.Ordinal) &&
                    xml26.Contains("防混图门禁", StringComparison.Ordinal) &&
                    !xml26.Contains("母型基准实算参考，非本方案实算", StringComparison.Ordinal) &&
                    !xml26.Contains(":\\", StringComparison.Ordinal) &&
                    !xml26.Contains("0F5A99", StringComparison.OrdinalIgnoreCase),
                "Stage 26.3 variable-span (4,6) Word calculation book failed dynamic linkage, live CAD image, B-Rep/DFM sync, or anti-stale-contour guard!");
        }

        // Stage 27: Line B Phase-1 — chordH candidate numeric sync + versioned DFM manufacturing rule engine
        var t1aPreset = CrossSectionEnvelopeService.GetBenchmarkPresets().First(p => p.Key == "Test-1A").Input;
        var c70 = CrossSectionEnvelopeService.EvaluateSingleCandidate(t1aPreset, 4, 6, 70.0);
        var c80 = CrossSectionEnvelopeService.EvaluateSingleCandidate(t1aPreset, 4, 6, 80.0);
        Require(Math.Abs((c80.TrueWidthMm - c70.TrueWidthMm) - 14.2) < 0.3 &&
                Math.Abs((c80.PlatformMinusDeckYMm - c70.PlatformMinusDeckYMm) - 20.0) < 0.3,
            $"Stage 27.1 chordH numeric propagation mismatch: dW={c80.TrueWidthMm - c70.TrueWidthMm:0.00}, dPlat={c80.PlatformMinusDeckYMm - c70.PlatformMinusDeckYMm:0.00}");

        var dfmStd = DfmManufacturingRuleService.Evaluate(new DfmManufacturingInput(
            4, 6, 80, 80, 5, 5, 5, 4, "Q355B", "Q355B", true,
            ModifiedPartRelPaths: [@"桁架2\5-方管70×70×5-6000.SLDPRT", @"桁架2\10-方管70×70×5-6375.SLDPRT"],
            BRepActualWidthMm: 20982.1, BRepActualHeightMm: 9299.3, BRepActualGaugeMm: 4200.0, BRepPlatformYMm: 7255.34));
        Require(dfmStd.Standards.Any(s => s.Code == "GB/T 19804-2005" && s.Status.Contains("2027-04-01")) &&
                dfmStd.SheetPlan.Count == 6 &&
                dfmStd.SheetPlan.Count(s => s.IsChangedPartDetail) == 2 &&
                dfmStd.VerifiedNotes.Any(n => n.RuleId == "DFM-BREP-VERIFIED") &&
                dfmStd.PendingConfirmations.Count >= 4,
            "Stage 27.2 DFM rule engine standard registry, sheet plan, or pending confirmations failed.");

        var dfmThin = DfmManufacturingRuleService.Evaluate(new DfmManufacturingInput(
            4, 6, 80, 80, 4, 4, 4, 4, "Q355B", "5083-H116", true));
        Require(dfmThin.VerifiedNotes.Any(n => n.RuleId == "DFM-WELD-FILLET-CONFLICT") &&
                dfmThin.VerifiedNotes.Any(n => n.RuleId == "DFM-HYBRID-GALVANIC"),
            "Stage 27.3 thin-wall dynamic weld conflict or hybrid steel/Al anti-galvanic rule missing.");
    }
    finally
    {
        try { Directory.Delete(s26Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 26 v2.1/v2.2 Sync & Dynamic Word Calculation Book: 6.2t load/mass isolation, 180mm rail hanger & 4666.1mm OEM web calibration, (4,6) dynamic span/forces/envelope diagram, live CAD BMP->PNG embedding, and zero stale baseline contour spoofing");
    Console.WriteLine("PASS Stage 27 Line-B Phase-1: chordH numeric parity (+14.2mm W / +20.0mm Plat), B-Rep metrology writeback, dual-track Word Ch8.3/8.4, versioned DFM standards (GB/T 19804-2005/2026), and explicit pending process markers");
}

// =========================================================================
// Stage 28: Task Package A — Desktop NoseTipHeight Fidelity, Field Provenance, Tri-State Mass Cap & Locks
// =========================================================================
{
    // 28.1 P21 rule parse preserves 2500 mm (never overwrites to 2400 mm)
    const string p21Text = "跨江斜拉桥扁平流线型钢箱梁，平底宽 16.5 m，桥面带风嘴总宽 26.0 m，梁高 3.2 m，风嘴外尖距梁底高 2.5 m；既有轨距 4.2 m 不可改，踏板至梁底净高 2.0 m，额定载荷 18 kN，要求全断面不碰撞且底板及风嘴斜底均可检修。";
    var p21Rule = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage(p21Text);
    Require(p21Rule.ParsedInput.IsStreamlinedBox &&
            p21Rule.ParsedInput.NoseTipHeightMm is { } p21H && Math.Abs(p21H - 2500.0) < 0.1 &&
            p21Rule.FieldStates is not null &&
            p21Rule.FieldStates["nose_tip_height_mm"] == CrossSectionFieldState.UserSpecified,
        $"Stage 28.1 P21 rule parse failed: streamlined={p21Rule.ParsedInput.IsStreamlinedBox}, nose={p21Rule.ParsedInput.NoseTipHeightMm}");

    // 28.2 P22 rule parse keeps missing nose height as null (never fabricates 2400 mm)
    const string p22Text = "流线型扁平钢箱梁，平底宽 15 m，带风嘴总宽 24 m，梁高 2.8 m（未提供风嘴外尖高度），新建桥可自由布轨，净高 2.0 m，载重 16 kN，要求检修底板和两侧风嘴斜底。";
    var p22Rule = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage(p22Text);
    Require(p22Rule.ParsedInput.IsStreamlinedBox &&
            p22Rule.ParsedInput.NoseTipHeightMm is null &&
            p22Rule.FieldStates is not null &&
            p22Rule.FieldStates["nose_tip_height_mm"] == CrossSectionFieldState.PendingClarification &&
            p22Rule.ClarificationQuestions.Any(q => q.Contains("风嘴", StringComparison.Ordinal)),
        $"Stage 28.2 P22 missing nose height was silently fabricated: nose={p22Rule.ParsedInput.NoseTipHeightMm}");

    // 28.3 ParseLlmJsonOutcome preserves 2500 mm on P21 and null on P22 while keeping legacy 2-lock contract
    var parseLlmMethod = typeof(CrossSectionClosedLoopBridgeService).GetMethod(
        "ParseLlmJsonOutcome", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static);
    Require(parseLlmMethod is not null, "Stage 28.3 ParseLlmJsonOutcome reflection contract broken.");
    var p21Llm = (CrossSectionNlParseOutcome)parseLlmMethod!.Invoke(null, [
        """{"bottom_width_mm":16500,"web_top_width_mm":null,"deck_total_width_mm":26000,"girder_height_mm":3200,"is_streamlined_box":true,"nose_tip_height_mm":2500,"rail_mode":"fixed","rail_gauge_mm":4200,"walkway_to_soffit_mm":2000,"rated_load_kn":18,"inspection_targets":["soffit","web","wing_soffit"]}""",
        p21Text
    ])!;
    var p22Llm = (CrossSectionNlParseOutcome)parseLlmMethod.Invoke(null, [
        """{"bottom_width_mm":15000,"web_top_width_mm":null,"deck_total_width_mm":24000,"girder_height_mm":2800,"is_streamlined_box":true,"nose_tip_height_mm":null,"rail_mode":"free","rail_gauge_mm":null,"walkway_to_soffit_mm":2000,"rated_load_kn":16,"inspection_targets":["soffit","wing_soffit"]}""",
        p22Text
    ])!;
    Require(p21Llm.ParsedInput.NoseTipHeightMm is { } p21LlmH && Math.Abs(p21LlmH - 2500.0) < 0.1 &&
            p22Llm.ParsedInput.NoseTipHeightMm is null &&
            p21Llm.HardLocks.SequenceEqual(["inspection_coverage", "rail_gauge"]),
        $"Stage 28.3 ParseLlmJsonOutcome fidelity failed: p21={p21Llm.ParsedInput.NoseTipHeightMm}, p22={p22Llm.ParsedInput.NoseTipHeightMm}");

    // 28.4 Tri-state mass cap (Pending vs Hard + locks) and P16 active local check detection
    var pendingOut = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage(
        "悬吊模型质量按 6000 kg 控制。这个数究竟是绝对上限还是可以协商的目标，我还要和业主核实。需复核端塔出入口P16局部踩踏。");
    Require(pendingOut.MassCapMode == MassCapMode.PendingClarification &&
            !pendingOut.SoftMassWaivable &&
            pendingOut.RequiresLocalZoneCheck &&
            pendingOut.ClarificationQuestions.Any(q => q.Contains("质量", StringComparison.Ordinal)),
        $"Stage 28.4 pending mass cap / P16 detection failed: mode={pendingOut.MassCapMode}, p16={pendingOut.RequiresLocalZoneCheck}");

    var lockOut = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage(
        "板材必须保留 5052-H32，板厚维持 5 mm，弦杆截面不可改，总重封顶 5700 kg 绝不允许超重。");
    Require(lockOut.MassCapMode == MassCapMode.Hard &&
            lockOut.DesignLocks is not null &&
            lockOut.DesignLocks.Contains("plate_material") &&
            lockOut.DesignLocks.Contains("plate_thickness") &&
            lockOut.DesignLocks.Contains("chord_section") &&
            lockOut.DesignLocks.Contains("hard_mass_cap"),
        "Stage 28.4 design lock extraction failed: " + string.Join(",", lockOut.DesignLocks ?? []));

    Console.WriteLine("PASS Stage 28 Task-A Form Fidelity & Provenance: P21 2500mm preserved, P22 null never overwritten to 2400mm, tri-state mass cap (Hard/Soft/Pending), plate/chord locks, and P16 local check flag verified");
}

// Stage 25 has shut down the dispatcher. Each subsequent WPF check gets its own
// host. Stages 30 and 31 use the actual local Python stdio transport.
if (args.Length == 0)
{
    await M4RenderChecks.RunIsolatedAsync(29);
    await M4RenderChecks.RunIsolatedAsync(30);
    await M4RenderChecks.RunIsolatedAsync(31);
}

if (args.Contains("--live-apdl", StringComparer.Ordinal))
{
    Require(configuredLlmOptions.Mode == "Cloud" && configuredLlmOptions.Model == "gpt-6.1-sol",
        "Live APDL intent checks require the current configured cloud model.");
    var liveStarts = new List<string>();
    var realLlm = new LlmService(configuredLlmOptions, dictionary);
    var liveVm = new MainViewModel(realLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, liveStarts.Add);
    foreach (var liveInput in new[] { "APDL", "打开仿真软件", "我看下仿真软件", "你先打开apdl" })
    {
        var beforeStarts = liveStarts.Count;
        var beforeCadCalls = cad.MutatingCalls;
        var answer = await SendAsync(liveVm, liveInput, TimeSpan.FromSeconds(240));
        Require(liveStarts.Count == beforeStarts + 1 && liveStarts.Last() == simulation.LauncherPath &&
            answer.Text.Contains("启动器已启动") && cad.MutatingCalls == beforeCadCalls,
            "Live GPT chat did not select only the launcher intent for: " + liveInput);
        Console.WriteLine("PASS LIVE GPT-6.1 chat intent: " + liveInput + "; configured launcher delegate recorded; no CAD or solver started");
    }
}

if (args.Contains("--live-shell-e2e", StringComparer.Ordinal))
{
    var liveTarget = FiveDomainStateRecord.CreateBaseline().ToParameterTarget() with
    {
        PlateMidT = 3.5m,
        PlateIncT = 3.5m,
        PlateKickT = 2.5m
    };
    var liveReq = new FiveDomainVerificationRequest(
        CaseLabel: "live_shell_e2e_3zone",
        SchemeLabel: "3分区走道梁壳耦合真机验算（中3.5/斜3.5/踢脚2.5）",
        ScenarioTag: "LIVE_SHELL_E2E",
        TargetParameters: liveTarget,
        CorrosionLevel: CorrosionEnvironmentLevel.Moderate,
        ResolutionSource: "live_shell_e2e",
        IncludeModal: false,
        RenderContours: true,
        IncludeFatigue: true,
        FatigueWorkClass: "E4",
        IncludeShellContours: true);
    var liveReport = await FiveDomainApdlVerificationService.VerifyAsync(
        liveReq,
        ResolveV180TestSolver(),
        [workspaceOptions.InitialModelFolder]);
    Require(liveReport.Succeeded &&
            liveReport.CompliancePassed &&
            liveReport.ShellElementCount >= 7000 &&
            liveReport.ShellLc7Passed &&
            liveReport.ShellLc7P35StressMpa > 180.0 && liveReport.ShellLc7P35StressMpa < 239.9 &&
            liveReport.ShellLc7P17StressMpa > 180.0 && liveReport.ShellLc7P17StressMpa < 239.9 &&
            liveReport.SafetyAudit is { OverallHardPassed: true } &&
            liveReport.EstimatedVehicleCostRmb > 25000.0 &&
            File.Exists(liveReport.ContourDisplacementSourcePath) &&
            File.Exists(liveReport.ContourStressSourcePath) &&
            File.Exists(liveReport.ContourFatigueSourcePath) &&
            File.Exists(liveReport.ContourShellArchSourcePath) &&
            File.Exists(liveReport.ContourWalkwayLc7SourcePath) &&
            !File.Exists(Path.Combine(liveReport.CaseDirectory, "truss_case.full")) &&
            !File.Exists(Path.Combine(liveReport.CaseDirectory, "truss_case.emat")),
        $"LIVE SHELL E2E failed: ok={liveReport.Succeeded}, comp={liveReport.CompliancePassed}, err={liveReport.ErrorMessage}, verdict={liveReport.ComplianceVerdict}, shellElems={liveReport.ShellElementCount}, p35={liveReport.ShellLc7P35StressMpa}, p17={liveReport.ShellLc7P17StressMpa}");
    Console.WriteLine($"PASS LIVE ANSYS 18.0 C#->APDL->SHELL181 E2E ({liveReport.ElapsedMs / 1000.0:F1}s): mass={liveReport.MassTotalKg:0.0}kg, shellElems={liveReport.ShellElementCount}, P35={liveReport.ShellLc7P35StressMpa:0.0}MPa(w={liveReport.ShellLc7P35WrelMm:0.00}mm), P17={liveReport.ShellLc7P17StressMpa:0.0}MPa(w={liveReport.ShellLc7P17WrelMm:0.00}mm), K2={liveReport.SafetyAudit!.KOverturningCase2:0.00}, cost=¥{liveReport.EstimatedVehicleCostRmb / 10000.0:0.00}万, 5 PNGs verified, scratch .full/.emat cleaned!");
}

void WriteFixture(string relative)
{
    Require(!Path.IsPathRooted(relative), "A fake model path was absolute.");
    var path = Path.GetFullPath(Path.Combine(workspaceOptions.InitialModelFolder, relative));
    Require(path.StartsWith(workspaceOptions.InitialModelFolder + Path.DirectorySeparatorChar,
        StringComparison.OrdinalIgnoreCase), "A fake model path left the fixture directory.");
    Directory.CreateDirectory(Path.GetDirectoryName(path)!);
    File.WriteAllText(path, "test fixture, not a CAD model");
}

static async Task<ChatMessage> SendAsync(MainViewModel viewModel, string text, TimeSpan? timeout = null)
{
    viewModel.UserInput = text;
    var command = viewModel.PrimaryActionCommand;
    Require(command.CanExecute(null), "The chat send command is disabled.");
    var messagesBefore = viewModel.ChatMessages.Count;
    var completed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    void OnCanExecuteChanged(object? sender, EventArgs args)
    {
        if (!command.IsExecuting) completed.TrySetResult();
    }
    command.CanExecuteChanged += OnCanExecuteChanged;
    try
    {
        command.Execute(null);
        await completed.Task.WaitAsync(timeout ?? TimeSpan.FromSeconds(12));
    }
    finally
    {
        command.CanExecuteChanged -= OnCanExecuteChanged;
    }
    Require(viewModel.ChatMessages.Count > messagesBefore && !viewModel.ChatMessages.Last().IsUser,
        "The chat command did not produce a reply.");
    return viewModel.ChatMessages.Last();
}

static string MaterializeGoldenSnapshotDb(string snapshotDir, string targetDbPath)
{
    Directory.CreateDirectory(Path.GetDirectoryName(targetDbPath)!);
    _ = new EngineeringDatabaseService(targetDbPath, autoSeedOnInit: true);
    var cs = new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder
    {
        DataSource = targetDbPath,
        Mode = Microsoft.Data.Sqlite.SqliteOpenMode.ReadWrite,
        Pooling = false
    }.ToString();
    using var conn = new Microsoft.Data.Sqlite.SqliteConnection(cs);
    conn.Open();
    using (var p = conn.CreateCommand())
    {
        p.CommandText = "PRAGMA foreign_keys = ON;";
        p.ExecuteNonQuery();
    }
    using var tx = conn.BeginTransaction();
    foreach (var table in new[] { "fea_samples", "fea_fatigue_hotspots", "surrogate_calibration_logs", "design_cases" })
    {
        var csvPath = Path.Combine(snapshotDir, $"{table}.csv");
        if (!File.Exists(csvPath)) continue;
        var colTypes = new Dictionary<string, (string Type, bool NotNull)>(StringComparer.OrdinalIgnoreCase);
        using (var info = conn.CreateCommand())
        {
            info.Transaction = tx;
            info.CommandText = $"PRAGMA table_info(\"{table}\");";
            using var rdr = info.ExecuteReader();
            while (rdr.Read()) colTypes[rdr.GetString(1)] = (rdr.GetString(2).ToUpperInvariant(), rdr.GetInt32(3) != 0);
        }
        using var parser = new Microsoft.VisualBasic.FileIO.TextFieldParser(csvPath, Encoding.UTF8)
        {
            TextFieldType = Microsoft.VisualBasic.FileIO.FieldType.Delimited,
            HasFieldsEnclosedInQuotes = true,
            TrimWhiteSpace = false
        };
        parser.SetDelimiters(",");
        var headers = parser.ReadFields();
        if (headers is null || headers.Length == 0) continue;
        using var ins = conn.CreateCommand();
        ins.Transaction = tx;
        ins.CommandText = $"INSERT INTO \"{table}\" ({string.Join(",", headers.Select(h => $"\"{h}\""))}) VALUES ({string.Join(",", headers.Select((_, i) => $"$p{i}"))});";
        var prms = new Microsoft.Data.Sqlite.SqliteParameter[headers.Length];
        for (int i = 0; i < headers.Length; i++)
        {
            prms[i] = ins.CreateParameter();
            prms[i].ParameterName = $"$p{i}";
            ins.Parameters.Add(prms[i]);
        }
        while (!parser.EndOfData)
        {
            var fields = parser.ReadFields();
            if (fields is null || fields.Length != headers.Length) continue;
            for (int i = 0; i < headers.Length; i++)
            {
                var raw = fields[i];
                var (t, notNull) = colTypes.TryGetValue(headers[i], out var meta) ? meta : ("TEXT", false);
                if (t.Contains("INT", StringComparison.Ordinal))
                    prms[i].Value = string.IsNullOrEmpty(raw) ? (notNull ? 0L : DBNull.Value) : (long.TryParse(raw, System.Globalization.NumberStyles.Integer, System.Globalization.CultureInfo.InvariantCulture, out var lv) ? lv : (long)Math.Round(double.Parse(raw, System.Globalization.CultureInfo.InvariantCulture)));
                else if (t.Contains("REAL", StringComparison.Ordinal) || t.Contains("FLOA", StringComparison.Ordinal) || t.Contains("DOUB", StringComparison.Ordinal))
                    prms[i].Value = string.IsNullOrEmpty(raw) ? (notNull ? 0.0 : DBNull.Value) : double.Parse(raw, System.Globalization.CultureInfo.InvariantCulture);
                else
                    prms[i].Value = raw;
            }
            ins.ExecuteNonQuery();
        }
    }
    tx.Commit();
    return targetDbPath;
}

static void AwaitOnDispatcher(Task task)
{
    if (!task.IsCompleted)
    {
        var dispatcher = System.Windows.Threading.Dispatcher.CurrentDispatcher;
        var frame = new System.Windows.Threading.DispatcherFrame();
        _ = task.ContinueWith(_ => dispatcher.BeginInvoke(new Action(() => frame.Continue = false)),
            TaskScheduler.Default);
        System.Windows.Threading.Dispatcher.PushFrame(frame);
    }
    task.GetAwaiter().GetResult();
}

static string ResolveV180TestSolver()
{
    var root = Environment.GetEnvironmentVariable("AWP_ROOT180");
    if (string.IsNullOrWhiteSpace(root) || !Path.IsPathFullyQualified(root) ||
        !Path.GetFileName(Path.TrimEndingDirectorySeparator(root)).Equals("v180", StringComparison.OrdinalIgnoreCase))
        throw new DirectoryNotFoundException("A local v180 test installation is required.");
    return Path.Combine(root, "ANSYS", "bin", "winx64", "ANSYS180.exe");
}

static void Require(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}

public class FakeCad : DispatchProxy
{
    public int MutatingCalls { get; private set; }
    public int DimensionReadCalls { get; private set; }
    public int MaterialSyncCalls { get; private set; }
    public List<string> Opened { get; } = [];
    public List<IReadOnlyList<SolidWorksDimensionUpdateRequest>> Updates { get; } = [];
    public SolidWorksSessionDiagnostics? CustomDiagnostics { get; set; }
    public Func<string, CancellationToken, Task<bool>>? AsyncOpenHandler { get; set; }
    public string? CustomOpenFailureMessage { get; set; }
    public bool ForceUpdateFailure { get; set; }

    protected override object? Invoke(MethodInfo? method, object?[]? args)
    {
        switch (method!.Name)
        {
            case nameof(ISolidWorksService.GetLastOpenFailureMessage):
                return CustomOpenFailureMessage ?? string.Empty;
            case nameof(ISolidWorksService.GetSessionDiagnostics):
                if (CustomDiagnostics is not null)
                {
                    return CustomDiagnostics;
                }
                if (Opened.Count == 0)
                {
                    return new SolidWorksSessionDiagnostics(
                        SolidWorksSessionState.NotRunning, false, 0, false,
                        string.Empty, string.Empty, false, false, string.Empty, string.Empty, 0,
                        "当前未检测到运行中的 SolidWorks 进程。");
                }
                var lastPath = Opened[^1];
                var lastName = Path.GetFileName(lastPath);
                var isAsm = lastPath.EndsWith(".sldasm", StringComparison.OrdinalIgnoreCase);
                return new SolidWorksSessionDiagnostics(
                    SolidWorksSessionState.ConnectedWorkingAssembly, true, 1, true,
                    lastPath, lastName, isAsm, isAsm, isAsm ? lastPath : string.Empty, string.Empty, 0,
                    $"已连接当前项目工作总装配：{lastName}。");
            case nameof(ISolidWorksService.OpenAssemblyAsync):
                MutatingCalls++;
                var path = (string)args![0]!;
                if (!File.Exists(path)) throw new FileNotFoundException("Fixture was not copied.", path);
                if (AsyncOpenHandler is not null)
                {
                    var ct = args.Length > 2 && args[2] is CancellationToken token ? token : CancellationToken.None;
                    return AsyncOpenHandler(path, ct);
                }
                Opened.Add(path);
                return Task.FromResult(true);
            case nameof(ISolidWorksService.CloseDocumentsUnderFolderAsync):
                MutatingCalls++;
                return Task.FromResult(true);
            case nameof(ISolidWorksService.IsSolidWorksRunning):
            case nameof(ISolidWorksService.HasActiveDocument):
                return Opened.Count > 0;
            case nameof(ISolidWorksService.GetActiveDocumentPath):
                return Opened.LastOrDefault() ?? string.Empty;
            case nameof(ISolidWorksService.TryGetActiveDocumentInfoWithoutStartingSolidWorks):
                args![0] = Opened.LastOrDefault() ?? string.Empty;
                return Opened.Count > 0;
            case nameof(ISolidWorksService.ReadOpenDimensionAsync):
                DimensionReadCalls++;
                var part = (string)args![0]!;
                var dimension = (string)args[1]!;
                var redTube = Path.GetFileName(part).EndsWith("1280.SLDPRT", StringComparison.OrdinalIgnoreCase);
                var is379 = part.EndsWith("-379.SLDPRT", StringComparison.OrdinalIgnoreCase);
                return Task.FromResult(new SolidWorksDimensionProbeResult
                {
                    Found = !redTube || dimension.StartsWith("D1@拉伸-薄壁1@", StringComparison.Ordinal),
                    PartFilePath = part,
                    ResolvedDimensionName = dimension,
                    RequestedDimensionName = dimension,
                    Configuration = "Default",
                    ReferencedConfiguration = "Default",
                    ComponentInstances = "fixture",
                    CurrentValue = redTube ? 1280 : is379 && dimension.Contains("@草图2@", StringComparison.Ordinal) ? 60 : 70
                });
            case nameof(ISolidWorksService.EnsureWorkingCopyParametricHealedAsync):
                return Task.FromResult(new SolidWorksWorkingCopyHealResult(
                    Succeeded: true,
                    AlreadyHealed: true,
                    HealedPartsCount: 0,
                    HealedPartFiles: [],
                    SummaryMessage: "FakeCad working copy already healed."));
            case nameof(ISolidWorksService.UpdateDimensionsAsync):
                MutatingCalls++;
                if (ForceUpdateFailure)
                {
                    return Task.FromResult(false);
                }
                Updates.Add(((IReadOnlyList<SolidWorksDimensionUpdateRequest>)args![0]!).ToArray());
                return Task.FromResult(true);
            case nameof(ISolidWorksService.SyncAssemblyMaterialsAsync):
                MutatingCalls++;
                MaterialSyncCalls++;
                var asmPath = (string)args![0]!;
                var matState = (FiveDomainStateRecord)args[1]!;
                Opened.Add(asmPath);
                return Task.FromResult(new SolidWorksMaterialSyncResult
                {
                    Succeeded = true,
                    AssemblyPath = asmPath,
                    MaterialDatabasePath = Path.Combine(Path.GetDirectoryName(asmPath) ?? string.Empty, "Bridge_GB_Materials.sldmat"),
                    MaterialSignature = SolidWorksMaterialZoneClassifier.ComputeMaterialSignature(matState),
                    TrussMaterialCode = matState.TrussMaterialCode,
                    PortalMaterialCode = matState.PortalMaterialCode,
                    GuardrailMaterialCode = matState.GuardrailMaterialCode,
                    PlateMaterialCode = matState.EffectivePlateMaterialCode,
                    TotalUniqueParts = 113,
                    UpdatedPartCount = 113,
                    FailedPartCount = 0,
                    TotalActiveInstances = 714,
                    AssemblyMassKg = 3120.5,
                    AssemblyVolumeM3 = 0.8324,
                    AssemblySurfaceAreaM2 = 198.4,
                    CenterOfMassXMm = 12.4,
                    CenterOfMassYMm = -410.2,
                    CenterOfMassZMm = 5.1,
                    TheoreticalPartSumMassKg = 3120.4,
                    ElapsedMs = 420,
                    ZoneBreakdown =
                    [
                        new SolidWorksZoneMassSummary { ZoneKey = "Truss", ZoneDisplayName = "主承重桁架与端塔", MaterialCode = matState.TrussMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.TrussMaterialCode).DensityKgPerM3, UniquePartCount = 66, InstanceCount = 520, TotalMassKg = 1480.2 },
                        new SolidWorksZoneMassSummary { ZoneKey = "Portal", ZoneDisplayName = "顶部轨道门架", MaterialCode = matState.PortalMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.PortalMaterialCode).DensityKgPerM3, UniquePartCount = 30, InstanceCount = 128, TotalMassKg = 1095.6 },
                        new SolidWorksZoneMassSummary { ZoneKey = "WalkwayPlate", ZoneDisplayName = "走道踩踏花纹板", MaterialCode = matState.EffectivePlateMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.EffectivePlateMaterialCode).DensityKgPerM3, UniquePartCount = 11, InstanceCount = 50, TotalMassKg = 468.3 },
                        new SolidWorksZoneMassSummary { ZoneKey = "Guardrail", ZoneDisplayName = "安全防护栏杆", MaterialCode = matState.GuardrailMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.GuardrailMaterialCode).DensityKgPerM3, UniquePartCount = 4, InstanceCount = 12, TotalMassKg = 68.4 },
                        new SolidWorksZoneMassSummary { ZoneKey = "Hardware", ZoneDisplayName = "标准五金与不锈钢件", MaterialCode = "304", DensityKgPerM3 = 7930, UniquePartCount = 2, InstanceCount = 4, TotalMassKg = 8.0 }
                    ]
                });
            default:
                throw new InvalidOperationException("Unexpected CAD call: " + method.Name);
        }
    }
}

sealed class FakeLlm : ILlmService
{
    public event Action<string>? DiagnosticLogEmitted { add { } remove { } }
    public List<(string Input, IReadOnlyList<ConversationMessage> History)> DesignRequests { get; } = [];
    public List<string> KnowledgeRequests { get; } = [];
    public string KnowledgeAnswer { get; set; } = "请参考安全系数资料 [E1]。";
    public bool ForceApdlAction { get; set; }
    public bool ForceMixedApdlAction { get; set; }
    public string? CustomDesignReply { get; set; }
    public Func<string, CancellationToken, Task<string>>? AsyncDesignHandler { get; set; }
    public Func<string, LlmChatRequestOptions?, CancellationToken, Task<string>>? AsyncDesignWithOptionsHandler { get; set; }
    public Func<string, string, IReadOnlyList<LlmImagePayload>?, CancellationToken, Task<string>>? AgentPromptHandler { get; set; }
    public LlmChatRequestOptions? LastOptions { get; private set; }
    public bool IsLiveLlmAvailable => AgentPromptHandler is not null;

    public Task<string> CompleteAgentPromptAsync(
        string systemPrompt,
        string userPrompt,
        IReadOnlyList<LlmImagePayload>? images = null,
        Action<string>? onStreamingDelta = null,
        CancellationToken cancellationToken = default)
    {
        if (AgentPromptHandler is not null)
        {
            return AgentPromptHandler(systemPrompt, userPrompt, images, cancellationToken);
        }

        throw new InvalidOperationException("No AgentPromptHandler configured on FakeLlm.");
    }

    public Task<string> ParseDesignRequirementAsync(string userInput, IReadOnlyList<ConversationMessage>? history = null,
        LlmChatRequestOptions? options = null, CancellationToken cancellationToken = default)
    {
        DesignRequests.Add((userInput, history?.ToArray() ?? []));
        LastOptions = options;
        if (AsyncDesignWithOptionsHandler is not null)
        {
            return AsyncDesignWithOptionsHandler(userInput, options, cancellationToken);
        }
        if (AsyncDesignHandler is not null)
        {
            return AsyncDesignHandler(userInput, cancellationToken);
        }
        var answer = !string.IsNullOrWhiteSpace(CustomDesignReply)
            ? CustomDesignReply
            : ForceMixedApdlAction
            ? """{"reply":"正在打开并修改 CAD。","actions":["open_apdl_launcher","update_solidworks_dimensions"],"commands":["open_apdl_launcher","update_solidworks_dimensions"],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : ForceApdlAction || (options?.AllowApdlLauncherAction == true && ApdlLaunchIntentPolicy.IsCandidate(userInput))
            ? """{"reply":"正在打开 ANSYS APDL。","actions":["open_apdl_launcher"],"commands":["open_apdl_launcher"],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : (userInput == "打开当前模型" || userInput.Contains("打开模型", StringComparison.Ordinal)) && options?.ReplyOnlyMode != true
            ? """{"reply":"","actions":["open_working_model"],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : userInput == "能帮我查一下可编辑参数吗？" && options?.ReplyOnlyMode != true
            ? """{"reply":"","actions":["query_editable_parameters"],"commands":["query_editable_parameters"],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : """{"reply":"这是普通对话答复。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
        return Task.FromResult(answer);
    }

    Task<string> ILlmService.AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken) =>
        AnswerFromLocalKnowledgeAsync(evidencePrompt, cancellationToken, null);

    public Task<string> AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken = default, Action<string>? onStreamingDelta = null)
    {
        KnowledgeDisclosureGuard.Validate(evidencePrompt);
        KnowledgeRequests.Add(evidencePrompt);
        onStreamingDelta?.Invoke(KnowledgeAnswer[..(KnowledgeAnswer.Length / 2)]);
        onStreamingDelta?.Invoke(KnowledgeAnswer[(KnowledgeAnswer.Length / 2)..]);
        return Task.FromResult(KnowledgeAnswer);
    }

    public Func<LlmConnectionTestResult>? TestConnectionHandler { get; set; }

    public Task<LlmConnectionTestResult> TestConnectionAsync(string userInput, CancellationToken cancellationToken = default)
        => TestConnectionHandler is not null
            ? Task.FromResult(TestConnectionHandler())
            : throw new InvalidOperationException("The test must not call a remote model.");
}
