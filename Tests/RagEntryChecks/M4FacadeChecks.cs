using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using LlmWpfPrototype.ViewModels;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Database;

internal static class M4FacadeChecks
{
    private static void Check(bool value, string label)
    {
        if (!value) throw new InvalidDataException("M4 bridge check failed: " + label);
    }

    internal static async Task RunAsync(bool full, bool offline = false)
    {
        var fixture = new M4OfflineFacade(Path.Combine(AppPaths.TempDirectory, Guid.NewGuid().ToString("N")));
        var previous = M4FacadeBridgeService.TestTransport.Value;
        try
        {
            M4FacadeBridgeService.TestTransport.Value = fixture.Send;
            CheckReceipts(fixture);
            await CheckConfirmationAsync(fixture);
            if (full || !offline)
                M4FacadeBridgeService.TestTransport.Value = previous;
            else
                Console.WriteLine("M4 offline transport: recorded panel and simulated CAD support responses (C# only)");
            await CheckBridgeAsync(full);
        }
        finally { M4FacadeBridgeService.TestTransport.Value = previous; }
    }

    private static void CheckLedger(M4UniversalDesign design)
    {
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
    }

    private static void CheckReceipts(M4OfflineFacade fixture)
    {
        var old = M4FacadeBridgeService.ReadReceipt<M4UniversalDesign>(M4OfflineFacade.Legacy("initial_design.json"));
        Check(old.Ready && !old.EngineeringRelease && old.SearchRounds is { Length: 0 } &&
              old.DualAssemblyPaths is null && old.PdfSectionDraft is null &&
              old.SteeringDiffCard?.AutoRedesignedOnSteer != true, "legacy receipt defaults");
        CheckLedger(old);
        var node = fixture.Design();
        node["steering_diff_card"]!["auto_redesigned_on_steer"] = true;
        node["future_field"] = 12.3456;
        var design = M4FacadeBridgeService.ReadReceipt<M4UniversalDesign>(node.ToJsonString());
        Check(design.Ready && !design.EngineeringRelease && design.Raw.GetProperty("future_field").GetDouble() == 12.3456 &&
              design.SteeringDiffCard is { AutoRedesignedOnSteer: true, EngineeringRelease: false } &&
              design.PdfSectionDraft is { ParseMode: "VECTOR_PDF", RailCount: 3, Obstacles.Length: 1, SoffitClearanceMm: 2020 } &&
              design.SearchRounds is { Length: 4 } rounds && rounds[0].RoundIndex == 1 &&
              rounds[0].BeforeMetrics is { BroadbandPeak: 7.125, StressMpa: 148.5, LambdaCr: 2.31, MassKg: 12580 } &&
              rounds[1].SurrogateAction == "SAFE_PRUNE" && rounds[2].SurrogateAction == "SAFE_PASS",
              "extended receipt, units and retained original JSON");
        CheckLedger(design);
        var paths = design.AssemblyEvidence!;
        Check(paths is { AddMate5Count: 36, PureSelfInterferenceMm3: 0, VehicleBridgeInterferenceMm3: 0.125 } &&
              paths.FixedPerDoc?.GetProperty("场景").GetInt32() == 2, "dual assembly readback values");
        static bool Valid(string? file, L4WorkbenchViewModel.Artifact kind) =>
            L4WorkbenchViewModel.ValidArtifactPath(file, kind);
        const L4WorkbenchViewModel.Artifact pure = L4WorkbenchViewModel.Artifact.Vehicle,
            scene = L4WorkbenchViewModel.Artifact.BridgeScene, gallery = L4WorkbenchViewModel.Artifact.Gallery;
        Check(Valid(paths.PureSldasm, pure) && Valid(paths.BridgeSceneSldasm, scene) && Valid(paths.InspectionHtml, gallery) &&
              !Valid(paths.PureSldasm, scene) && !Valid(paths.BridgeSceneSldasm, pure) &&
              !Valid(paths.PureSldasm + ".exe", pure) && !Valid(paths.InspectionHtml + ".lnk", gallery) &&
              !Valid("relative.SLDASM", pure) && !Valid(@"E:\初始模型\Vehicle.SLDASM", pure) &&
              !Valid(@"E:\exports\..\Vehicle.SLDASM", pure) && !Valid(null, gallery), "assembly file roles and work path guard");

        var receipt = M4OfflineFacade.Recorded("delivery/receipt.json");
        receipt["paths"] = new JsonObject(); // The historical absolute file paths belong to a separate checkout.
        var legacyBundle = M4FacadeBridgeService.ReadReceipt<M4DeliveryBundle>(receipt.ToJsonString());
        Check(legacyBundle.DualAssemblyPaths is null && legacyBundle.Replay.NonReleaseValid, "historical export");
        receipt["dual_assembly_paths"] = new JsonObject { ["pure_sldasm"] = paths.PureSldasm };
        receipt["fixed_per_doc"] = 1;
        receipt["add_mate5_count"] = 77;
        var bundle = M4FacadeBridgeService.ReadReceipt<M4DeliveryBundle>(receipt.ToJsonString());
        Check(bundle.AssemblyEvidence?.FixedPerDoc?.GetInt32() == 1 && bundle.AssemblyEvidence.AddMate5Count == 77 &&
              !bundle.EngineeringRelease, "top-level delivery diagnostics");
        var manifest = new JsonObject
        {
            ["summary"] = new JsonObject { ["engineering_release"] = false, ["requires_live_sw_readback"] = true },
            ["cad_support_domain"] = node["cad_support_domain"]!.DeepClone(),
            ["dual_assembly_paths"] = fixture.Assemblies.DeepClone(), ["engineering_release"] = false, ["paths"] = new JsonObject()
        };
        var cad = M4FacadeBridgeService.ReadReceipt<M4CadManifest>(manifest.ToJsonString());
        Check(cad.AssemblyEvidence?.BridgeSceneSldasm == paths.BridgeSceneSldasm && cad.Summary.RequiresLiveSwReadback,
            "CAD manifest native files and evidence boundary");
        node["dual_assembly_paths"] = node["search_rounds"] = node["pdf_section_draft"] = null;
        var optional = M4FacadeBridgeService.ReadReceipt<M4UniversalDesign>(node.ToJsonString());
        Check(optional.Ready && optional.AssemblyEvidence is null && optional.SearchRounds is null, "null extensions");
        foreach (var invalid in new[] { "{}", """{"engineering_release":true}""",
                     """{"engineering_release":false,"pdf_section_draft":{"engineering_release":true}}""",
                     """{"engineering_release":false,"dual_assembly_paths":{"engineering_release":true}}""",
                     """{"engineering_release":false,"search_rounds":[{"allow_live_solvers":true}]}""" })
        {
            try { M4FacadeBridgeService.ReadReceipt<M4SectionPreview>(invalid); }
            catch (InvalidDataException) { continue; }
            throw new InvalidDataException("Unsafe or unsigned receipt accepted.");
        }
        Console.WriteLine("PASS M4 C# legacy + extended JSON, reaction gates, rounds, CAD and delivery roles, nested non-release guard");
    }

