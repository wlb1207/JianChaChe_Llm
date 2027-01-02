using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;
using LlmWpfPrototype.Views;

internal static partial class M4RenderChecks
{
    private sealed class LayoutAudit
    {
        public int Controls { get; private set; }
        public int Pairs { get; private set; }
        public int Overflows { get; private set; }
        public int Overlaps { get; private set; }
        public int Clips { get; private set; }
        public List<string> Issues { get; } = [];

        // The outer scroll viewport deliberately shows part of a tall page.
        // Check horizontal bounds there, then both axes on the full-height capture.
        public void Inspect(L4Workbench panel, string state, bool full)
        {
            const double epsilon = 0.5;
            Rect Bounds(FrameworkElement e) => e.TransformToAncestor(panel).TransformBounds(new Rect(e.RenderSize));
            static string Id(FrameworkElement e) => e.Name.Length != 0 ? e.Name :
                e is TextBlock t ? t.Text[..Math.Min(t.Text.Length, 36)] : e.GetType().Name;
            var content = new List<FrameworkElement>();
            void Compare(FrameworkElement a, FrameworkElement b)
            {
                if (a.IsAncestorOf(b) || b.IsAncestorOf(a)) return;
                Pairs++;
                var intersection = Rect.Intersect(Bounds(a), Bounds(b));
                if (intersection.Width <= epsilon || intersection.Height <= epsilon) return;
                Overlaps++;
                Issues.Add($"{state} overlap {Id(a)} / {Id(b)} {intersection}");
            }

            void Visit(DependencyObject parent)
            {
                if (parent is UIElement { Visibility: not Visibility.Visible }) return;
                if (parent is FrameworkElement e && e.ActualHeight > 0 && e.ActualWidth > 0)
                {
                    // The ComboBox toggle covers its selected text by design, and the scroll
                    // track's repeat buttons are native chrome. Audit their owning controls,
                    // every visible text child and every application action independently.
                    var leaf = e is TextBlock or TextBox or ComboBox or Button or CheckBox or RadioButton;
                    if (leaf || e is Border or Panel && e.TemplatedParent is null)
                    {
                        Controls++;
                        var box = Bounds(e);
                        if (box.Left < -epsilon || box.Right > panel.ActualWidth + epsilon ||
                            full && (box.Top < -epsilon || box.Bottom > panel.ActualHeight + epsilon))
                        {
                            Overflows++;
                            Issues.Add($"{state} outside {Id(e)} {box}");
                        }
                        var clip = LayoutInformation.GetLayoutClip(e)?.Bounds;
                        if (clip is { } c && (c.Left > epsilon || c.Top > epsilon ||
                            c.Right + epsilon < e.ActualWidth || c.Bottom + epsilon < e.ActualHeight) ||
                            e is TextBox tb && (tb.ExtentWidth > tb.ViewportWidth + epsilon ||
                                                tb.ExtentHeight > tb.ViewportHeight + epsilon))
                        {
                            Clips++;
                            Issues.Add($"{state} clipped {Id(e)} {box}, clip {clip}");
                        }
                    }
                    if (leaf) content.Add(e);
                    // Include the boundaries of adjacent cards and all table cells.
                    // Native template parts can intentionally draw over each other.
                    if (e is Panel group && e.TemplatedParent is not Control)
                    {
                        var children = group.Children.OfType<FrameworkElement>()
                            .Where(x => x.Visibility == Visibility.Visible && x.ActualWidth > 0 && x.ActualHeight > 0).ToArray();
                        for (var i = 0; i < children.Length; ++i)
                            for (var j = i + 1; j < children.Length; ++j) Compare(children[i], children[j]);
                    }
                }
                for (var i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
                    Visit(VisualTreeHelper.GetChild(parent, i));
            }

            Visit(panel);
            // Compare text and inputs across containers too. Header/footer and
            // scrolled content share screen coordinates until the full capture.
            if (full)
            {
                var ordered = content.OrderBy(e => Bounds(e).Top).ToArray();
                for (var i = 0; i < ordered.Length; ++i)
                {
                    var bottom = Bounds(ordered[i]).Bottom;
                    for (var j = i + 1; j < ordered.Length && Bounds(ordered[j]).Top < bottom; ++j)
                        Compare(ordered[i], ordered[j]);
                }
            }
            if (content.Count < 12) throw new InvalidOperationException($"Empty WPF layout {state}");
        }
    }

