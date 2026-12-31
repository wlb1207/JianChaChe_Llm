using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Threading;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;
using LlmWpfPrototype.Views;

internal static partial class M4RenderChecks
{
    // Only adjudicate-norms is exercised. No design, export, native session or network.
    internal static void RunStage30() => RunOnSta(async () =>
    {
        static void Require(bool ok, string detail)
        {
            if (!ok) throw new InvalidDataException("Stage 30 " + detail);
        }
        Require(M4FacadeBridgeService.TestTransport.Value is null &&
            Environment.GetEnvironmentVariable("JC_M4_OFFLINE") != "1", "real Python stdio required");
        var folder = Directory.CreateDirectory(AppPaths.RequireWorkPath(Path.Combine(AppPaths.TempDirectory, "stage30"))).FullName;
        using var trace = new BindingTrace();
        var vm = new L4WorkbenchViewModel { Span = "35.4", Rails = 3 };
        var panel = new L4Workbench { DataContext = vm };
        VisualTreeHelper.SetRootDpi(panel, new DpiScale(1.5, 1.5));
        T Get<T>(string name) where T : FrameworkElement =>
            panel.FindName(name) as T ?? throw new InvalidDataException("Missing L4 control " + name);
        Get<RadioButton>("NormPage").IsChecked = true;
        var snapshots = new PanelSnapshots(panel, folder);
        var selector = Get<ComboBox>("CorrosionInput");
        var button = Get<Button>("AdjudicateNorms");
        var guard = Get<TextBox>("GuardHeightInput");
        var banner = Get<Border>("NormConflictBanner");
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        var receipts = new HashSet<string>();
        var profiles = new Dictionary<string, string>();
        async Task Check(string selected, string expectedEnv, double coating, bool blocked = false)
        {
            selector.SetCurrentValue(Selector.SelectedValueProperty, selected);
            guard.SetCurrentValue(TextBox.TextProperty, blocked ? "900" : "");
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            Require(selector.SelectedItem is NormEnvironment item && item.Label.Contains(selected, StringComparison.Ordinal) &&
                vm.CorrosionEnv == selected && vm.GuardHeightMm == guard.Text && vm.NormContract is null &&
                !vm.NormReview.HasResult && button.Command == vm.AdjudicateNormsCommand && button.IsEnabled,
                "stale inputs or command binding " + selected);
            await ((AsyncRelayCommand)button.Command!).ExecuteAsync();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            var result = vm.NormContract ?? throw new InvalidDataException("No Python norm receipt. " + vm.Status);
            var raw = result.Raw;
            var status = blocked ? "CONFLICT_BLOCKED" : "PASS";
            Require(result.Schema == "V4-NORM-CONTRACT-1" && result.Status == status &&
                raw.GetProperty("status").GetString() == status && !result.EngineeringRelease &&
                raw.GetProperty("engineering_release").ValueKind == JsonValueKind.False &&
                raw.GetProperty("request").GetProperty("corrosion_env").GetString() == expectedEnv &&
                result.Request is { SpanM: 35.4, RailCount: 3 } && result.Request.Query == vm.NormQuery &&
                result.Request.CorrosionEnv == expectedEnv && vm.CorrosionEnv == selected &&
                result.GoverningLimits["coating_dft_um"].GoverningValue == coating &&
                result.GoverningLimits["guard_height_mm"].GoverningValue == 1200 &&
                result.ContractSha256 == raw.GetProperty("contract_sha256").GetString() &&
                result.StandardPacks.Length == 18 && result.RagHits.Length > 0 && result.Waivers.Length == 0,
                "receipt " + selected);
            // On a profile-only engine the alias must yield exactly the canonical receipt.
            // ISO-aware engines instead return the specific selected class in the payload.
            if (selected != expectedEnv && result.Request.IsoClass is null)
            {
                Require(vm.Status.Contains("未记录 " + selected) && profiles[expectedEnv] == result.ContractSha256 &&
                    !raw.GetProperty("request").TryGetProperty("iso_class", out _), "ISO fallback disclosure");
            }
            else
            {
                if (selected != expectedEnv)
                    Require(result.Request.IsoClass == selected, "ISO class mismatch");
                else if (!blocked)
                    profiles.Add(expectedEnv, result.ContractSha256);
                Require(receipts.Add(result.ContractSha256), "stale contract");
            }
            if (blocked)
            {
                Require(raw.GetProperty("request").GetProperty("owner_overrides").GetProperty("guard_height_mm").GetDouble() == 900 &&
                    result.Conflicts is [{ Code: "CONFLICT_ILLEGAL_RELAXATION", Key: "guard_height_mm",
                        RequestedValue.Number: 900, GoverningValue.Number: 1200 }] &&
                    vm.NormReview.ConflictText.Contains("900 mm") && vm.NormReview.ConflictText.Contains("1200 mm") &&
                    !vm.CanExport && !vm.ExportCommand.CanExecute(null), "guard relaxation");
            }
            else Require(result.Request.OwnerOverrides.Count == 0 && result.Conflicts.Length == 0, "unexpected override");

            var name = $"{selected}-{status}";
            await snapshots.Capture(name, 1280, 800);
            Require(vm.NormReview.HasResult && vm.NormReview.HasConflicts == blocked &&
                vm.NormReview.Summary.Contains(result.ContractSha256[..12]) &&
                Get<TextBlock>("StatusLine").Text == vm.Status &&
                Get<ItemsControl>("GoverningLimits").Items.Count == result.GoverningLimits.Count &&
                Get<TextBlock>("LocalPdfCount").Text == "9" && Get<TextBlock>("CatalogCount").Text == "9" &&
                banner.Visibility == (blocked ? Visibility.Visible : Visibility.Collapsed) &&
                (!blocked || VisibleChildren<TextBlock>(banner).Any(t => t.Text.Contains("900 mm"))),
                "visible receipt " + name);
            File.WriteAllText(Path.Combine(folder, name + ".json"), raw.GetRawText());
            Console.WriteLine($"Stage 30 stdio adjudicate-norms {selected} -> {expectedEnv} {status} " +
                $"guard={(blocked ? "900" : "default")} engineering_release=false digest={result.ContractSha256[..12]}");
        }
        await Check("inland", "inland", 240);
        await Check("industrial", "industrial", 280);
        await Check("coastal", "coastal", 320);
        await Check("coastal", "coastal", 320, blocked: true);
        await Check("C2", "inland", 240);
        await Check("C3", "inland", 240);
        await Check("C4", "industrial", 280);
        await Check("C5", "coastal", 320);
        await Check("CX", "coastal", 320);
        snapshots.Verify(30, trace);
    });
}
