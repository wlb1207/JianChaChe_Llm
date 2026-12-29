using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Database;

internal static class M4FacadeChecks
{
    internal static async Task RunAsync(bool full)
    {
        static void Check(bool value, string label)
        {
            if (!value) throw new InvalidDataException("M4 bridge check failed: " + label);
        }

        var databaseRoot = Path.Combine(AppPaths.TempDirectory, "m4-db-" + Guid.NewGuid().ToString("N"));
        var dbPath = Path.Combine(databaseRoot, "research.sqlite");
        var db = new EngineeringDatabaseService(dbPath, autoSeedOnInit: false);
        db.UpsertDesignCase(new DesignCaseRecord
        {
            CaseCode = "OLD", Title = "SanLiu", WordReportPath = Path.Combine(AppPaths.RepositoryRoot!, "docs", "demo.docx")
        });
        using (var connection = new Microsoft.Data.Sqlite.SqliteConnection(
                   new Microsoft.Data.Sqlite.SqliteConnectionStringBuilder { DataSource = dbPath, Pooling = false }.ToString()))
        {
            connection.Open();
            using var mark = connection.CreateCommand();
            mark.CommandText = "UPDATE design_cases SET is_official_release=1 WHERE case_code='OLD'";
            Check(mark.ExecuteNonQuery() == 1, "historical archive fixture");
        }
        var legacy = db.QueryDesignCases().Single();
        db.UpsertDesignCase(new DesignCaseRecord { CaseCode = "NEW", GatesPassedCount = 5, ReleaseTag = "R1" });
        Check(legacy.HasLegacyArchiveFlag && db.QueryDesignCases().All(c => !c.IsOfficialRelease && !c.EngineeringRelease)
              && db.QueryDesignCases().Count(c => c.HasLegacyArchiveFlag) == 1, "no promotion of research archives");
        var csv = db.ExportResearchCsvPack(Path.Combine(databaseRoot, "export"));
        var caseExport = File.ReadAllText(Path.Combine(csv.OutputDirectory, "design_cases.csv"));
        Check(!csv.EngineeringRelease && csv.ExportedFiles.Count == 6 &&
              csv.ExportedFiles.All(p => File.ReadLines(p).First().EndsWith(",engineering_release") &&
              File.ReadLines(p).Skip(1).All(line => line.EndsWith(",false"))) &&
              !caseExport.Contains("SanLiu") && !caseExport.Contains("三六") && caseExport.Contains("legacy_archive_flag")
              && caseExport.Contains(@"docs\demo.docx"), "research CSV and historical labels");
        var service = new M4FacadeBridgeService();
        var domain = await service.AssessCadSupportAsync("K_BRACE", framingMode: "fish_belly",
            portalStays: "spatial_xz", materialZones: new Dictionary<string, string>
            {
                ["portal"] = "Q460C", ["deck_walkway"] = "6082-T6"
            });
        Check(domain.SupportedBySwCompiler && domain.RequiresLiveSwReadback &&
              domain.WebTopology["root"] == "k_brace" && domain.MaterialZones.Count == 2 &&
              !domain.EngineeringRelease, "compiler domain");
        var denied = await service.AssessCadSupportAsync("X_BRACE", customAngleMode: true);
        Check(!denied.SupportedBySwCompiler && denied.Explanation.Contains("自定义倾角"), "angle guard");
        foreach (var topology in new[] { "pratt", "warren", "K_BRACE", "X_BRACE" })
        {
            var layout = new CrossSectionLayout(CrossSectionLayout.MeasuredAngle, topology, false);
            layout.Validate();
            Check(!layout.IsConcept && layout.NeedsL4 && (await layout.AssessAsync()).SupportedBySwCompiler,
                "locked topology " + topology);
        }
        Check(AppPaths.IsWorkPath(Path.GetTempPath()) && !AppPaths.IsWorkPath(@"C:\Temp\design") &&
              !AppPaths.IsWorkPath(Path.Combine(AppPaths.RepositoryRoot!, "初始模型", "x")) &&
              !AppPaths.IsWorkPath(@"E:\test\..\output") && !AppPaths.IsWorkPath(@"E:\folder:alternate") &&
              !AppPaths.IsWorkPath(@"E:\初始模型.\part") && !AppPaths.IsWorkPath(@"E:\"), "storage");
        var panel = await service.EvolutionPanelAsync();
        Check(panel.AcceptedCount > 0 && panel.RejectedCount == 0 &&
              panel.HeldoutMaeCurve.Length == panel.AcceptedCount &&
              panel.OverallStatus is "CALIBRATING" or "EVOLVED_IN_DOMAIN" or "ABSTAIN_OOD",
              "sealed event panel");
        Console.WriteLine($"PASS M4 domain, custom angle, storage, panel events={panel.AcceptedCount} {panel.OverallStatus}");
        if (!full) return;

        var root = Path.Combine(AppPaths.TempDirectory, "m4-check-" + Guid.NewGuid().ToString("N"));
        var request = new M4DesignRequest(31.6, 3)
        {
            Polyline = [[-7300, 0], [7300, 0], [11250, 2980], [15800, 3220], [15800, 3680],
                        [-15800, 3680], [-15800, 3220], [-11260, 3010]],
            Obstacles = [[[2850, -150], [3300, -150], [3300, -15], [2850, -15]]],
            BraceTopology = "X_BRACE", FramingMode = "haunched_root", PortalStays = "transverse_x"
        };
        var preview = await service.ParseDxfAsync(request, Path.Combine(root, "preview"));
        Check(preview.Envelope.GetProperty("schema").GetString() == "L4-ENVELOPE-1" &&
              preview.Envelope.GetProperty("obstacles").GetArrayLength() == 1 &&
              preview.Svg.Contains("<svg"), "envelope and SVG");
        var design = await service.DesignUniversalAsync(request with
            { Polyline = null, Obstacles = null, Envelope = preview.Envelope });
        Check(design.Ready && design.ReactionGate!.Values["rail_kn"] >= 6 &&
              design.ReactionGate.Values["seat_kn"] > 0 && design.SurrogateScreen!.BankSize > 0,
              "full signed verification and surrogate");
        var gate = design.ReactionGate!;
        Check(gate.Complete && gate.Cases.All(c => c.RailKn.Length == 3 && c.SeatKn.Length == 6),
              "full per-seat ledger");
        var damaged = gate.Cases.ToArray();
        damaged[^1] = damaged[^1] with { SeatKn = [0, .. damaged[^1].SeatKn.Skip(1)] };
        Check(!(design with { ReactionGate = gate with { Cases = damaged } }).Ready &&
              !(design with { GeometrySha256 = new string('0', 64) }).Ready, "tampered design refused");
        var shortLedger = gate with { Cases = gate.Cases[1..], States = gate.States - 1 };
        var missing = new Dictionary<string, bool>(design.Selected!.HardGates);
        missing.Remove("reactions_and_overturning");
        Check(!shortLedger.Complete && !(design with { Selected = design.Selected with { HardGates = missing } }).Ready,
              "incomplete support history or missing gate");
        var turn = await service.SteerAsync(design, "保持登车接口不变，RHS_50x80x4 断货，减重优先。");
        var selected = turn.Design;
        Check(selected.Ready && selected.SelectedDesignId != design.SelectedDesignId &&
              turn.SteeringDiffCard.ChangedZones.Contains("web_bracing"), "stockout re-ranking");
        var cad = await service.CadManifestAsync(selected, Path.Combine(root, "ir"));
        Check(cad.Summary.RequiresLiveSwReadback && cad.Summary.Instances > 0, "CAD IR only");
        var joints = await service.SubmodelExtractAsync(selected, Path.Combine(root, "joints"));
        Check(!joints.AnalysisRun && joints.Element == "SHELL181" &&
              joints.Joints.Any(j => j.GetProperty("joint_kind").GetString() == "dfm_bolted_splice_flange"),
              "joint extraction only");
        var bundle = await service.ExportDeliveryAsync(selected, Path.Combine(root, "delivery"));
        var replay = await service.VerifyReplayAsync(bundle.Paths["manifest_json"], selected.Provenance);
        Check(bundle.Replay.Verified && replay.Verified && replay.FilesValid == replay.FilesChecked &&
              replay.NonReleaseValid && replay.ProvenanceChainValid && replay.ManifestSealValid, "replay");
        await File.AppendAllTextAsync(bundle.Paths["bom_csv"], "\nchanged");
        var altered = await service.VerifyReplayAsync(bundle.Paths["manifest_json"], selected.Provenance);
        Check(!altered.Verified && altered.FilesValid < altered.FilesChecked, "tamper detection");
        await CheckLegacyRouteAsync(root);
        Console.WriteLine($"PASS M4 full bridge, states={design.ReactionGate!.States}, IR={cad.Summary.Instances}, " +
                          $"joints={joints.Joints.Length}, files={replay.FilesValid}, tamper rejected, engineering_release: false");
    }

    private static async Task CheckLegacyRouteAsync(string root)
    {
        // Use a frozen two-rail case outside the old APDL bay-count table.
        // A missing native script makes any fallback independently fail closed.
        const int bays = 99;
        var layout = new CrossSectionLayout(CrossSectionLayout.MeasuredAngle, "K_BRACE", false);
        var bridge = new BridgeCrossSectionInput("独立断面", 12555, 14000, 15500, 1205.769,
            WingRootThickMm: 650, WingTipThickMm: 450, RailGaugeMm: 10275,
            WalkwayToSoffitMm: 2000, RatedLoadKn: 15);
        var bytes = System.Text.Json.JsonSerializer.SerializeToUtf8Bytes(new
        {
            schema = 1, n1 = bays, n2 = bays, bridge, arm_angle_deg = layout.ArmAngleDeg,
            brace_topology = layout.BraceTopology, custom_angle_mode = false,
            engineering_release = false
        });
        var file = Path.Combine(root, Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)) + ".json");
        await File.WriteAllBytesAsync(file, bytes);
        const string key = "JC_PARAMETRIC_APDL_SCRIPT";
        var before = Environment.GetEnvironmentVariable(key);
        try
        {
            Environment.SetEnvironmentVariable(key, Path.Combine(root, "no-native-macro.py"));
            var result = await CrossSectionClosedLoopBridgeService.RunParametricApdlAsync(
                bays, bays, 70, 70, 5, 70, 70, 5, 5, 5, 15, designFile: file, layout: layout);
            if (result.Succeeded || result.EngineeringRelease || result.L4Design is not { Ready: true })
                throw new InvalidDataException("Independent L4 route or native evidence boundary failed.");
            var cad = await CrossSectionClosedLoopBridgeService.RunSolidWorksRebuildAsync(
                bays, bays, 70, 70, 5, 5, 5, designFile: file);
            if (cad.Succeeded || cad.EngineeringRelease || cad.L4Manifest is not { Summary.RequiresLiveSwReadback: true } ||
                cad.L4Design is not { Ready: true } ir || ir.PhysicsSha256 != result.L4Design.PhysicsSha256 ||
                ir.GeometrySha256 != result.L4Design.GeometrySha256 || ir.EvidenceSha256 != result.L4Design.EvidenceSha256 ||
                ir.StructuralGraphSha256 != result.L4Design.StructuralGraphSha256)
                throw new InvalidDataException("CAD IR and analysis did not agree on all four digests.");
            await File.AppendAllTextAsync(file, "\n");
            var refused = await CrossSectionClosedLoopBridgeService.RunSolidWorksRebuildAsync(
                bays, bays, 70, 70, 5, 5, 5, designFile: file);
            if (refused.L4Manifest is not null || !refused.ErrorMessage.Contains("摘要"))
                throw new InvalidDataException("Changed frozen file accepted.");
            Console.WriteLine("PASS M4 frozen K_BRACE route, native macros unavailable, matching CAD IR and all four digests, changed input blocked");
        }
        finally { Environment.SetEnvironmentVariable(key, before); }
    }
}