    private static IEnumerable<T> VisibleChildren<T>(DependencyObject root) where T : FrameworkElement
    {
        if (root is UIElement { Visibility: not Visibility.Visible }) yield break;
        if (root is T control) yield return control;
        for (var i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
            foreach (var child in VisibleChildren<T>(VisualTreeHelper.GetChild(root, i))) yield return child;
    }

    private sealed class BindingTrace : IDisposable
    {
        private readonly StringWriter _buffer = new();
        private readonly TextWriterTraceListener _listener;
        private readonly TraceSource _source;
        private readonly SourceLevels _previous;

        public BindingTrace()
        {
            PresentationTraceSources.Refresh();
            _source = PresentationTraceSources.DataBindingSource;
            _previous = _source.Switch.Level;
            _source.Switch.Level = SourceLevels.Error;
            _listener = new TextWriterTraceListener(_buffer);
            _source.Listeners.Add(_listener);
        }

        public string ReadErrors()
        {
            _listener.Flush();
            return _buffer.ToString().Trim();
        }

        public void Dispose()
        {
            _source.Listeners.Remove(_listener);
            _source.Switch.Level = _previous;
            _listener.Dispose();
            _buffer.Dispose();
        }
    }

    private sealed class PanelSnapshots(L4Workbench panel, string folder)
    {
        private const double scale = 1.5;
        private List<object> Pages { get; } = [];
        private LayoutAudit Audit { get; } = new();
        private T Get<T>(string name) where T : FrameworkElement =>
            panel.FindName(name) as T ?? throw new InvalidOperationException("Missing L4 control " + name);
        private ScrollViewer Scroll => Get<ScrollViewer>("Scroller");

        private static void Require(bool condition, string label)
        {
            if (!condition) throw new InvalidDataException("WPF snapshot " + label);
        }

        private async Task Arrange(int width, int height)
        {
            var size = new Size(width, height);
            panel.Measure(size);
            panel.Arrange(new Rect(size));
            panel.UpdateLayout();
            Scroll.ScrollToHome();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            panel.UpdateLayout();
        }
        public async Task Capture(string name, int width, int viewportHeight)
        {
            var before = Audit.Controls;
            await Arrange(width, viewportHeight);
            var visible = Get<FrameworkElement>(Get<RadioButton>("DesignPage").IsChecked == true ? "Columns" :
                Get<RadioButton>("NormPage").IsChecked == true ? "NormPanel" :
                Get<RadioButton>("V5Page").IsChecked == true ? "V5Panel" : "ProductionPanel");
            Require(visible.Visibility == Visibility.Visible && visible.ActualWidth > 0 &&
                VisualTreeHelper.GetDpi(visible) is { DpiScaleX: scale, DpiScaleY: scale }, name + " inactive or wrong DPI");
            Audit.Inspect(panel, name + "-viewport", false);
            var scrollWidth = Scroll.ScrollableWidth;
            var height = viewportHeight;
            for (var attempt = 0; attempt < 3 && Scroll.ScrollableHeight > 0.5; attempt++)
            {
                height += (int)Math.Ceiling(Scroll.ScrollableHeight) + 2;
                if (height % 2 != 0) height++;
                await Arrange(width, height);
            }
            Require(scrollWidth <= 0.1 && Scroll.ScrollableWidth <= 0.1 && Scroll.ScrollableHeight <= 0.5,
                name + " unexpectedly scrollable full capture");
            Audit.Inspect(panel, name, true);
            var bmp = new RenderTargetBitmap((int)(width * scale), (int)(height * scale),
                144, 144, PixelFormats.Pbgra32);
            bmp.Render(panel);
            var png = new PngBitmapEncoder();
            png.Frames.Add(BitmapFrame.Create(bmp));
            using var file = File.Create(Path.Combine(folder, name + ".png"));
            png.Save(file);
            Pages.Add(new { name, width, viewport_height = viewportHeight, height,
                pixels = new[] { bmp.PixelWidth, bmp.PixelHeight }, controls = Audit.Controls - before,
                horizontal_overflow = scrollWidth });
        }

        public void Verify(int stage, BindingTrace trace)
        {
            var errors = trace.ReadErrors();
            if (errors.Length != 0) File.WriteAllText(Path.Combine(folder, "bindings.log"), errors);
            var report = new
            {
                engineering_release = false, offline_receipts = stage == 29, dpi = 144, scale, pages = Pages,
                controls_checked = Audit.Controls, pairs_checked = Audit.Pairs,
                layout_overflows = Audit.Overflows, overlaps = Audit.Overlaps, clips = Audit.Clips,
                binding_errors = errors.Length == 0 ? 0 : errors.Split('\n').Length, issues = Audit.Issues
            };
            File.WriteAllText(Path.Combine(folder, "layout.json"), JsonSerializer.Serialize(report,
                new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine($"Stage {stage} snapshots {folder}");
            Require(Audit.Controls > 0 && Audit.Pairs > 0 && Audit.Issues.Count == 0 && errors.Length == 0,
                string.Join("\n", Audit.Issues.Take(8)) + (errors.Length == 0 ? "" : " Binding errors in bindings.log"));
            var label = stage == 29 ? "V4 WPF" : "Python stdio + WPF";
            Console.WriteLine($"PASS Stage {stage} {label} 144 DPI, pages={Pages.Count}, controls={Audit.Controls}, pairs={Audit.Pairs}, " +
                $"overflows={Audit.Overflows}, overlaps={Audit.Overlaps}, clips={Audit.Clips}, bindings={report.binding_errors}");
        }
    }

    private static async Task RenderStage29Async(string folder)
    {
        static void Require(bool condition, string label)
        {
            if (!condition) throw new InvalidDataException("Stage 29 WPF " + label);
        }

        var fixture = new M4OfflineFacade(Path.Combine(folder, "fixtures"));
        var previous = M4FacadeBridgeService.TestTransport.Value;
        M4FacadeBridgeService.TestTransport.Value = fixture.Send;
        using var trace = new BindingTrace();
        try
        {
            var opened = new List<string>();
            var vm = new L4WorkbenchViewModel(opened.Add);
            var panel = new L4Workbench { DataContext = vm };
            const double scale = 1.5;
            VisualTreeHelper.SetRootDpi(panel, new DpiScale(scale, scale));
            T Get<T>(string name) where T : FrameworkElement =>
                panel.FindName(name) as T ?? throw new InvalidOperationException("Missing L4 control " + name);
            var snapshots = new PanelSnapshots(panel, folder);
            void Choose(string page) => Get<RadioButton>(page).IsChecked = true;
            void Edit(string input, string text) => Get<TextBox>(input).SetCurrentValue(TextBox.TextProperty, text);
            async Task Execute(string name)
            {
                var button = Get<Button>(name);
                Require(button.IsEnabled && button.Command is AsyncRelayCommand, name + " disabled " + vm.Status);
                await ((AsyncRelayCommand)button.Command!).ExecuteAsync();
                await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            }
            Task Capture(string name, int width, int height) => snapshots.Capture(name, width, height);

            await Capture("00-workbench", 1440, 900);
            await vm.DesignCommand.ExecuteAsync();
            Require(vm.CanExport && vm.HasPreview, vm.Status);
            Choose("NormPage");
            await Capture("01-norm-inputs", 1280, 720);
            Require(Get<Button>("AdjudicateNorms").Command == vm.AdjudicateNormsCommand &&
                Get<Border>("NormConflictBanner").Visibility == Visibility.Collapsed, "initial controls");
            Edit("WorkWindInput", "14.5");
            Edit("ParkWindInput", "32");
            Get<ComboBox>("CorrosionInput").SetCurrentValue(Selector.SelectedValueProperty, "coastal");
            Edit("HeadroomInput", "2100");
            Edit("GuardHeightInput", "1300");
            Edit("StaticFactorInput", "1.6");
            Edit("NormQueryInput", "护栏高度 防脱轨 1.5倍静载");
            await Execute("AdjudicateNorms");
            await Capture("02-norm-limits", 1440, 900);
            Require(vm.NormContract is { Status: "PASS", Request: { WorkWindMS: 14.5, ParkWindMS: 32, CorrosionEnv: "coastal", HeadroomMm: 2100 } } &&
                    vm.CanExport && Get<TextBlock>("LocalPdfCount").Text == "9" && Get<TextBlock>("CatalogCount").Text == "9" &&
                    Get<ItemsControl>("GoverningLimits").Items.Count == 8 &&
                    vm.NormReview.Limits.Take(4).All(g => g.Source.Contains("业主加严")) &&
                    VisibleChildren<TextBlock>(Get<ItemsControl>("GoverningLimits")).Any(t => t.Text.Contains("1300")) &&
                    VisibleChildren<TextBlock>(Get<ItemsControl>("GoverningLimits")).Any(t => t.Text == "必须满足"),
                "governing limits " + vm.Status);
            Choose("HitsTab");
            await Capture("02b-rag-hits", 1120, 810);
            Require(Get<ItemsControl>("RagHits").Items.Count >= 2 &&
                    VisibleChildren<TextBlock>(Get<ItemsControl>("RagHits")).Any(t => t.Text.Contains("相关性")),
                "RAG hits " + vm.Status);
            Choose("PacksTab");
            await Capture("03-standard-packs", 1280, 720);
            Require(Get<ItemsControl>("StandardPacks").Items.Count == 18 &&
                VisibleChildren<TextBlock>(Get<ItemsControl>("StandardPacks")).Count(t => t.Text.Contains("目录核验")) == 9,
                "18 visible pack rows");
            await Capture("04-packs-compact", 760, 600);
            Choose("TraceTab");
            await Capture("05-trace", 1040, 760);
            var clauseRows = Get<ItemsControl>("ClauseTrace");
            var traceText = VisibleChildren<TextBlock>(clauseRows).Select(t => t.Text).ToArray();
            Require(clauseRows.Items.Count == vm.NormContract!.ClauseTraceability.Length &&
                    traceText.Count(t => t == "业主加严") == 4 &&
                    traceText.Any(t => t.Contains("1300 mm") && t.Contains("原基线 1200 mm")) &&
                    traceText.Count(t => t == "卸载后无残余变形") == 1, "clause trace and owner overrides");
            Choose("LimitsTab");
            Edit("GuardHeightInput", "1199");
            Edit("StaticFactorInput", "1.4");
            await Execute("AdjudicateNorms");
            await Capture("06-conflict", 1280, 720);
            var red = Get<Border>("NormConflictBanner");
            Require(vm.NormContract is { Status: "CONFLICT_BLOCKED", Conflicts.Length: 2 } &&
                    vm.NormReview.Limits.Take(2).Select(g => g.Key).ToHashSet().SetEquals(["guard_height_mm", "static_load_factor"]) &&
                    red.Visibility == Visibility.Visible && red.Background is SolidColorBrush { Color: { R: 180, G: 35, B: 43 } } &&
                    VisibleChildren<TextBlock>(red).Any(t => t.Text.Contains("CONFLICT_ILLEGAL_RELAXATION") &&
                        t.Text.Contains("禁止突破国标底线")) && !Get<Button>("ExportProduction").IsEnabled,
                "red blocking banner");
            await Capture("07-conflict-compact", 760, 600);
            fixture.HistoricalHeadroomWaiver = true;
            Edit("HeadroomInput", "2250");
            Edit("OverridesInput", "no_residual_deformation=false\ndynamic_load_factor=1.35");
            await Execute("AdjudicateNorms");
            await Capture("07b-conflict-waiver", 1024, 720);
            var amber = Get<Border>("NormWaiverBanner");
            Require(vm.NormContract is { Status: "CONFLICT_BLOCKED", Conflicts.Length: 3, Waivers.Length: 1 } &&
                    red.Visibility == Visibility.Visible && amber.Visibility == Visibility.Visible &&
                    VisibleChildren<TextBlock>(red).Any(t => t.Text.Contains("1199 mm") && t.Text.Contains("1.4×")) &&
                    !vm.CanExport, "combined conflict and waiver");
            Edit("GuardHeightInput", "");
            Edit("StaticFactorInput", "");
            Edit("OverridesInput", "");
            await Execute("AdjudicateNorms");
            await Capture("08-waiver", 1120, 840);
            Require(red.Visibility == Visibility.Collapsed && amber.Visibility == Visibility.Visible &&
                    amber.Background is SolidColorBrush { Color: { R: 255, G: 241, B: 206 } } &&
                    VisibleChildren<TextBlock>(amber).Any(t => t.Text.Contains("人工签字豁免")) && !vm.CanExport,
                "amber waiver banner");
            fixture.HistoricalHeadroomWaiver = false;
            Edit("HeadroomInput", "2180");
            Edit("NormQueryInput", "未收录的关键字");
            Choose("HitsTab");
            await Execute("AdjudicateNorms");
            await Capture("08b-no-hits", 960, 720);
            Require(vm.NormReview.NoHits && VisibleChildren<TextBlock>(Get<Border>("NormDetails"))
                    .Any(t => t.Text.Contains("没有命中条款")), "empty RAG result");
            Edit("WorkWindInput", "13.8");
            Edit("ParkWindInput", "30");
            Get<ComboBox>("CorrosionInput").SetCurrentValue(Selector.SelectedValueProperty, "inland");
            Edit("HeadroomInput", "2180");
            Edit("NormQueryInput", "护栏高度 防脱轨 1.5倍静载 10.9S高强螺栓");
            await Execute("AdjudicateNorms");
            Choose("ProductionPage");
            await Capture("09-production-pending", 1280, 720);
            Button[] FileButtons() => VisibleChildren<Button>(Get<ItemsControl>("DeliveryFiles")).ToArray();
            Require(amber.Visibility == Visibility.Collapsed && vm.CanExport && FileButtons().Length == 4 &&
                    FileButtons().All(b => !b.IsEnabled), "pending files");
            await Execute("ExportProduction");
            await Capture("10-production", 1440, 900);
            var checks = Get<ItemsControl>("FactoryChecks");
            var modules = Get<ItemsControl>("SafetyModules");
            Require(checks.Items.Count == 5 && modules.Items.Count == 4 && FileButtons().All(b => b.IsEnabled) &&
                    VisibleChildren<TextBlock>(checks).Count(t => t.Text == "通过") == 5 &&
                    VisibleChildren<TextBlock>(checks).Any(t => t.Text.Contains("预测无残余变形，待卸载实测")) &&
                    VisibleChildren<TextBlock>(checks).Any(t => t.Text.Contains("余量 30%")) &&
                    VisibleChildren<TextBlock>(modules).Any(t => t.Text.Contains("IP65")) &&
                    Get<TextBlock>("OverallVerdict").Text == "5 / 5 通过", "factory checks and file buttons " + vm.Status);
            foreach (var button in FileButtons()) button.Command.Execute(null);
            Require(opened.Count == 4 && opened.All(p => File.Exists(p) || Directory.Exists(p)) &&
                    opened.Select(ResearchScope.NeutralText).SequenceEqual(vm.DeliveryFiles.Select(f => f.DisplayPath)), "file bindings");
            await Capture("11-production-compact", 760, 600);
            fixture.EditResponse = (command, result) =>
            {
                if (command != "export-delivery") return;
                result["factory_checks"]!["overall_pass"] = false;
                result["factory_checks"]!["static_1_5x"]!["no_residual_deformation"] = false;
                result["factory_checks"]!["static_1_5x"]!["passed"] = false;
                result["manufacturing_pack"]!["cut_list_csv"] = "missing/cut_list.csv";
            };
            await Execute("ExportProduction");
            await Capture("12-production-failure", 1000, 780);
            Require(VisibleChildren<TextBlock>(checks).Count(t => t.Text == "未通过") == 1 &&
                    vm.Status.Contains("回放核验通过") && vm.Status.Contains("出厂校核　未通过") &&
                    FileButtons().Count(b => b.IsEnabled) == 3 && !FileButtons()[0].IsEnabled, "failed static test or missing file");
            fixture.EditResponse = (_, result) =>
            {
                result["factory_checks"]!["overall_pass"] = false;
                result["factory_checks"]!["weld_gb50661"]!["stress_util"] = null;
                result["factory_checks"]!["weld_gb50661"]!["passed"] = false;
                result["manufacturing_pack"] = System.Text.Json.Nodes.JsonNode.Parse("""
                    {"schema":"V4-MFG-PACK-1","status":"NOT_PROVIDED","engineering_release":false}
                    """);
            };
            await Execute("ExportProduction");
            await Capture("13-production-incomplete", 1060, 780);
            Require(VisibleChildren<TextBlock>(checks).Count(t => t.Text == "资料不足") == 1 &&
                    vm.Status.Contains("出厂校核　资料不足") && vm.FactoryColor == "#875214" &&
                    FileButtons().Count(b => b.IsEnabled) == 1 && FileButtons()[3].IsEnabled, "incomplete evidence or missing pack");
            snapshots.Verify(29, trace);
        }
        finally
        {
            M4FacadeBridgeService.TestTransport.Value = previous;
        }
    }
}