    private static async Task CheckConfirmationAsync(M4OfflineFacade fixture)
    {
        var opened = new List<string>();
        var vm = new L4WorkbenchViewModel(opened.Add);
        Check(vm.SearchBudgets.SequenceEqual([6, 12, 24]) && vm.SearchBudget == 12, "budget selector");
        var service = new M4FacadeBridgeService();
        foreach (var raw in new[] { new M4DesignRequest(31.6, 3) { PdfPath = fixture.Vector },
                     new M4DesignRequest(31.6, 3) { DxfPath = fixture.Dxf },
                     new M4DesignRequest(31.6, 3) { RequiresConfirmation = true },
                     new M4DesignRequest(31.6, 3) { SearchBudget = 0 } })
        {
            try { await service.DesignUniversalAsync(raw); }
            catch (InvalidDataException) { continue; }
            throw new InvalidDataException("Unreviewed or invalid design request accepted.");
        }
        Check(fixture.Calls.Count == 0, "no transport call for rejected inputs");
        var manual = M4FacadeBridgeService.ReadReceipt<M4SectionPreview>(
            """{"engineering_release":false,"pdf_section_draft":{"requires_manual_polygon":true}}""");
        Check(manual.PdfSectionDraft?.RequiresManualPolygon == true, "manual polygon request");
        foreach (var raster in new[]
        {
            """{"engineering_release":false,"error_type":"RASTER_ONLY_MANUAL_REQUIRED","error":"no vectors"}""",
            """{"engineering_release":false,"error":{"code":"RASTER_ONLY_MANUAL_REQUIRED"}}""",
            """{"engineering_release":false,"pdf_section_draft":{"parse_mode":"RASTER_ONLY_MANUAL_REQUIRED"}}"""
        })
        {
            var blocked = M4FacadeBridgeService.ReadReceipt<M4SectionPreview>(raster, exitCode: 2);
            Check(blocked.PdfSectionDraft is { RequiresManualPolygon: true, ParseMode: M4SectionAdapter.RasterOnly } &&
                  blocked.Envelope.ValueKind != JsonValueKind.Object, "raster diagnostics cannot produce a sealed section");
        }
        await vm.ImportSectionFileAsync(fixture.Raster);
        await vm.DesignCommand.ExecuteAsync();
        await vm.ConfirmSectionCommand.ExecuteAsync();
        await vm.PreviewCommand.ExecuteAsync();
        Check(!vm.CanConfirmSection && vm.CanEnterManually && vm.ConfirmationNote.Contains("扫描图") &&
              vm.ParseMode == "RASTER_ONLY_MANUAL_REQUIRED" && fixture.Searches == 0 && !vm.HasDesign,
              "raster error never auto-searches");
        vm.ManualSectionCommand.Execute(null);
        Check(!vm.CanConfirmSection && vm.Polyline.Length == 0, "manual mode begins without guessed contours");
        await vm.ImportSectionFileAsync(fixture.Vector);
        await vm.DesignCommand.ExecuteAsync();
        Check(vm.HasPreview && vm.CanConfirmSection && !vm.DesignCommand.CanExecute(null) &&
              fixture.Searches == 0 && vm.ObstacleCountText.Contains("1 处") &&
              vm.SoffitClearance == "2020" && vm.Rails == 3 && vm.ParseMode == "VECTOR_PDF",
              "vector draft awaits manual approval");
        Check(fixture.Calls.Last() is ("parse-pdf", var pdf) && pdf.GetProperty("pdf_path").GetString() == fixture.Vector &&
              !pdf.GetProperty("engineering_release").GetBoolean() && !pdf.TryGetProperty("dxf_path", out _), "PDF path and command");
        foreach (var bad in new[] { "14.99", "50.01", "NaN", "Infinity" })
        {
            vm.Span = bad;
            Check(!vm.CanConfirmSection, "span range");
        }
        vm.Span = "31.6";
        vm.Rails = 4;
        Check(!vm.CanConfirmSection, "four rails require four seats");
        vm.RailSeats = "[-6100,-2250,2250,6100]";
        Check(vm.CanConfirmSection, "four rails");
        vm.Rails = 2;
        vm.RailSeats = "[0,0]";
        Check(!vm.CanConfirmSection, "duplicate seats");
        vm.RailSeats = "[-6000,6000]";
        Check(vm.CanConfirmSection, "two rails");
        // The recorded engineering ledger is a three-rail example.
        vm.Rails = 3;
        vm.RailSeats = "[-6000,0,6000]";
        vm.SoffitClearance = "-1";
        Check(!vm.CanConfirmSection, "invalid clearance");
        vm.SoffitClearance = "2040";
        vm.Obstacles = "[[[1,2],[2,3]]]";
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.CanConfirmSection && fixture.Searches == 0, "invalid obstacle polygon");
        vm.Obstacles = "[]";
        vm.SearchBudget = 24;
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(fixture.Searches == 1 && vm.HasDesign && vm.CanExport && !vm.ShowRedesignBadge &&
              vm.SearchTimeline.Count == 4 && vm.SearchTimeline[0].Broadband == "7.125 → 5.64" &&
              vm.SearchTimeline[1].Mass == "12640 → —" && vm.SearchTimeline[3].Regime == "应力屈曲",
              "confirmed vector dispatch and trace: " + vm.Status);
        var parse = fixture.Calls[^2];
        var sent = fixture.Calls[^1].Request;
        Check(parse.Command == "parse-dxf" && parse.Request.GetProperty("polyline").GetArrayLength() == 8 &&
              !parse.Request.TryGetProperty("search_budget", out _) && !parse.Request.TryGetProperty("pdf_path", out _) &&
              sent.GetProperty("envelope").GetProperty("rail_seats_mm").GetArrayLength() == 3 &&
              sent.GetProperty("envelope").GetProperty("rail_seats_mm")[0].GetDouble() == -6000 &&
              sent.GetProperty("envelope").GetProperty("obstacles").GetArrayLength() == 0 &&
              sent.GetProperty("soffit_clearance_mm").GetDouble() == 2040 && sent.GetProperty("search_budget").GetInt32() == 24 &&
              !sent.TryGetProperty("polyline", out _) && !sent.TryGetProperty("pdf_path", out _) &&
              !sent.GetProperty("engineering_release").GetBoolean(), "reviewed values reach design without rereading PDF");
        Check(vm.AssemblyFiles.Count == 3 && vm.AssemblyFiles.All(link => link.OpenCommand.CanExecute(null)) &&
              vm.HasAssemblyPaths && vm.InterferenceReadings is [{ Alert: false }, { Alert: true, Volume: "0.125 mm³" }] &&
              vm.AssemblyFiles[0].FileLabel == "Vehicle.SLDASM" &&
              vm.AssemblyFiles[0].DisplayPath == ResearchScope.NeutralText(fixture.Assemblies["pure_sldasm"]!.ToString()),
              "artifact buttons, full paths and independent volume alerts");
        var oldLink = vm.AssemblyFiles[0];
        foreach (var link in vm.AssemblyFiles) link.OpenCommand.Execute(null);
        Check(opened.SequenceEqual(new[] { "pure_sldasm", "bridge_scene_sldasm", "inspection_html" }
            .Select(name => fixture.Assemblies[name]!.GetValue<string>())), "one click dispatches exactly the three intended files");
        vm.Instruction = "保持接口锁定，优先降低质量";
        await vm.SteeringCommand.ExecuteAsync();
        Check(vm.ShowRedesignBadge && vm.DiffText.Contains("RHS_50x80x5") && !oldLink.OpenCommand.CanExecute(null),
              "steering response card, automatic synthesis badge and stale links");
        oldLink.OpenCommand.Execute(null);
        Check(opened.Count == 3, "obsolete link did not dispatch");
        fixture.Redesign = false;
        await vm.SteeringCommand.ExecuteAsync();
        Check(!vm.ShowRedesignBadge, "mere re-ranking must clear the redesign badge");
        await vm.CadCommand.ExecuteAsync();
        Check(vm.CadNote.Length > 0 && vm.AssemblyFiles[0].FileLabel.StartsWith("文件未就绪", StringComparison.Ordinal) &&
            vm.AssemblyFiles.All(link => !link.OpenCommand.CanExecute(null)),
            "partial CAD manifest supersedes prior links without claiming missing files");
        await vm.ExportCommand.ExecuteAsync();
        Check(vm.HasBundle && vm.AssemblyFiles.All(link => link.OpenCommand.CanExecute(null)) &&
            vm.AssemblyNote.Contains("36"), "delivery receipt updates all assembly buttons");
        var visible = string.Join("\n", vm.AssemblyFiles.Select(a => a.Title + a.Description + a.DisplayPath)
            .Concat(vm.SearchTimeline.Select(s => s.ToString())).Append(vm.AssemblyNote).Append(vm.DiffText).Append(vm.ResultText));
        Check(ResearchScope.NeutralText(visible) == visible && ResearchScope.Notice.Contains("engineering_release: false"),
            "neutral presentation, false engineering release");
        vm.Span = "30";
        Check(!vm.HasDesign && !vm.CanExport && !vm.CanSteer && vm.SearchTimeline.Count == 0 &&
              !vm.ShowRedesignBadge && vm.AssemblyFiles.All(x => !x.OpenCommand.CanExecute(null)),
              "editing revokes old results and delivery");
        var before = fixture.Searches;
        fixture.ChangeSeats = true;
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.HasDesign && fixture.Searches == before && vm.Status.Contains("重新确认"), "changed seal requires a new click");
        fixture.ChangeSeats = false;
        fixture.ChangeClearance = true;
        vm.SoffitClearance = "2200";
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.HasDesign && fixture.Searches == before && vm.Status.Contains("重新确认"), "changed clearance requires confirmation");
        fixture.ChangeClearance = false;
        fixture.WrongResultEnvelope = true;
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.HasDesign && !vm.CanExport && fixture.Searches == before + 1 && vm.Status.Contains("不一致"),
            "stale result must not unlock CAD or delivery");
        fixture.WrongResultEnvelope = false;
        before = fixture.Searches;
        vm.Span = "31.6";
        await vm.ImportSectionFileAsync(fixture.Dxf);
        await vm.DesignCommand.ExecuteAsync();
        Check(fixture.Searches == before && vm.CanConfirmSection && vm.ClearanceLabel.Contains("下限"), "legacy DXF gate: " + vm.Status);
        fixture.LegacyOnly = true;
        vm.SearchBudget = 6;
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(vm.CanExport && vm.SearchTimeline.Count == 0 && vm.SearchSummary.Contains("旧版") &&
              vm.AssemblyFiles.All(x => !x.OpenCommand.CanExecute(null)) &&
              fixture.Calls[^2].Request.GetProperty("search_budget").GetInt32() == 6 &&
              !fixture.Calls[^1].Request.TryGetProperty("search_budget", out _), "explicit legacy budget rejection");
        fixture.LegacyOnly = false;
        var prior = fixture.Searches;
        var fromCanvas = new M4DesignRequest(31.6, 3)
        {
            Polyline = [[-11000, 0], [11000, 0], [7200, 3000]], RailSeatsMm = [-6200, 0, 6200],
            SoffitClearanceMm = 2020, RequiresConfirmation = true
        };
        await vm.FromCanvasAsync(fromCanvas, compileCad: true, calculate: true);
        Check(vm.CanConfirmSection && !vm.HasDesign && fixture.Searches == prior,
            "canvas analysis and CAD cannot bypass review");
        var csv = Path.ChangeExtension(fixture.Vector, ".csv");
        await File.WriteAllTextAsync(csv, "x_mm,y_mm\n-10000,0\n10000,0\n0,2500");
        await vm.ImportSectionFileAsync(csv);
        Check(vm.ParseMode.Contains("CSV") && vm.Polyline.Contains("2500") && !vm.CanConfirmSection, "CSV requires missing data");
        var json = Path.ChangeExtension(fixture.Vector, ".json");
        var incomplete = fixture.VectorDraft();
        incomplete["obstacle_count"] = 2;
        var vertices = incomplete["obstacles"]![0]!.DeepClone();
        incomplete["obstacles"] = new JsonArray(new JsonObject { ["vertices_mm"] = vertices });
        var wrapped = new JsonObject { ["pdf_section_draft"] = incomplete, ["engineering_release"] = false };
        var labeled = M4FacadeBridgeService.ReadReceipt<M4SectionPreview>(wrapped.ToJsonString());
        Check(labeled.PdfSectionDraft?.Obstacles is [{ Length: 4 }], "labeled obstacle polygon");
        await File.WriteAllTextAsync(json, wrapped.ToJsonString());
        var priorCalls = fixture.Calls.Count;
        await vm.ImportSectionFileAsync(json);
        await vm.PreviewCommand.ExecuteAsync();
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.CanConfirmSection && vm.Obstacles.Contains("2850") && vm.ObstacleCountText.Contains("识别 2 处") &&
            fixture.Calls.Count == priorCalls, "incomplete obstacle set is retained and blocks preview and search");
        await File.WriteAllTextAsync(json, fixture.VectorDraft().ToJsonString());
        await vm.ImportSectionFileAsync(json);
        Check(vm.CanConfirmSection && !vm.HasDesign && fixture.Searches == prior, "JSON never imports prior approval");
        Console.WriteLine("PASS M4 C# PDF/DXF/CSV/JSON review gate, raster/manual refusal, edited geometry, budgets, steering and neutral artifact controls");
    }

    private static async Task CheckBridgeAsync(bool full)
    {
        var databaseRoot = Path.Combine(AppPaths.TempDirectory, "m4-db-" + Guid.NewGuid().ToString("N"));
        var dbPath = Path.Combine(databaseRoot, "research.sqlite");
        var db = new EngineeringDatabaseService(dbPath, autoSeedOnInit: false);
        db.UpsertDesignCase(new DesignCaseRecord
        {
            CaseCode = "OLD", Title = "历史设计", WordReportPath = Path.Combine(AppPaths.RepositoryRoot!, "docs", "demo.docx")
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
              ResearchScope.NeutralText(caseExport) == caseExport && caseExport.Contains("legacy_archive_flag")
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
        Check(AppPaths.IsWorkPath(Path.GetTempPath()) && !AppPaths.IsWorkPath(Environment.SystemDirectory) &&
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
              preview.Svg?.Contains("<svg") == true, "envelope and SVG");
        var design = await service.DesignUniversalAsync(request with
            { Polyline = null, Obstacles = null, Envelope = preview.Envelope });
        Check(design.Ready && design.ReactionGate!.Values["rail_kn"] >= 6 &&
              design.ReactionGate.Values["seat_kn"] > 0 && design.SurrogateScreen!.BankSize > 0,
              "full signed verification and surrogate");
        CheckLedger(design);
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
