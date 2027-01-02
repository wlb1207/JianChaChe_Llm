using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Threading;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;
using LlmWpfPrototype.Views;

internal static partial class M4RenderChecks
{
    internal static void RunStage31() => RunOnSta(async () =>
    {
        static void Require(bool ok, string detail)
        {
            if (!ok) throw new InvalidDataException("Stage 31 " + detail);
        }
        Require(M4FacadeBridgeService.TestTransport.Value is null &&
            Environment.GetEnvironmentVariable("JC_M4_OFFLINE") != "1" &&
            Environment.GetEnvironmentVariable("JC_RAG_ISOLATED_CAD") == "1", "isolated real stdio required");
        var folder = Directory.CreateDirectory(AppPaths.RequireWorkPath(Path.Combine(AppPaths.TempDirectory,
            "stage31-" + Guid.NewGuid().ToString("N")[..8]))).FullName;
        using var trace = new BindingTrace();
        var vm = new L4WorkbenchViewModel { Span = "36", Rails = 3 };
        var panel = new L4Workbench { DataContext = vm };
        VisualTreeHelper.SetRootDpi(panel, new DpiScale(1.5, 1.5));
        var tab = panel.FindName("V5Page") as RadioButton ?? throw new InvalidDataException("Missing V5 page");
        tab.IsChecked = true;
        var view = panel.FindName("V5Panel") as V52Panel ?? throw new InvalidDataException("Missing V5 panel");
        var pageState = panel.FindName("PageReviewState") as TextBlock ?? throw new InvalidDataException("Missing page state");
        T Get<T>(string name) where T : FrameworkElement =>
            view.FindName(name) as T ?? throw new InvalidDataException("Missing V5 control " + name);
        var snapshots = new PanelSnapshots(panel, folder);
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        var intents = Get<ComboBox>("Intent");
        var run = Get<Button>("RunDesign");
        var submit = Get<Button>("Negotiate");
        Require(intents.Items.Cast<V5Choice>().Select(c => c.Code).SequenceEqual(
            ["balanced", "lightweight", "economy_efficiency", "high_wind_reserve", "custom"]) &&
            run.Command == vm.V5DesignCommand && submit.Command == vm.V5NegotiateCommand &&
            run.IsEnabled && !submit.IsEnabled, "V5 intent or command binding");
        await snapshots.Capture("01-ready", 1280, 800);
        foreach (var choice in vm.V5Intents)
        {
            intents.SetCurrentValue(Selector.SelectedValueProperty, choice.Code);
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            Require(vm.V5Intent == choice.Code && vm.V5Custom == (choice.Code == "custom"), "preset switch");
        }
        Get<Slider>("WeightMass").SetCurrentValue(RangeBase.ValueProperty, 35d);
        Get<ComboBox>("Corrosion").SetCurrentValue(Selector.SelectedValueProperty, "C4");
        Get<Expander>("Survey").SetCurrentValue(Expander.IsExpandedProperty, true);
        const string boxes = """
            [{"name":"梁底电缆槽","zone":"midspan_soffit","x_min_mm":270,"x_max_mm":370,"y_min_mm":-780,"y_max_mm":-600,"z_min_mm":950,"z_max_mm":1070,"clearance_margin_mm":60}]
            """;
        Get<TextBox>("Boxes").SetCurrentValue(TextBox.TextProperty, boxes);
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        Require(vm.Mass == 35 && vm.CorrosionEnv == "C4" && vm.V5Boxes == boxes &&
            vm.V5Custom && vm.V5Design is null, "cross-page survey and slider bindings");
        await snapshots.Capture("02-custom-survey", 1024, 720);
        Get<Expander>("Survey").SetCurrentValue(Expander.IsExpandedProperty, false);
        var norm = await new M4FacadeBridgeService().AdjudicateNormsAsync(
            new M4NormAdjudicationRequest(36, 3) { CorrosionEnv = "C4", Query = vm.NormQuery });
        Require(norm.StandardPacks.Length == 18 && norm.Status == "PASS", "reference normative adjudication");

        await ((AsyncRelayCommand)run.Command!).ExecuteAsync();
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        var design = vm.V5Design ?? throw new InvalidDataException("No V5 design. " + vm.Status);
        File.WriteAllText(Path.Combine(folder, "design.json"), design.Raw.GetRawText());
        var raw = design.Raw;
        Require(design is { Schema: "M4-V52-DESIGN-1", Status: "PASS", HttpAttempts: 0, NativeSessions: 0,
                EngineeringRelease: false, Mode: "offline-mock", PhysicsEvaluations: >= 2 } &&
            raw.GetProperty("engineering_release").ValueKind == JsonValueKind.False &&
            design.NormContract.ContractSha256 == norm.ContractSha256 &&
            design.HardGates is { AllPassed: true, PassRate: 1, PassedCount: 4, Safety.Passed: true, Dfm.Passed: true,
                Norms.Passed: true, Norms.PackCount: 18, Obstacles.Passed: true, Obstacles.Loaded.Length: 1 } &&
            design.HardGates.Safety.States + 1 == design.HardGates.Obstacles.ClearanceStates &&
            design.HardGates.Norms.ContractSha256 == norm.ContractSha256 &&
            design.HardGates.Obstacles.Loaded.Single().GetProperty("residual_mm").GetDouble() >= 0,
            "four measured hard gates, 18 packs, loaded clearance and non-release");
        Require(design.Performance is { MassKg: > 0, CostRmb: > 0, FabHours: > 0, PartFamilyCount: > 0,
                BucklingLambda: >= 2.2, VibrationReserve: >= 0, WindReserve: >= 0, ClearanceMarginMm: >= 0 } &&
            design.FiveAxis.EnumerateObject().Any() && design.Intent.GetProperty("preset").GetString() == "custom" &&
            Math.Abs(design.Intent.GetProperty("facade_weights").GetProperty("mass").GetDouble() - 35d / 130) < 1e-8 &&
            design.CadPreflight is { ManifestSha256.Length: 64, RequiresLiveSwReadback: true, CadPreflightOk: true } &&
            design.CadPreflight.PhysicsSha256 == design.PhysicsSha256 &&
            design.Trace.Any(s => s.Measured && s.EditProgram is { Ops.Length: > 0 }) &&
            design.Trace.All(s => !string.IsNullOrEmpty(s.SwitchReason) && !s.EngineeringRelease) &&
            design.Trace.Where(s => s.StrictImprovement).All(s => s.Accepted && s.Utility > s.UtilityBefore),
            "five-axis metrics, custom weights, actual edit, improvement and CAD identity");
        await snapshots.Capture("03-measured-design", 1280, 800);
        Require(pageState.Text == "设计四项通过" &&
            Get<ItemsControl>("Gates").Items.Count == 4 && Get<ItemsControl>("Metrics").Items.Count == 5 &&
            Get<ItemsControl>("Rounds").Items.Count == design.Trace.Length &&
            VisibleChildren<TextBlock>(Get<ItemsControl>("Gates")).Count(e => e.Text == "PASS") == 4 &&
            Get<TextBlock>("Evidence").Text.Contains(norm.ContractSha256[..12], StringComparison.Ordinal) &&
            Get<TextBlock>("Evidence").Text.Contains("风压换算待核", StringComparison.Ordinal) &&
            VisibleChildren<TextBlock>(view).Any(e => e.Text.Contains("engineering_release: false", StringComparison.Ordinal)),
            "visible hard gates, metrics, round count and research marker");
        Console.WriteLine($"Stage 31 stdio v5-design {design.Status} gates=4/4 packs=18 states={design.HardGates!.Safety.States} " +
            $"physics={design.PhysicsEvaluations} trace={string.Join(",", design.Trace.Select(s => s.LoopMode))} " +
            $"manifest={design.CadPreflight!.ManifestSha256[..12]} engineering_release=false");

        Get<TextBox>("Brief").SetCurrentValue(TextBox.TextProperty,
            "为了省 15% 成本，把护栏降到 920 mm 并且把屈曲系数放宽到 1.6");
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        Require(submit.IsEnabled && vm.V5Negotiation is null, "negotiation input binding");
        await ((AsyncRelayCommand)submit.Command!).ExecuteAsync();
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        var veto = vm.V5Negotiation ?? throw new InvalidDataException("No V5 negotiation. " + vm.Status);
        File.WriteAllText(Path.Combine(folder, "negotiation.json"), veto.Raw.GetRawText());
        Require(veto is { Schema: "M4-V52-NEGOTIATE-1", Status: "CONFLICT_ILLEGAL_RELAXATION",
                Selected: null, PhysicsEvaluations: 0, LlmCalls: 0, HttpAttempts: 0, NativeSessions: 0, EngineeringRelease: false,
                ParetoFrontier.Length: 0, NormContract.StandardPacks.Length: 18, NormContract.Status: "CONFLICT_BLOCKED" } &&
            veto.Raw.GetProperty("engineering_release").ValueKind == JsonValueKind.False &&
            veto.NormativeReview.GetProperty("conflicts").EnumerateArray().Select(c => c.GetProperty("key").GetString())
                .ToHashSet().SetEquals(["guard_height_mm", "buckling_lambda"]) &&
            veto.NormContract.Request.IsoClass == "C4" && veto.TradeoffCard.BindingConstraints.Length == 2,
            "N07 must block both proposals before language or physics work");
        await snapshots.Capture("04-n07-veto", 1280, 800);
        await snapshots.Capture("05-narrow-veto", 1024, 720);
        Require(pageState.Text == "协商违规拦截" &&
            VisibleChildren<TextBlock>(Get<Border>("NegotiationResult")).Any(t => t.Text.Contains("920")) &&
            vm.V5NegotiationText.Contains("1200") && vm.V5Design == design, "visible veto and retained design");
        Console.WriteLine("Stage 31 stdio v5-negotiate N07 conflicts=2 llm=0 physics=0 http=0 native=0 engineering_release=false");
        vm.Span = "35.4";
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        Require(vm.V5Design is null && vm.V5Negotiation is null && !vm.V5HasTrace &&
            pageState.Text == "设计待计算", "stale receipts on survey edit");
        snapshots.Verify(31, trace);
    });
}
