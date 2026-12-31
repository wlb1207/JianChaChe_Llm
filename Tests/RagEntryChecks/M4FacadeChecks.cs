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
            await CheckSamplesAndHistoryAsync(fixture);
            await CheckClauseWarningsAsync(fixture);
            await CheckNativeServiceAsync(fixture);
            await CheckNativeWorkbenchAsync(fixture);
            if (full || !offline)
                M4FacadeBridgeService.TestTransport.Value = previous;
            else
                Console.WriteLine("M4 offline transport: recorded panel and simulated CAD support responses (C# only)");
            await CheckBridgeAsync(full);
        }
        finally { M4FacadeBridgeService.TestTransport.Value = previous; }
    }

    internal static async Task RunStage29Async()
    {
        var fixture = new M4OfflineFacade(Path.Combine(AppPaths.TempDirectory, "v4-" + Guid.NewGuid().ToString("N")[..8]));
        var previous = M4FacadeBridgeService.TestTransport.Value;
        try
        {
            M4FacadeBridgeService.TestTransport.Value = fixture.Send;
            await CheckNormsAsync(fixture);
            await CheckProductionAsync(fixture);
            Check(fixture.Calls.All(c => c.Command is "adjudicate-norms" or "parse-dxf" or "design-universal" or "export-delivery"),
                "Stage 29 unexpected command");
        }
        finally { M4FacadeBridgeService.TestTransport.Value = previous; }
    }

    private static async Task CheckNormsAsync(M4OfflineFacade fixture)
    {
        var service = new M4FacadeBridgeService();
        var request = new M4NormAdjudicationRequest(35.4, 3) { Query = "护栏高度 防脱轨 静载" };
        var normal = await service.AdjudicateNormsAsync(request);
        var sent = fixture.Calls.Single();
        Check(sent.Command == "adjudicate-norms" && sent.Request.EnumerateObject().Select(p => p.Name).ToHashSet().SetEquals(
            ["span_m", "rail_count", "work_wind_m_s", "park_wind_m_s", "corrosion_env", "headroom_mm",
             "owner_overrides", "query", "engineering_release"]) &&
             !sent.Request.GetProperty("engineering_release").GetBoolean() &&
             sent.Request.GetProperty("query").GetString() == request.Query, "Stage 29 snake_case request");
        Check(normal is { Schema: "V4-NORM-CONTRACT-1", Status: "PASS", EngineeringRelease: false, StandardPacks.Length: 18,
                Conflicts.Length: 0, Waivers.Length: 0, ContractSha256.Length: 64 } &&
            normal.StandardPacks.Take(9).Sum(p => p.RuleCount) == 54 &&
            normal.StandardPacks.Skip(9).Sum(p => p.RuleCount) == 28 &&
            normal.StandardPacks.Count(p => p.Status == "TRANSITION_SUPERSEDED_2027_01_01") == 3 &&
            normal.StandardPacks.Any(p => p.PackId == "GB_T_DRAWING_SPEC" && p.Status == "BASELINE_COMPOSITE") &&
            normal.StandardPacks.Any(p => p.PackId == "V4_FASTENERS_GB_T_1231_3632_3098" && p.Code.Contains("1231—2024")) &&
            normal.ProvenanceTiers["VERIFIED_FROM_LOCAL_PDF"] == 9 && normal.ProvenanceTiers["VERIFIED_PUBLIC_CATALOG"] == 9 &&
            normal.GoverningLimits["headroom_max_mm"].GoverningValue == 2200 &&
            normal.ClauseTraceability.Any(t => t.RuleId == "JT1430-05") &&
            normal.RagHits.Any(h => h.RuleId == "JT1430-06" && h.Score > 0 && h.Snippet.Contains("静载")) &&
            normal.Raw.GetProperty("contract_sha256").GetString() == normal.ContractSha256, "Stage 29 baseline packs and trace");
        var stronger = request with
        {
            CorrosionEnv = "industrial", WorkWindMS = 14.5, ParkWindMS = 33, HeadroomMm = 2150,
            OwnerOverrides = new Dictionary<string, double> { ["guard_height_mm"] = 1300, ["static_test_factor"] = 1.6 }
        };
        var tightened = await service.AdjudicateNormsAsync(stronger);
        Check(tightened.Status == "PASS" && tightened.StandardPacks.Length == 18 && tightened.ContractSha256 != normal.ContractSha256 &&
            tightened.Request is { WorkWindMS: 14.5, ParkWindMS: 33, HeadroomMm: 2150, CorrosionEnv: "industrial" } &&
            tightened.GoverningLimits["guard_height_mm"] is { GoverningValue.Number: 1300, GoverningTier: "owner_contract", OverriddenClauses.Length: 1 } &&
            tightened.GoverningLimits["static_load_factor"].GoverningValue == 1.6, "Stage 29 owner tightening");
        foreach (var (key, floor, requested) in new[] { ("guard_height_mm", 1200d, 1199d), ("static_load_factor", 1.5, 1.49) })
        {
            var blocked = await service.AdjudicateNormsAsync(request with
                { OwnerOverrides = new Dictionary<string, double> { [key] = requested } });
            Check(blocked.Status == "CONFLICT_BLOCKED" && blocked.Conflicts is [{ Code: "CONFLICT_ILLEGAL_RELAXATION" } conflict] &&
                conflict.Key == key && conflict.GoverningValue == floor && conflict.RequestedValue == requested &&
                conflict.GoverningTier == "national_standard" && blocked.GoverningLimits[key].GoverningValue == floor &&
                !blocked.EngineeringRelease, "Stage 29 illegal relaxation " + key);
            Check(M4FacadeBridgeService.ReadReceipt<M4NormContractResponse>(blocked.Raw.GetRawText(), 1).Status == "CONFLICT_BLOCKED",
                "Stage 29 completed negative receipt");
        }
        var safety = await service.AdjudicateNormsAsync(request with { OwnerOverrides = new() { ["no_residual_deformation"] = false } });
        Check(safety.Status == "CONFLICT_BLOCKED" && safety.Conflicts is [{ RequestedValue.Flag: false, GoverningValue.Flag: true }] &&
            safety.GoverningLimits["no_residual_deformation"].GoverningValue.Flag == true, "Stage 29 required safety flags");
        var unwaived = await service.AdjudicateNormsAsync(request with { HeadroomMm = 2250 });
        Check(unwaived.Status == "CONFLICT_BLOCKED" && unwaived.Waivers.Length == 0, "Stage 29 no implicit headroom waiver");
        var none = await service.AdjudicateNormsAsync(request with { Query = "未收录的关键字" });
        Check(none.RagHits.Length == 0 && none.Status == "PASS", "Stage 29 no invented search hits");
        var calls = fixture.Calls.Count;
        await RefusesAsync<OperationCanceledException>(() => service.AdjudicateNormsAsync(request, new CancellationToken(true)), "cancelled");
        await RefusesAsync<InvalidDataException>(() => service.AdjudicateNormsAsync(request with { WorkWindMS = double.NaN }), "wind");
        await RefusesAsync<InvalidDataException>(() => service.AdjudicateNormsAsync(request with { CorrosionEnv = "unknown" }), "environment");
        await RefusesAsync<InvalidDataException>(() => service.AdjudicateNormsAsync(request with
            { OwnerOverrides = new() { ["static_test_factor"] = 1.6, ["static_load_factor"] = 1.7 } }), "duplicate aliases");
        Check(fixture.Calls.Count == calls, "Stage 29 invalid input reached transport");

        foreach (var (label, profile) in new[] { ("C2", "inland"), ("C3", "inland"), ("C4", "industrial"),
                     ("C5", "coastal"), ("CX", "coastal") })
        {
            // The ISO-aware facade canonicalizes the environment but retains the exact class.
            fixture.EditResponse = (_, n) =>
            {
                n["request"]!["corrosion_env"] = profile;
                n["request"]!["iso_class"] = label;
            };
            var iso = await service.AdjudicateNormsAsync(request with { CorrosionEnv = label });
            Check(fixture.Calls.Last().Request.GetProperty("corrosion_env").GetString() == label &&
                  iso.Request.CorrosionEnv == profile && iso.Request.IsoClass == label, "ISO echo " + label);
        }
        fixture.EditResponse = (_, n) =>
        {
            n["request"]!["corrosion_env"] = "inland";
            n["request"]!["iso_class"] = "C2";
        };
        await RefusesAsync<InvalidDataException>(() => service.AdjudicateNormsAsync(request with { CorrosionEnv = "C3" }),
            "different ISO class in same profile");
        fixture.EditResponse = null;

        void Reject(Action<JsonObject> corrupt, string label, int exit = 0)
        {
            var node = JsonNode.Parse(normal.Raw.GetRawText())!.AsObject();
            corrupt(node);
            try { M4FacadeBridgeService.ReadReceipt<M4NormContractResponse>(node.ToJsonString(), exit); }
            catch (Exception ex) when (ex is InvalidDataException or JsonException) { return; }
            throw new InvalidOperationException("Accepted invalid contract " + label);
        }
        Reject(n => n.Remove("engineering_release"), "missing release");
        Reject(n => n["engineering_release"] = 1, "non-boolean release");
        Reject(n => n["request"]!["engineering_release"] = "false", "nested release");
        Reject(n => n["schema"] = "other", "schema");
        Reject(n => n["request"]!.AsObject().Remove("headroom_mm"), "missing echo field");
        Reject(n => n["request"]!["iso_class"] = "CX", "contradictory ISO profile");
        Reject(n => n["governing_limits"]!["guard_height_mm"]!["governing_value"] = "1200", "untyped value");
        Reject(n => n["rag_hits"]![0]!["clause_ref"] = "", "unattributed hit");
        Reject(n => n["standard_packs"]!.AsArray().RemoveAt(0), "17 packs");
        Reject(n => n["standard_packs"]![0]!["pack_id"] = n["standard_packs"]![1]!["pack_id"]!.ToString(), "duplicate pack");
        Reject(n => n["standard_packs"]![0]!["layer"] = "v4_incremental", "layer");
        Reject(n => n["provenance_tiers"]!["VERIFIED_PUBLIC_CATALOG"] = 8, "provenance");
        Reject(n => n["contract_sha256"] = new string('z', 64), "digest");
        Reject(n => n["status"] = "CONFLICT_BLOCKED", "status");
        Reject(n => n["waivers"]!.AsArray().Add("pending"), "silent waiver");
        Reject(_ => { }, "failed process claiming pass", 1);
        fixture.EditResponse = (_, n) => n["request"]!["work_wind_m_s"] = 0;
        await RefusesAsync<InvalidDataException>(() => service.AdjudicateNormsAsync(request), "mismatched receipt");
        fixture.EditResponse = null;
        Console.WriteLine("Stage 29.1–2 PASS 18 packs (9+9), tightening, both illegal relaxations, non-release and stale receipt guards");
    }


    private static async Task CheckProductionAsync(M4OfflineFacade fixture)
    {
        var opened = new List<string>();
        var vm = new L4WorkbenchViewModel(opened.Add);
        await vm.DesignCommand.ExecuteAsync();
        Check(vm.CanExport && vm.FactoryReadings.All(x => x.Passed is null) &&
            vm.DeliveryFiles.All(x => !x.OpenCommand.CanExecute(null)), "Stage 29 pending cards " + vm.Status);
        vm.OwnerOverridesText = """{"guard_height_mm":1300,"static_test_factor":1.6}""";
        Check(!vm.CanExport, "Stage 29 stale export before adjudication");
        await vm.AdjudicateNormsCommand.ExecuteAsync();
        Check(vm.CanExport && vm.NormReview.Limits.Any(x => x.Key == "guard_height_mm" && x.Value.Contains("1300")),
            "Stage 29 custom JSON " + vm.Status);
        vm.GuardHeightMm = "1199";
        var count = fixture.Calls.Count;
        await vm.AdjudicateNormsCommand.ExecuteAsync();
        Check(fixture.Calls.Count == count && !vm.CanExport && vm.NormContract is null, "Stage 29 duplicate override");
        vm.OwnerOverridesText = "";
        vm.GuardHeightMm = "false";
        await vm.AdjudicateNormsCommand.ExecuteAsync();
        Check(fixture.Calls.Count == count && !vm.CanExport, "Stage 29 guard input must be numeric");
        vm.GuardHeightMm = "1199";
        vm.OwnerOverridesText = "static_test_factor=1.49";
        vm.HeadroomMm = "2250";
        fixture.HistoricalHeadroomWaiver = true;
        await vm.AdjudicateNormsCommand.ExecuteAsync();
        await vm.ExportCommand.ExecuteAsync();
        Check(vm.NormContract is { Status: "CONFLICT_BLOCKED", Conflicts.Length: 2, Waivers.Length: 1 } &&
            vm.NormReview.HasConflicts && vm.NormReview.HasWaivers && !vm.CanExport &&
            !vm.BuildSwDualCommand.CanExecute(null) && !vm.RunSubmodelCommand.CanExecute(null) &&
            fixture.Calls.Count == count + 1, "Stage 29 conflict takes priority and blocks handoff");
        vm.GuardHeightMm = "";
        vm.OwnerOverridesText = "";
        await vm.AdjudicateNormsCommand.ExecuteAsync();
        Check(vm.NormContract?.Status == "WAIVER_REQUIRED" && vm.NormReview.HasWaivers &&
            !vm.NormReview.HasConflicts && !vm.CanExport, "Stage 29 waiver gate");
        fixture.HistoricalHeadroomWaiver = false;
        vm.HeadroomMm = "2180";
        vm.OwnerOverridesText = "guard_height_mm=1300\nno_residual_deformation=true";
        await vm.AdjudicateNormsCommand.ExecuteAsync();
        await vm.ExportCommand.ExecuteAsync();
        Check(vm.HasBundle && vm.FactoryChecks is { Schema: "V4-FACTORY-CHECKS-1", EngineeringRelease: false, OverallPass: true,
                Dynamic125x: { Factor: 1.25, Utilization: 0.7 }, Static15x: { Factor: 1.5, HoldMinutes: 15, NoResidualDeformation: true },
                BoltGroupGb50017: { BoltSpec: "M20 10.9S", PretensionKn: 155, SpacingOk: true }, WeldGb50661.EffectiveThroatMm: 4.2,
                HangerInterfaceEnvelope.PulloutSafetyFactor: 2.4 } &&
            vm.FactoryReadings.Count == 5 && vm.FactoryReadings.All(x => x.Passed == true) &&
            vm.ManufacturingPack is { Schema: "V4-MFG-PACK-1", EngineeringRelease: false, PackSha256.Length: 64,
                PlatesFabDxfFiles.Length: 5, FileSha256.Count: 7, SafetyModulesSummary.DriveMotorMounts.Count: 3 } &&
            vm.SafetyModules.Count == 4 && vm.SafetyModules[2].Clause.Contains("IP65"), "Stage 29 typed delivery " + vm.Status);
        var export = fixture.Calls.Last().Request.GetProperty("norm_contract");
        Check(export.GetProperty("request").GetProperty("owner_overrides").GetProperty("guard_height_mm").GetDouble() == 1300 &&
              export.GetProperty("contract_sha256").GetString() == vm.NormContract?.ContractSha256 &&
              vm.FactoryChecks?.ContractSha256 == vm.NormContract?.ContractSha256 &&
              vm.FactoryReadings[1].Metric.Contains("待卸载实测"), "Stage 29 export preserves adjudicated terms and evidence boundary");
        var links = vm.DeliveryFiles;
        Check(links.Count == 4 && links.All(l => l.OpenCommand.CanExecute(null)), "Stage 29 file readiness");
        foreach (var link in links) link.OpenCommand.Execute(null);
        var pack = vm.ManufacturingPack!;
        var manufacturing = Path.Combine(vm.BundleFolder, "manufacturing");
        Check(opened.SequenceEqual([Path.Combine(manufacturing, pack.CutListCsv), Path.Combine(manufacturing, pack.PurchasedBomCsv),
                  Path.Combine(manufacturing, pack.PlatesFabDir),
                  Path.Combine(vm.BundleFolder, "calculation.docx")]) &&
              L4WorkbenchViewModel.ResolveDeliveryPath(vm.BundleFolder, opened[1], "purchased_bom.csv") == opened[1] &&
              L4WorkbenchViewModel.ResolveDeliveryPath(vm.BundleFolder, @"manufacturing\cut_list.csv", "cut_list.csv") == opened[0],
              "Stage 29 opens only local manufacturing roles via the injected opener");
        foreach (var path in new[] { @"..\manufacturing\cut_list.csv", opened[1], opened[3] + ":fork",
                     @"\\server\share\cut_list.csv", "cut_list.csv.lnk", "missing.csv", @"C:\cut_list.csv", @"E:\初始模型\cut_list.csv" })
            Check(L4WorkbenchViewModel.ResolveDeliveryPath(vm.BundleFolder, path, "cut_list.csv") is null, "unsafe artifact");
        var other = Path.Combine(AppPaths.TempDirectory, "outside-" + Guid.NewGuid().ToString("N")[..8]);
        Directory.CreateDirectory(other);
        var outside = Path.Combine(other, "cut_list.csv");
        File.WriteAllText(outside, "offline");
        Check(L4WorkbenchViewModel.ResolveDeliveryPath(vm.BundleFolder, outside, "cut_list.csv") is null,
            "Stage 29 file exists outside current delivery");
        var empty = Directory.CreateDirectory(Path.Combine(vm.BundleFolder, "empty", "plates_fab")).FullName;
        File.WriteAllText(Path.Combine(empty, "drawing.dxf.lnk"), "offline");
        Check(L4WorkbenchViewModel.ResolveDeliveryPath(vm.BundleFolder, empty, "plates_fab") is null,
            "Stage 29 DXF folder without a real drawing");
        File.Delete(opened[0]);
        links[0].OpenCommand.Execute(null);
        Check(!links[0].OpenCommand.CanExecute(null) && opened.Count == 4, "Stage 29 vanished file");
        vm.HeadroomMm = "2150";
        links[1].OpenCommand.Execute(null);
        Check(!vm.HasBundle && !vm.CanExport && opened.Count == 4 && links.All(l => !l.OpenCommand.CanExecute(null)),
            "Stage 29 old commands revoked");
        await vm.AdjudicateNormsCommand.ExecuteAsync();
        fixture.EditResponse = (command, n) =>
        {
            if (command != "export-delivery") return;
            n["manufacturing_pack"]!["cut_list_csv"] = outside;
            n["factory_checks"]!["static_1_5x"]!["no_residual_deformation"] = false;
            n["factory_checks"]!["bolt_group_gb50017"]!["spacing_ok"] = false;
        };
        await vm.ExportCommand.ExecuteAsync();
        Check(vm.HasBundle && !vm.DeliveryFiles[0].OpenCommand.CanExecute(null) &&
              vm.FactoryReadings.Count(x => x.Passed == false) == 2 && vm.FactoryVerdict.Contains("未通过"),
              "Stage 29 false aggregate and escaped path");
        fixture.EditResponse = (_, n) =>
        {
            n["factory_checks"]!["static_1_5x"]!["utilization"] = null;
            n["factory_checks"]!["bolt_group_gb50017"]!["bearing_util"] = null;
            n["manufacturing_pack"] = JsonNode.Parse("""
                {"schema":"V4-MFG-PACK-1","status":"NOT_PROVIDED","safety_modules_summary":{},"engineering_release":false}
                """);
        };
        await vm.ExportCommand.ExecuteAsync();
        Check(vm.HasBundle && vm.ManufacturingPack is null && vm.FactoryReadings.Count(r => r.Badge == "资料不足") == 2 &&
            vm.FactoryVerdict.Contains("资料不足") && vm.SafetyModules.All(s => !s.HasData) &&
            vm.DeliveryFiles.Count(l => l.OpenCommand.CanExecute(null)) == 1, "Stage 29 incomplete data cannot turn green");
        fixture.EditResponse = (_, n) => n["factory_checks"]!["contract_sha256"] = new string('a', 64);
        await vm.ExportCommand.ExecuteAsync();
        Check(!vm.HasBundle, "Stage 29 mismatch between checks and adjudication");
        fixture.EditResponse = (_, n) =>
        {
            n["norm_contract"]!["contract_sha256"] = new string('a', 64);
            n["factory_checks"]!["contract_sha256"] = new string('a', 64);
        };
        await vm.ExportCommand.ExecuteAsync();
        Check(!vm.HasBundle, "Stage 29 silently substituted contract");
        fixture.EditResponse = (_, n) => n["norm_contract"]!["request"]!["owner_overrides"]!["guard_height_mm"] = 1200;
        await vm.ExportCommand.ExecuteAsync();
        Check(!vm.HasBundle, "Stage 29 altered contract under unchanged digest");
        fixture.EditResponse = (_, n) => n["factory_checks"]!["dynamic_1_25x"]!["utilization"] = JsonNode.Parse("1e999");
        await vm.ExportCommand.ExecuteAsync();
        Check(!vm.HasBundle, "Stage 29 non-finite utilization");
        fixture.EditResponse = (_, n) => n["manufacturing_pack"]!["safety_modules_summary"]!["anti_derail_hooks"]!["count"] = -1;
        await vm.ExportCommand.ExecuteAsync();
        Check(!vm.HasBundle, "Stage 29 invalid safety module quantity");
        foreach (var key in new[] { "norm_contract", "factory_checks", "manufacturing_pack" })
        {
            fixture.EditResponse = (_, n) => n[key]!.AsObject().Remove("engineering_release");
            await vm.ExportCommand.ExecuteAsync();
            Check(!vm.HasBundle && vm.DeliveryFiles.All(l => !l.OpenCommand.CanExecute(null)), "missing release " + key);
        }
        fixture.EditResponse = null;
        fixture.LegacyOnly = true;
        await vm.ExportCommand.ExecuteAsync();
        Check(!vm.HasBundle && vm.DeliveryFiles.All(l => !l.OpenCommand.CanExecute(null)),
            "Stage 29 cannot drop adjudicated terms on legacy export");
        vm.Rails = 4;
        Check(!vm.HasBundle && vm.NormContract is null && !vm.HasDesign, "Stage 29 stale rail count");
        fixture.LegacyOnly = false;
        vm = new L4WorkbenchViewModel(opened.Add);
        await vm.DesignCommand.ExecuteAsync();
        fixture.LegacyOnly = true;
        await vm.ExportCommand.ExecuteAsync();
        Check(vm.HasBundle && vm.FactoryChecks is null && vm.ManufacturingPack is null &&
              vm.FactoryReadings.All(x => x.Passed is null) && vm.DeliveryFiles.All(l => !l.OpenCommand.CanExecute(null)),
              "Stage 29 legacy export without V4 fields " + vm.Status);
        fixture.LegacyOnly = false;
        var implicitBlock = await new M4FacadeBridgeService().AdjudicateNormsAsync(
            new M4NormAdjudicationRequest(double.Parse(vm.Span, System.Globalization.CultureInfo.InvariantCulture), vm.Rails)
                { HeadroomMm = 2050, CorrosionEnv = "coastal", OwnerOverrides = new() { ["guard_height_mm"] = 1199 } });
        fixture.EditResponse = (_, n) =>
        {
            n["norm_contract"] = JsonNode.Parse(implicitBlock.Raw.GetRawText());
            n["factory_checks"]!["contract_sha256"] = implicitBlock.ContractSha256;
            n["factory_checks"]!["norm_status"] = implicitBlock.Status;
            n["factory_checks"]!["overall_pass"] = false;
        };
        await vm.ExportCommand.ExecuteAsync();
        Check(!vm.CanExport && !vm.HasBundle && vm.NormReview.HasConflicts && vm.GuardHeightMm == "1199" &&
            vm.HeadroomMm == "2050" && vm.CorrosionEnv == "coastal" && vm.DeliveryFiles.All(l => !l.OpenCommand.CanExecute(null)),
            "Stage 29 conflict in an automatically adjudicated delivery");
        fixture.EditResponse = null;
        Console.WriteLine("Stage 29.3 PASS 5 checks, 4 safety modules, 4 path roles, missing, escaped and stale targets, legacy compatibility");
    }

    private static async Task RefusesAsync<T>(Func<Task> attempt, string label) where T : Exception
    {
        try { await attempt(); }
        catch (T) { return; }
        throw new InvalidDataException("Missing refusal: " + label);
    }

    private static async Task CheckSamplesAndHistoryAsync(M4OfflineFacade fixture)
    {
        var vm = new L4WorkbenchViewModel(null, fixture.SampleDirectory);
        var count = fixture.Calls.Count;
        var absent = new L4WorkbenchViewModel(null, Path.Combine(fixture.SampleDirectory, "missing"));
        await absent.LoadBoxSampleCommand.ExecuteAsync();
        await absent.LoadRibSampleCommand.ExecuteAsync();
        Check(absent.Status.Contains("尚未就绪") && !absent.HasDesign && fixture.Calls.Count == count,
            "absent samples have no side effects");
        var automatic = new L4WorkbenchViewModel();
        foreach (var (load, file) in new[] { (automatic.LoadBoxSampleCommand, "sample_box_girder_32m.pdf"),
                                            (automatic.LoadRibSampleCommand, "sample_five_rib_t_beam_28m.pdf") })
        {
            var requests = fixture.Calls.Count;
            await load.ExecuteAsync();
            if (fixture.Calls.Count == requests)
                Check(automatic.Status.Contains("尚未就绪") && automatic.Status.Contains(file), "repository fallback guidance");
            else
                Check(fixture.Calls.Count == requests + 1 && fixture.Calls[^1] is ("parse-pdf", var actual) &&
                      actual.GetProperty("pdf_path").GetString() is { } path && File.Exists(path) &&
                      path.EndsWith(Path.Combine("docs", "l4_wave2", "sample_sections", file), StringComparison.OrdinalIgnoreCase),
                      "automatic lookup resolves only a repository sample");
            Check(!automatic.HasDesign, "automatic sample lookup cannot start design");
        }
        var prior = fixture.Searches;
        foreach (var (command, filename, span, rails, obstacles) in new[]
        {
            (vm.LoadRibSampleCommand, "sample_five_rib_t_beam_28m.pdf", "28", 2, 1),
            // The recorded reaction gate used for the subsequent history test has three rails.
            (vm.LoadBoxSampleCommand, "sample_box_girder_32m.pdf", "32", 3, 0)
        })
        {
            await command.ExecuteAsync();
            Check(fixture.Calls[^1] is ("parse-pdf", var pdf) &&
                  pdf.GetProperty("pdf_path").GetString() == Path.Combine(fixture.SampleDirectory, filename) &&
                  vm.Span == span && vm.Rails == rails && vm.ObstacleCountText.Contains($"{obstacles} 处") &&
                  vm.DrawingName == filename && vm.CanConfirmSection && vm.HasPreview && vm.ClearanceLabel.Contains("引擎下限") &&
                  !vm.DesignCommand.CanExecute(null) && !vm.HasDesign && fixture.Searches == prior,
                  "sample PDF selection must stop at review " + filename + vm.Status);
        }
        vm.SoffitClearance = "1799";
        Check(!vm.CanConfirmSection && vm.ConfirmationNote.Contains("1800"), "standing envelope minimum");
        vm.SoffitClearance = "1800";
        Console.WriteLine("PASS M4 sample PDF shortcuts, exact paths, missing-file fallback and manual review");

        var service = new M4FacadeBridgeService();
        var request = new M4DesignRequest(31.6, 3);
        count = fixture.Calls.Count;
        foreach (var path in new[] { @"C:\store.json", @"F:\store.json", @"E:\初始模型\bank.json",
                      @"E:\output\..\other.json", "relative.json", @"E:\store.json:alias", @"E:\unsafe.exe" })
        {
            try { await service.DesignUniversalAsync(request with { PersistentStorePath = path }); }
            catch (Exception ex) when (ex is InvalidOperationException or InvalidDataException) { continue; }
            throw new InvalidOperationException("Invalid store path was accepted.");
        }
        Check(fixture.Calls.Count == count, "invalid paths must not reach transport");
        Check(!vm.BlindIsolation && !vm.UsePersistentStore && vm.ShowStoreSettings && string.IsNullOrEmpty(vm.PersistentStorePath) &&
              vm.PersistentSamples == "—" && vm.CausalSkillCards == "—" && vm.BreakerBoundaries == "—",
              "defaults and absent cross-session counts");
        vm.UsePersistentStore = true;
        Check(vm.UsePersistentStore && vm.PersistentStorePath == Path.Combine(AppPaths.UserWorkspace, "L4", "evolution.json") &&
              fixture.Calls.Count == count, "explicit opt-in chooses a stable per-user path without writing");
        vm.PersistentStorePath = fixture.Store;
        vm.UsePersistentStore = false;
        Check(!vm.UsePersistentStore && vm.PersistentStorePath.Length == 0, "turning off removes the wire path");
        vm.UsePersistentStore = true;
        Check(vm.PersistentStorePath == fixture.Store, "explicit reactivation restores the chosen path");
        await vm.ConfirmSectionCommand.ExecuteAsync();
        var sent = fixture.Calls[^1].Request;
        Check(vm.CanExport && !sent.TryGetProperty("soffit_clearance_mm", out _) &&
              sent.GetProperty("persistent_store_path").GetString() == fixture.Store &&
              !sent.TryGetProperty("blind_isolation", out _) && vm.PersistentSamples == "128" &&
              vm.CausalSkillCards == "17" && vm.BreakerBoundaries == "0", "configured store and real zero vs missing counts: " + vm.Status);
        var second = new L4WorkbenchViewModel { PersistentStorePath = fixture.Store };
        await second.OpenAsync();
        Check(second.PersistentSamples == "128" && fixture.Calls[^1] is ("evolution-panel", var read) &&
              read.GetProperty("persistent_store_path").GetString() == fixture.Store, "fresh view model selects the same journal");
        vm.Instruction = "减重优先";
        await vm.SteeringCommand.ExecuteAsync();
        Check(vm.CanExport && fixture.Calls[^1] is ("steering", var continued) &&
              continued.GetProperty("persistent_store_path").GetString() == fixture.Store &&
              !continued.TryGetProperty("blind_isolation", out _), "steering carries the selected journal");
        vm.BuildSwDualCommand.Execute(null);
        vm.BlindIsolation = true;
        count = fixture.Calls.Count;
        vm.PersistentStorePath = @"E:\ignored.json";
        vm.UsePersistentStore = true;
        await vm.EventsCommand.ExecuteAsync();
        Check(!vm.HasDesign && !vm.HasLiveConfirmation && !vm.ShowStoreSettings && !vm.UsePersistentStore &&
              vm.PersistentStorePath == fixture.Store &&
              !vm.EventsCommand.CanExecute(null) && !vm.OpenEventsCommand.CanExecute(null) &&
              vm.PersistentSamples == "—" && vm.CausalSkillCards == "—" && vm.BreakerBoundaries == "—" &&
              fixture.Calls.Count == count, "blind switch clears prior history, invalidates design and freezes writes");
        await vm.ConfirmSectionCommand.ExecuteAsync();
        var blind = fixture.Calls[^1].Request;
        Check(vm.CanExport && fixture.Calls[^1].Command == "design-universal" &&
              blind.GetProperty("blind_isolation").GetBoolean() && !blind.TryGetProperty("persistent_store_path", out _) &&
              blind.GetProperty("evolution_events").GetArrayLength() == 0 && vm.AfterCurve.Count == 0 &&
              !blind.TryGetProperty("surrogate_events_path", out _), "blind dispatch after manual confirmation: " + vm.Status);
        vm.Instruction = "减重优先";
        await vm.SteeringCommand.ExecuteAsync();
        var sealedRequest = fixture.Calls[^1].Request.GetProperty("design").GetProperty("request");
        Check(fixture.Calls[^1].Request.GetProperty("blind_isolation").GetBoolean() &&
              !fixture.Calls[^1].Request.TryGetProperty("persistent_store_path", out _) &&
              sealedRequest.GetProperty("blind_isolation").GetBoolean() &&
              !sealedRequest.TryGetProperty("persistent_store_path", out _), "steering stays in the sealed blind session");
        await service.DesignUniversalAsync(request with
        {
            Envelope = blind.GetProperty("envelope"),
            BlindIsolation = true, PersistentStorePath = fixture.Store, SurrogateEventsPath = fixture.Store
        });
        Check(!fixture.Calls[^1].Request.TryGetProperty("persistent_store_path", out _) &&
              !fixture.Calls[^1].Request.TryGetProperty("surrogate_events_path", out _), "direct caller cannot leak history");
        fixture.EditResponse = (command, data) =>
        {
            if (command == "design-universal") data["surrogate_screen"]!["restored_observations"] = 4;
        };
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.HasDesign && vm.Status.Contains("拒绝") && !vm.CanExport, "contradictory blind receipt rejected");
        fixture.EditResponse = (_, data) => data["request"]!["blind_isolation"] = false;
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.HasDesign && vm.Status.Contains("拒绝"), "never downgrade a blind request");
        fixture.EditResponse = (_, data) => data["candidates"]![0]!["surrogate_screen"]!["persistence_enabled"] = true;
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(!vm.HasDesign && vm.Status.Contains("拒绝"), "nested cross-session write flag rejected");
        fixture.EditResponse = null;
        vm.BlindIsolation = false;
        Check(!vm.HasDesign && vm.PersistentSamples == "—" && vm.ShowStoreSettings && vm.PersistentStorePath == fixture.Store,
            "leaving blind mode requires fresh evaluation");
        fixture.LegacyOnly = true;
        count = fixture.Calls.Count;
        await second.EventsCommand.ExecuteAsync();
        Check(fixture.Calls.Count == count + 2 && fixture.Calls[^1] is ("evolution-panel", var legacy) &&
              !legacy.TryGetProperty("persistent_store_path", out _) && second.PersistentSamples == "—",
              "legacy read-only event endpoint returns no cumulative counts");
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(vm.PersistentSamples == "—" && vm.CausalSkillCards == "—" && vm.BreakerBoundaries == "—" && vm.CanExport,
              "legacy panel does not misrepresent event totals as sample counts");
        fixture.LegacyOnly = false;
        fixture.EditResponse = M4OfflineFacade.UseQueryCounts;
        await vm.ConfirmSectionCommand.ExecuteAsync();
        Check(vm.CanExport && vm.CausalSkillCards == "6" && vm.BreakerBoundaries == "2" && vm.PersistentSamples == "—" &&
              vm.CountNote.Contains("恢复 9") && vm.CountNote.Contains("最近一轮检索"), "per-query counts distinguished from totals");
        fixture.EditResponse = null;
        Console.WriteLine("PASS M4 E-drive JSON store, cross-session counters, blind isolation, steering continuity and legacy receipts");
    }

    private static async Task CheckClauseWarningsAsync(M4OfflineFacade fixture)
    {
        var vm = new L4WorkbenchViewModel();
        await vm.DesignCommand.ExecuteAsync();
        Check(vm.CanExport && !vm.HasUnrecognizedClauses, "no warning before steering: " + vm.Status);
        fixture.UnknownClauses = ["横向通行再宽一点", "支架尽量低些"];
        vm.Instruction = "保持接口不变，横向通行再宽一点，支架尽量低些";
        await vm.SteeringCommand.ExecuteAsync();
        Check(vm.HasUnrecognizedClauses && !vm.ShowRedesignBadge && vm.DiffText.Contains("仅按已识别条件") &&
              vm.UnrecognizedClauses.SequenceEqual(fixture.UnknownClauses) &&
              vm.Status.Contains("未识别") && vm.DiffText.Contains("RHS_50x80x5"), "partial success shows each clause exactly once");
        var (text, _) = fixture.Send("steering", fixture.Calls[^1].Request);
        var response = M4FacadeBridgeService.ReadReceipt<M4SteeringResult>(text);
        Check(response is { HasUnrecognizedClauses: true, UnrecognizedClauses.Length: 2,
              SteeringDiffCard: { HasUnrecognizedClauses: true, UnrecognizedClauses.Length: 2 } },
            "read root and diff card fields");
        fixture.EditResponse = (_, data) => data["decision_status"] = "UNRECOGNIZED_CLAUSES";
        await vm.SteeringCommand.ExecuteAsync();
        Check(!vm.CanExport && !vm.BuildSwDualCommand.CanExecute(null) && !vm.ExportCommand.CanExecute(null) &&
              !vm.CadCommand.CanExecute(null) && !vm.JointCommand.CanExecute(null) && vm.HasDesign && vm.CanSteer &&
              vm.UnrecognizedClauses.SequenceEqual(fixture.UnknownClauses) && vm.Status.Contains("保留"),
              "CLI exit 1 and FAIL with a design body must not approve a new design");
        var (failure, code) = fixture.Send("steering", fixture.Calls[^1].Request);
        var refused = M4FacadeBridgeService.ReadReceipt<M4SteeringResult>(failure, code);
        Check(code == 1 && refused is { Status: "FAIL", DecisionStatus: "UNRECOGNIZED_CLAUSES", Design: null,
              SteeringDiffCard.UnrecognizedClauses.Length: 2 }, "retain the refusal and its card");
        Console.WriteLine("PASS M4 CLI status FAIL exit 1 preserves unknown clauses without adopting the returned design");
        fixture.UnknownClauses = [];
        fixture.EditResponse = (_, data) => data["steering_diff_card"]!["unrecognized_clauses"] = new JsonArray("请再加固");
        await vm.SteeringCommand.ExecuteAsync();
        Check(vm.UnrecognizedClauses is ["请再加固"], "card-only clause survives without flag");
        fixture.EditResponse = (_, data) => data["steering_contract"]!["has_unrecognized_clauses"] = true;
        await vm.SteeringCommand.ExecuteAsync();
        Check(vm.HasUnrecognizedClauses && vm.UnrecognizedClauses.Single().Contains("未列出"), "boolean-only notice");
        fixture.EditResponse = (_, data) => data["steering_diff_card"]!["decision_status"] = "UNRECOGNIZED_CLAUSES";
        await vm.SteeringCommand.ExecuteAsync();
        Check(vm.HasUnrecognizedClauses, "status-only diff warning");
        fixture.EditResponse = (_, data) =>
        {
            data.Clear();
            data["engineering_release"] = false;
            data["status"] = "UNRECOGNIZED_CLAUSES";
            data["unrecognized_clauses"] = new JsonArray("san" + "liu 定制", "请加大一点");
        };
        await vm.SteeringCommand.ExecuteAsync();
        Check(vm.HasUnrecognizedClauses && vm.UnrecognizedClauses.Count == 2 &&
              vm.UnrecognizedClauses[0] == "项目单位 定制" && !vm.ShowRedesignBadge && !vm.CanExport &&
              vm.CanSteer && vm.DiffText.Contains("未更新"), "refusal without a design is neutral and never adopts the order");
        fixture.EditResponse = null;
        vm.Instruction = "保持登车接口不变";
        await vm.SteeringCommand.ExecuteAsync();
        Check(!vm.HasUnrecognizedClauses && vm.CanExport, "fresh accepted instruction clears previous warning");
        Console.WriteLine("PASS M4 steering warnings on root, card, contract, boolean, status, refusal and recovery");
    }

    private static async Task CheckNativeServiceAsync(M4OfflineFacade fixture)
    {
        var service = new M4FacadeBridgeService();
        var ready = M4FacadeBridgeService.ReadReceipt<M4UniversalDesign>(M4OfflineFacade.Legacy("initial_design.json"));
        var unready = ready with { DecisionStatus = "UNSUPPORTED" };
        var folder = Path.GetDirectoryName(fixture.Evidence)!;
        var count = fixture.Calls.Count;
        await RefusesAsync<InvalidOperationException>(() => service.BuildSwDualAsync(ready, folder, false), "unconfirmed CAD");
        await RefusesAsync<InvalidOperationException>(() => service.RunSubmodelAsync(ready, folder, false), "unconfirmed shell");
        await RefusesAsync<InvalidOperationException>(() => service.BuildSwDualAsync(unready, folder, true), "unready CAD");
        await RefusesAsync<InvalidOperationException>(() => service.RunSubmodelAsync(unready, folder, true), "unready shell");
        await RefusesAsync<InvalidOperationException>(() => service.BuildSwDualAsync(ready, @"C:\result", true), "CAD off E");
        await RefusesAsync<InvalidOperationException>(() => service.RunSubmodelAsync(ready, @"E:\初始模型\shell", true), "master");
        await RefusesAsync<OperationCanceledException>(() => service.RunSubmodelAsync(ready, folder, true, new(true)), "pre-cancel");
        var forged = ready with { Raw = JsonSerializer.SerializeToElement(new { engineering_release = true }) };
        await RefusesAsync<InvalidDataException>(() => service.BuildSwDualAsync(forged, folder, true), "unsafe input flags");
        Check(fixture.Calls.Count == count, "invalid or unconfirmed commands did not enter transport");
        var cad = await service.BuildSwDualAsync(ready, folder, true);
        Check(cad.AssemblyEvidence is { PlannedOnly: false, AddMate5Count: 54, PureSelfInterferenceMm3: 0.0625,
                  VehicleBridgeInterferenceMm3: 0 } && !cad.EngineeringRelease &&
              !cad.Raw.GetProperty("dual_assembly_paths").TryGetProperty("pure_self_interference_mm3", out _) &&
              cad.Readback?.Length == 2 &&
              fixture.Calls[^1] is ("build-sw-dual", var command) && command.GetProperty("output_dir").GetString() == folder &&
              command.GetProperty("design").GetProperty("response_sha256").GetString() == ready.ResponseSha256,
            "confirmed build preserves the sealed design and uses readback values");
        var shell = await service.RunSubmodelAsync(ready, folder, true);
        Check(shell is { AnalysisRun: true, Element: "SHELL181", Reports.Length: 3, EngineeringRelease: false } &&
              shell.ReceiptPath == Path.Combine(folder, "run-submodel.json") && shell.Summary[0].HotspotMpa == 91.25 &&
              shell.Summary[2] is { MinerDamage: 0.026, TotalCycles: 1, GoverningPath: "toe_1" } &&
              fixture.Calls[^1].Command == "run-submodel",
            "three joint readings and shell evidence");
        fixture.EditResponse = (_, data) =>
        {
            var assessment = data["reports"]![0]!["assessment"]!.AsObject();
            assessment["weld_fatigue"] = assessment["welded_fatigue"]!.DeepClone();
            assessment.Remove("welded_fatigue");
            data["reports"]![1]!["assessment"]!["miner_damage"] = 0.002;
            data["reports"]![1]!["assessment"]!.AsObject().Remove("welded_fatigue");
            data["reports"]![2]!["assessment"]!.AsObject().Remove("welded_fatigue");
            data["reports"]![2]!["assessment"]!["goodman"] = new JsonObject { ["n_f"] = 20 };
        };
        var variants = await service.RunSubmodelAsync(ready, folder, true);
        Check(variants.Summary is [{ MinerDamage: 0.0032 }, { MinerDamage: 0.002 }, { MinerDamage: null }],
              "welded fatigue field compatibility and no inference from a parent material factor");
        fixture.EditResponse = (_, data) => data["reports"]![0]!["assessment"]!["structural_graph_sha256"] = new string('a', 64);
        await RefusesAsync<InvalidDataException>(() => service.RunSubmodelAsync(ready, folder, true), "foreign joint structure");
        fixture.EditResponse = (_, data) => data["reports"]![1]!["joint_id"] = "m4_j01";
        await RefusesAsync<InvalidDataException>(() => service.RunSubmodelAsync(ready, folder, true), "duplicate joint ID");
        fixture.EditResponse = (_, data) => data["reports"]![0]!["assessment"]!["welded_fatigue"]!["damage"] = -0.5;
        await RefusesAsync<InvalidDataException>(() => service.RunSubmodelAsync(ready, folder, true), "negative Miner sum");
        Console.WriteLine("PASS M4 welded_fatigue.damage, spectrum metadata, structural identity and missing-damage guards");
        fixture.EditResponse = (_, data) => data["reports"]![0]!["engineering_release"] = true;
        await RefusesAsync<InvalidDataException>(() => service.RunSubmodelAsync(ready, folder, true), "nested release");
        fixture.EditResponse = (_, data) => data["dual_assembly_paths"]!["pure_sldasm"] = @"F:\other.SLDASM";
        await RefusesAsync<InvalidOperationException>(() => service.BuildSwDualAsync(ready, folder, true), "unsafe assembly");
        fixture.EditResponse = (_, data) => data["evidence_path"] = @"E:\data\..\other.json";
        await RefusesAsync<InvalidOperationException>(() => service.RunSubmodelAsync(ready, folder, true), "unsafe evidence");
        fixture.EditResponse = (_, data) => data["design_id"] = "wrong-design";
        await RefusesAsync<InvalidDataException>(() => service.BuildSwDualAsync(ready, folder, true), "unrelated build");
        fixture.EditResponse = (_, data) => data["provenance"]!["physics_sha256"] = new string('a', 64);
        await RefusesAsync<InvalidDataException>(() => service.RunSubmodelAsync(ready, folder, true), "unrelated physics");
        fixture.EditResponse = (_, data) => data["receipt_path"] = fixture.Evidence;
        await RefusesAsync<InvalidDataException>(() => service.BuildSwDualAsync(ready, folder, true), "foreign receipt folder");
        fixture.EditResponse = (_, data) => data["dual_assembly_paths"]!["bom_excluded_ref"] = false;
        await RefusesAsync<InvalidDataException>(() => service.BuildSwDualAsync(ready, folder, true), "reference bridge in BOM");
        fixture.EditResponse = (_, data) => data["readback"]![0]!["file_sha256"] = new string('a', 64);
        await RefusesAsync<InvalidDataException>(() => service.BuildSwDualAsync(ready, folder, true), "foreign readback digest");
        fixture.EditResponse = (_, data) => data["readback"]![1]!["receipt"] = @"F:\other.json";
        await RefusesAsync<InvalidOperationException>(() => service.BuildSwDualAsync(ready, folder, true), "foreign readback drive");
        fixture.EditResponse = (_, data) => data["dual_assembly_paths"]!["pure_self_interference_mm3"] = 0;
        await RefusesAsync<InvalidDataException>(() => service.BuildSwDualAsync(ready, folder, true), "conflicting interference values");
        fixture.EditResponse = (_, data) =>
        {
            data.Remove("readback");
            data["pure_self_interference_mm3"] = 0;
            data["vehicle_vs_bridge_interference_mm3"] = 0.25;
        };
        var direct = await service.BuildSwDualAsync(ready, folder, true);
        Check(direct.AssemblyEvidence is { PureSelfInterferenceMm3: 0, VehicleBridgeInterferenceMm3: 0.25 },
            "direct metrics and the proof report field name are accepted");
        Console.WriteLine("PASS M4 CAD linked readbacks, file hashes, two interference volumes and conflicting evidence rejection");
        fixture.EditResponse = (_, data) => data["status"] = "FAIL";
        await RefusesAsync<InvalidDataException>(() => service.RunSubmodelAsync(ready, folder, true), "failure despite exit code 0");
        fixture.EditResponse = null;
        Check(!M4FacadeBridgeService.NativeBusy, "exceptions must release shared slot");
        if (Environment.GetEnvironmentVariable("JC_M4_OFFLINE") == "1")
        {
            M4FacadeBridgeService.TestTransport.Value = null;
            try
            {
                await RefusesAsync<InvalidOperationException>(() => service.BuildSwDualAsync(ready, folder, true),
                    "no process without the isolated transport");
            }
            finally { M4FacadeBridgeService.TestTransport.Value = fixture.Send; }
        }
        Console.WriteLine("PASS M4 native command gates, sealed payloads, receipt identity, evidence containment and failure recovery");
    }

    private static async Task CheckNativeWorkbenchAsync(M4OfflineFacade fixture)
    {
        var opened = new List<string>();
        var vm = new L4WorkbenchViewModel(opened.Add);
        var other = new L4WorkbenchViewModel();
        Check(!vm.BuildSwDualCommand.CanExecute(null) && !vm.RunSubmodelCommand.CanExecute(null) &&
              !vm.ConfirmLiveCommand.CanExecute(null), "no native operations before selection");
        await vm.DesignCommand.ExecuteAsync();
        await other.DesignCommand.ExecuteAsync();
        var old = vm.AssemblyFiles[0];
        var before = fixture.Calls.Count;
        vm.BuildSwDualCommand.Execute(null);
        Check(vm.HasLiveConfirmation && vm.LiveTitle.Contains("建装") && vm.LiveDetail.Contains("分钟") &&
              !vm.RunSubmodelCommand.CanExecute(null) && vm.ConfirmLiveCommand.CanExecute(null) &&
              fixture.Calls.Count == before, "first click only opens CAD confirmation");
        vm.DismissLiveCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(!vm.HasLiveConfirmation && fixture.Calls.Count == before, "dismissal consumes approval");
        vm.RunSubmodelCommand.Execute(null);
        vm.Span = "32";
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(!vm.HasLiveConfirmation && !vm.CanExport && fixture.Calls.Count == before, "edits revoke approval");
        vm.Span = "31.6";
        await vm.DesignCommand.ExecuteAsync();
        vm.BuildSwDualCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(!vm.HasLiveConfirmation && !old.OpenCommand.CanExecute(null) && vm.AssemblyFiles.Count == 3 &&
              vm.AssemblyFiles.All(x => x.OpenCommand.CanExecute(null)) && vm.AssemblyFiles[0].FileLabel == "Rebuilt.SLDASM" &&
              vm.InterferenceReadings is [{ Alert: true, Volume: "0.0625 mm³" }, { Alert: false, Volume: "0 mm³" }] &&
              vm.AssemblyNote.Contains("54") && vm.Status.Contains("两份"), "new links and interference replace old values: " + vm.Status);
        foreach (var link in vm.AssemblyFiles) link.OpenCommand.Execute(null);
        Check(opened.SequenceEqual(new[] { "pure_sldasm", "bridge_scene_sldasm", "inspection_html" }
            .Select(k => fixture.BuiltAssemblies[k]!.GetValue<string>())), "new paths use only injected artifact opener");
        await vm.CadCommand.ExecuteAsync();
        await vm.ExportCommand.ExecuteAsync();
        Check(vm.AssemblyFiles[0].FileLabel == "Rebuilt.SLDASM", "manifest and export cannot demote native readback");
        Console.WriteLine("PASS M4 two-click CAD, revocable approval, new dual assembly links and independent interference alerts");

        var selected = M4FacadeBridgeService.ReadReceipt<M4UniversalDesign>(M4OfflineFacade.Legacy("initial_design.json"));
        var service = new M4FacadeBridgeService();
        var folder = Path.GetDirectoryName(fixture.Evidence)!;
        foreach (var cad in new[] { true, false })
        {
            var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            using var resume = new ManualResetEventSlim();
            fixture.OnNativeDispatch = _ =>
            {
                entered.TrySetResult();
                if (!resume.Wait(TimeSpan.FromSeconds(20))) throw new TimeoutException("Offline gate not released.");
            };
            before = fixture.Calls.Count;
            (cad ? vm.BuildSwDualCommand : vm.RunSubmodelCommand).Execute(null);
            Check(vm.HasLiveConfirmation && vm.LiveTitle.Contains(cad ? "建装" : "局部壳") &&
                  fixture.Calls.Count == before, "explicit separate approval for each live command");
            var running = vm.ConfirmLiveCommand.ExecuteAsync();
            try
            {
                await entered.Task.WaitAsync(TimeSpan.FromSeconds(10));
                Check(vm.Busy && vm.LiveRunning && !vm.BuildSwDualCommand.CanExecute(null) &&
                      !vm.RunSubmodelCommand.CanExecute(null) && !vm.ConfirmLiveCommand.CanExecute(null) &&
                      !other.BuildSwDualCommand.CanExecute(null) && !other.RunSubmodelCommand.CanExecute(null) &&
                      vm.Status.Contains("可取消"), "both workbench instances lock both commands");
                await RefusesAsync<InvalidOperationException>(() => cad
                    ? service.RunSubmodelAsync(selected, folder, true)
                    : service.BuildSwDualAsync(selected, folder, true), "cross-service exclusion");
                await vm.ConfirmLiveCommand.ExecuteAsync();
                Check(fixture.Calls.Count == before + 1, "double-click and competing task do not dispatch");
                vm.CancelCommand.Execute(null);
                Check(vm.Busy && vm.CancelLabel.Contains("取消中") && vm.Status.Contains("安全退出") &&
                      M4FacadeBridgeService.NativeBusy, "cancel does not free the slot before transport exits");
            }
            finally
            {
                resume.Set();
                await running.WaitAsync(TimeSpan.FromSeconds(10));
                fixture.OnNativeDispatch = null;
            }
            Check(!vm.Busy && !vm.LiveRunning && !M4FacadeBridgeService.NativeBusy && vm.Status.Contains("已取消") &&
                  vm.BuildSwDualCommand.CanExecute(null) && vm.RunSubmodelCommand.CanExecute(null) &&
                  !vm.HasAssemblyPaths && vm.JointReadings.Count == 0, "late receipt discarded and slot released");
        }
        Console.WriteLine("PASS M4 two-way single-task exclusion across workbenches and services, double-click, cancellation and safe drain");

        vm.RunSubmodelCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(vm.JointReadings.Count == 3 && vm.JointReadings[0] is { Name: "变高度根部门架", Hotspot: "91.25", Miner: "0.0032", Cycles: "1" } &&
              vm.JointReadings[0].Detail?.Contains("toe_1") == true && vm.SubmodelNote.Contains("本次载荷谱") &&
              vm.JointReadings[2].Name == "分段螺栓拼接法兰" && vm.SubmodelNote.Contains("3/3") &&
              vm.SubmodelEvidence.Contains("run-submodel.json") && vm.SubmodelEvidence.Contains("m4_j03") &&
              vm.HasSubmodelEvidence, "three SHELL181 results and path: " + vm.Status);
        fixture.EditResponse = (_, data) => data["dual_assembly_paths"]!["planned_only"] = true;
        vm.BuildSwDualCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(!vm.HasAssemblyPaths && vm.AssemblyFiles.All(x => !x.OpenCommand.CanExecute(null)) &&
              vm.InterferenceReadings.Count == 0 && vm.AssemblyNote.Contains("计划"), "planned targets cannot open even if a file exists");
        fixture.EditResponse = (_, data) => data.Remove("readback");
        vm.BuildSwDualCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(vm.AssemblyFiles.All(x => x.OpenCommand.CanExecute(null)) &&
              vm.InterferenceReadings is [{ Volume: "—" }, { Volume: "—" }] && vm.Status.Contains("未完整返回"),
              "two available assemblies do not imply zero interference");
        fixture.EditResponse = (_, data) => data["execution_mode"] = "injected_offline";
        vm.BuildSwDualCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(!vm.HasAssemblyPaths && vm.AssemblyFiles.All(x => !x.OpenCommand.CanExecute(null)),
            "injected CAD must never enable native links");
        fixture.EditResponse = (_, data) => data.Remove("native_readback_verified");
        vm.BuildSwDualCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(!vm.HasAssemblyPaths, "a versioned native receipt must explicitly confirm CAD readback");
        fixture.EditResponse = (_, data) =>
        {
            data.Clear();
            data["engineering_release"] = false;
        };
        vm.BuildSwDualCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(!vm.HasAssemblyPaths && vm.AssemblyNote.Contains("实体路径") && vm.CanExport, "missing dual paths are recoverable");
        vm.RunSubmodelCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(vm.JointReadings.Count == 0 && !vm.HasSubmodelEvidence && vm.Status.Contains("尚未") &&
              !vm.Busy, "absent results clear stale shell evidence");
        fixture.EditResponse = (_, data) =>
        {
            data["reports"]![0]!["assessment"]!["welded_fatigue"] = null;
            data.Remove("receipt_path");
            foreach (var row in data["reports"]!.AsArray()) row!.AsObject().Remove("workdir");
        };
        vm.RunSubmodelCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(vm.JointReadings[0].Miner == "—" && vm.Status.Contains("2/3") && vm.Status.Contains("未返回证据"),
            "incomplete node is not silently represented as zero damage");
        fixture.EditResponse = (_, data) =>
        {
            data["coverage_complete"] = false;
            data["excluded_joints"] = new JsonArray(new JsonObject { ["joint_id"] = "m4_j03", ["reason"] = "局部过渡超限" });
            data["reports"]!.AsArray().RemoveAt(2);
            foreach (var row in data["reports"]!.AsArray()) row!["assessment"]!.AsObject().Remove("welded_fatigue");
        };
        vm.RunSubmodelCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(vm.JointReadings is [{ Miner: "—" }, { Miner: "—" }] && vm.SubmodelNote.Contains("应力 2/3") &&
              vm.SubmodelNote.Contains("损伤 0/3") && vm.SubmodelNote.Contains("局部过渡超限"), "excluded joints and no Miner data");
        fixture.EditResponse = (_, data) => data["execution_mode"] = "injected_offline";
        vm.RunSubmodelCommand.Execute(null);
        await vm.ConfirmLiveCommand.ExecuteAsync();
        Check(vm.JointReadings.Count == 0 && vm.Status.Contains("尚未"), "never present injected solver status as native");
        fixture.EditResponse = null;
        vm.RunSubmodelCommand.Execute(null);
        vm.CloseCommand.Execute(null);
        Check(!vm.HasLiveConfirmation, "closing workbench invalidates confirmation");
        vm.Mass += 1;
        Check(vm.JointReadings.Count == 0 && !vm.HasAssemblyPaths && !vm.CanExport, "weight edit invalidates native evidence");
        Console.WriteLine("PASS M4 SHELL181 hotspot and Miner UI, missing paths, planned-only and incomplete receipt degradation");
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
        var selected = turn.Design ?? throw new InvalidDataException("Missing revised design.");
        Check(selected.Ready && selected.SelectedDesignId != design.SelectedDesignId &&
              turn.SteeringDiffCard?.ChangedZones.Contains("web_bracing") == true, "stockout re-ranking");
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
