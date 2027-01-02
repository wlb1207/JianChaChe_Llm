using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using LlmWpfPrototype;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;
using LlmWpfPrototype.Views;

internal static partial class M4RenderChecks
{
    internal static async Task RunIsolatedAsync(int stage)
    {
        if (stage is not (29 or 30 or 31)) throw new ArgumentOutOfRangeException(nameof(stage));
        var executable = Environment.ProcessPath ?? throw new InvalidOperationException("Missing test host.");
        var start = new ProcessStartInfo(executable)
        {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = System.Text.Encoding.UTF8, StandardErrorEncoding = System.Text.Encoding.UTF8
        };
        if (Path.GetFileNameWithoutExtension(executable).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
            start.ArgumentList.Add(typeof(M4RenderChecks).Assembly.Location);
        start.ArgumentList.Add($"--stage{stage}");
        start.Environment["JC_M4_OFFLINE"] = stage == 29 ? "1" : "0";
        start.Environment["JC_RAG_ISOLATED_CAD"] = "1";
        start.Environment["JC_DISABLE_WEB_FALLBACK"] = "1";
        start.Environment["JC_USER_DATA_ROOT"] = AppPaths.RequireWorkPath(Path.Combine(
            AppPaths.TempDirectory, $"isolated-stage{stage}-{Guid.NewGuid():N}"));
        using var child = Process.Start(start) ?? throw new InvalidOperationException($"Missing Stage {stage} process.");
        var output = child.StandardOutput.ReadToEndAsync();
        var errors = child.StandardError.ReadToEndAsync();
        await child.WaitForExitAsync();
        var report = await output;
        Console.Write(report);
        var diagnostic = await errors;
        if (child.ExitCode != 0 || !report.Contains($"PASS Stage {stage} ", StringComparison.Ordinal))
            throw new InvalidOperationException($"Stage {stage} failed. " + diagnostic);
    }

    internal static void RunStage29()
    {
        var folder = AppPaths.RequireWorkPath(Path.Combine(AppPaths.TempDirectory, "stage29-" + Guid.NewGuid().ToString("N")[..8]));
        Directory.CreateDirectory(folder);
        RunOnSta(() => RenderStage29Async(folder));
    }

    // Horizontal scrolling is disabled in the workbench. Inspect actual child bounds too,
    // otherwise ScrollableWidth alone can miss a cropped button caption or a clipped row.
    private static int CheckLayout(L4Workbench panel, string page)
    {
        var checkedCount = 0;
        void Check(DependencyObject parent)
        {
            if (parent is UIElement { Visibility: not Visibility.Visible }) return;
            if (parent is FrameworkElement element && element is Button or CheckBox or TextBlock or TextBox or ComboBox)
            {
                var bounds = element.TransformToAncestor(panel).TransformBounds(new Rect(element.RenderSize));
                var clip = LayoutInformation.GetLayoutClip(element)?.Bounds;
                if (bounds.Left < -1 || bounds.Right > panel.ActualWidth + 1 ||
                    clip is { } c && (c.Width < element.ActualWidth - 1 || c.Height < element.ActualHeight - 1))
                    throw new InvalidOperationException($"{page} clipped {element.GetType().Name} {element.Name} " +
                        $"{(element as TextBlock)?.Text ?? (element as Button)?.Content} at {bounds}, clip={clip}");
                checkedCount++;
            }
            for (var i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
                Check(VisualTreeHelper.GetChild(parent, i));
        }
        Check(panel);
        if (checkedCount > 0)
        {
            var cards = new List<Rect>();
            foreach (var name in new[] { "Inputs", "Center", "Evidence" })
                foreach (var card in ((StackPanel)panel.FindName(name)).Children.OfType<Border>())
                {
                    if (card.Visibility != Visibility.Visible || card.ActualHeight < 1) continue;
                    var rect = card.TransformToAncestor(panel).TransformBounds(new Rect(card.RenderSize));
                    if (cards.Any(other => other.IntersectsWith(rect)))
                        throw new InvalidOperationException($"{page} overlapping cards in {name} at {rect}");
                    cards.Add(rect);
                }
        }
        return checkedCount;
    }

    public static void Run(string directory, string dxf, bool full)
    {
        var folder = AppPaths.RequireWorkPath(Path.GetFullPath(directory));
        Directory.CreateDirectory(folder);
        var temp = Path.Combine(folder, "preview-" + Guid.NewGuid().ToString("N")[..8]);
        Directory.CreateDirectory(temp);
        Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", "1");
        Environment.SetEnvironmentVariable("JC_USER_DATA_ROOT", temp);
        Environment.SetEnvironmentVariable("JC_CUSTOM_MATERIALS_PATH", Path.Combine(temp, "materials.json"));
        EngineeringDatabaseService.AmbientOverrideForTests = new(Path.Combine(temp, "preview.db"), autoSeedOnInit: false);
        RunOnSta(() => RenderAsync(folder, temp, dxf, full));
    }

    private static void RunOnSta(Func<Task> render)
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                var app = App.CreateOfflineRenderHost();
                app.InitializeComponent();
                app.DispatcherUnhandledException += (_, args) =>
                {
                    failure = args.Exception;
                    args.Handled = true;
                    app.Shutdown(2);
                };
                app.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle, new Action(async () =>
                {
                    try { await render(); }
                    catch (Exception ex) { failure = ex; }
                    finally { app.Shutdown(failure is null ? 0 : 1); }
                }));
                app.Run();
            }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure is not null) throw new InvalidOperationException("L4 WPF render failed", failure);
    }

    private static async Task RenderAsync(string folder, string temp, string dxf, bool full)
    {
        var fixture = dxf == "--offline" ? new M4OfflineFacade(temp) : null;
        if (fixture is not null)
        {
            M4FacadeBridgeService.TestTransport.Value = fixture.Send;
            dxf = fixture.Dxf;
            full = false;
        }
        PresentationTraceSources.Refresh();
        var trace = PresentationTraceSources.DataBindingSource;
        trace.Switch.Level = SourceLevels.Error;
        using var stream = new StringWriter();
        using var capture = new TextWriterTraceListener(stream);
        trace.Listeners.Add(capture);
        var win = MainWindow.CreateOfflinePreview(temp);
        var root = (FrameworkElement)win.Content;
        var vm = (MainViewModel)win.DataContext;
        var panel = (L4Workbench)win.FindName("L4Surface");
        var scroll = (ScrollViewer)panel.FindName("Scroller");
        var l4 = vm.L4;
        object? comparison = null;
        var pages = new List<object>();
        T Control<T>(string name) where T : FrameworkElement =>
            panel.FindName(name) as T ?? throw new InvalidOperationException("Missing control " + name);
        async Task Render(string name, int width, int height, bool bottom = false, double offset = 0, string? focus = null)
        {
            var size = new Size(width, height);
            root.Measure(size);
            root.Arrange(new Rect(size));
            root.UpdateLayout();
            if (bottom) scroll.ScrollToEnd(); else scroll.ScrollToHome();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            root.UpdateLayout();
            if (focus is not null)
                scroll.ScrollToVerticalOffset(Control<FrameworkElement>(focus).TranslatePoint(new Point(), Control<Grid>("Columns")).Y - 8);
            else if (bottom) scroll.ScrollToEnd();
            else if (offset > 0) scroll.ScrollToVerticalOffset(offset);
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            root.UpdateLayout();
            const double scale = 1.5;
            var bmp = new RenderTargetBitmap((int)(width * scale), (int)(height * scale),
                scale * 96, scale * 96, PixelFormats.Pbgra32);
            var backdrop = new DrawingVisual();
            using (var dc = backdrop.RenderOpen())
                dc.DrawRectangle(win.Background, null, new Rect(size));
            bmp.Render(backdrop);
            bmp.Render(root);
            var png = new PngBitmapEncoder();
            png.Frames.Add(BitmapFrame.Create(bmp));
            using var file = File.Create(Path.Combine(folder, name + ".png"));
            png.Save(file);
            var checkedControls = CheckLayout(panel, name);
            pages.Add(new { name, width, height, pixels = new[] { bmp.PixelWidth, bmp.PixelHeight },
                controls_checked = checkedControls, horizontal_overflow = scroll.ScrollableWidth, scroll_offset = scroll.VerticalOffset });
            if (scroll.ScrollableWidth > 0.1) throw new InvalidOperationException("Horizontal overflow on " + name);
        }

        try
        {
            await Render("01-home", 1440, 1060);
            if (!win.Title.Contains("engineering_release: false") ||
                ((System.Windows.Controls.Button)win.FindName("OpenL4Design")).Command != l4.OpenCommand)
                throw new InvalidOperationException("Missing main window L4 entry or research scope");
            await l4.OpenCommand.ExecuteAsync();
            if (!l4.IsOpen || l4.PanelStatus != "CALIBRATING" || l4.AfterCurve.Count == 0)
                throw new InvalidDataException(l4.Status);
            if (fixture is not null) await Render("01b-standard", 1440, 1040);
            var demo = Path.GetDirectoryName(Path.GetFullPath(dxf))!;
            var envelopePath = Path.Combine(demo, "section", "envelope.json");
            if (File.Exists(envelopePath))
            {
                using var envelope = JsonDocument.Parse(File.ReadAllBytes(envelopePath));
                l4.SectionName = envelope.RootElement.GetProperty("name").GetString()!;
            }
            await l4.ImportSectionFileAsync(Path.GetFullPath(dxf));
            if (!l4.HasPreview || !l4.SectionNote.Contains("1 处障碍") || l4.DesignCommand.CanExecute(null) ||
                !l4.CanConfirmSection || l4.HasDesign) throw new InvalidDataException(l4.Status);
            await Render("02-section", 1440, 1060);
            if (fixture is not null)
            {
                await l4.ImportSectionFileAsync(fixture.Raster);
                if (l4.CanConfirmSection || !l4.CanEnterManually || l4.HasPreview)
                    throw new InvalidOperationException("Raster input bypassed the manual gate.");
                await Render("02b-raster", 1280, 930);
                l4.ManualSectionCommand.Execute(null);
                await Render("02b-manual", 1280, 930);
                await l4.ImportSectionFileAsync(fixture.Vector);
                await Render("02c-vector", 1440, 1060);
                if (!l4.CanConfirmSection || fixture.Searches != 0 ||
                    ((Button)panel.FindName("ConfirmSection")).Command != l4.ConfirmSectionCommand)
                    throw new InvalidOperationException("Missing manual review button or automatic design.");
                await l4.ConfirmSectionCommand.ExecuteAsync();
                l4.Instruction = "保持登车接口不变，RHS_50x80x4 断货，减重优先。";
                await l4.SteeringCommand.ExecuteAsync();
                if (!l4.CanExport || !l4.ShowRedesignBadge || l4.SearchTimeline.Count != 4 ||
                    l4.AssemblyFiles.Any(x => !x.OpenCommand.CanExecute(null)))
                    throw new InvalidDataException(l4.Status + l4.DiffText);
                await Render("02d-redesign", 1440, 1020, bottom: true);
                var timeline = (ScrollViewer)panel.FindName("TraceScroller");
                timeline.ScrollToBottom();
                await Render("02e-later-rounds", 1440, 1020);
                timeline.ScrollToHome();
                var paths = (Expander)panel.FindName("AssemblyPathList");
                paths.IsExpanded = true;
                await Render("02f-paths", 1440, 1200);
                paths.IsExpanded = false;
            }
            if (full)
            {
                await l4.ConfirmSectionCommand.ExecuteAsync();
                if (!l4.CanExport || !l4.ResultText.Contains("132 个工况"))
                    throw new InvalidDataException(l4.Status + l4.ResultText);
                l4.Instruction = "保持登车接口不变，RHS_50x80x4 断货，减重优先。";
                await l4.SteeringCommand.ExecuteAsync();
                if (!l4.CanExport || !l4.DiffText.Contains("RHS_50x80x5"))
                    throw new InvalidDataException(l4.Status + l4.DiffText);
                await l4.CadCommand.ExecuteAsync();
                if (l4.CadNote.Length == 0) throw new InvalidDataException(l4.Status);
                await l4.JointCommand.ExecuteAsync();
                if (!l4.JointNote.Contains("dfm_bolted_splice_flange")) throw new InvalidDataException(l4.Status);
                await l4.ExportCommand.ExecuteAsync();
                if (!l4.HasBundle) throw new InvalidDataException(l4.Status);
                await l4.VerifyCommand.ExecuteAsync();
                if (!l4.ReplayNote.Contains("9/9")) throw new InvalidDataException(l4.Status);
                var cliRun = Path.Combine(demo, "run.json");
                if (File.Exists(cliRun))
                {
                    using var baseline = JsonDocument.Parse(File.ReadAllBytes(cliRun));
                    using var result = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(l4.BundleFolder, "design.json")));
                    var expected = baseline.RootElement;
                    var computed = result.RootElement;
                    var selected = computed.GetProperty("selected_design_id").GetString();
                    var envelopeHash = computed.GetProperty("envelope").GetProperty("envelope_sha256").GetString();
                    var eventsHash = computed.GetProperty("evolution_panel").GetProperty("events_sha256").GetString();
                    var provenance = computed.GetProperty("provenance").Clone();
                    if (expected.GetProperty("selected_id").GetString() != selected ||
                        expected.GetProperty("events_sha256").GetString() != eventsHash ||
                        expected.GetProperty("envelope_sha256").GetString() != envelopeHash ||
                        provenance.GetProperty("engineering_release").GetBoolean() || !l4.HasDampingWarning)
                        throw new InvalidOperationException("Different CLI and WPF results or missing damping warning");
                    foreach (var field in new[] { "structural_graph_sha256", "geometry_sha256", "physics_sha256", "evidence_sha256" })
                        if (expected.GetProperty("provenance").GetProperty(field).GetString() != provenance.GetProperty(field).GetString())
                            throw new InvalidOperationException($"CLI/WPF discrepancy in {field}");
                    comparison = new { matched = true, selected, envelope_sha256 = envelopeHash,
                        events_sha256 = eventsHash, provenance, damping_warning = l4.DampingWarning };
                }
            }
            await Render("03-full", 1580, 1080);
            await Render("04-narrow", 960, 967);
            await Render("05-evidence", 960, 938, bottom: true);
            await Render("06-compact", 760, 847);
            await Render("06b-compact-results", 760, 1015, offset: 706);
            if (fixture is not null)
            {
                var evidence = (FrameworkElement)panel.FindName("Evidence");
                var columns = (Grid)panel.FindName("Columns");
                await Render("06c-compact-delivery", 760, 950, offset: evidence.TranslatePoint(new Point(), columns).Y);
            }
            await Render("07-compact-end", 760, 960, bottom: true);
            ((Expander)panel.FindName("LoadOptions")).IsExpanded = true;
            await Render("08-inputs", 1580, 1180);
            if (fixture is not null)
            {
                Control<Expander>("LoadOptions").IsExpanded = false;
                var cad = Control<Button>("BuildSwDual");
                var shell = Control<Button>("RunSubmodel");
                var confirm = Control<Button>("ConfirmLive");
                var dismiss = Control<Button>("DismissLive");
                var notice = Control<Border>("LiveConfirmationPanel");
                var cancel = Control<Button>("CancelOperation");
                var blind = Control<CheckBox>("BlindToggle");
                var badge = Control<Border>("BlindBadge");
                var settings = Control<StackPanel>("StoreSettings");
                if (cad.Command != l4.BuildSwDualCommand || shell.Command != l4.RunSubmodelCommand ||
                    confirm.Command != l4.ConfirmLiveCommand || dismiss.Command != l4.DismissLiveCommand ||
                    cancel.Command != l4.CancelCommand || !cad.IsEnabled || !shell.IsEnabled ||
                    notice.Visibility != Visibility.Collapsed || blind.IsChecked != false || badge.Visibility != Visibility.Collapsed)
                    throw new InvalidOperationException("Missing live controls or invalid initial state.");
                var before = fixture.Calls.Count;
                cad.Command.Execute(null);
                await Render("08a-confirm-dual", 1440, 1040, focus: "NativeActions");
                if (notice.Visibility != Visibility.Visible || !confirm.IsEnabled || !dismiss.IsEnabled ||
                    cad.IsEnabled || shell.IsEnabled || !l4.LiveDetail.Contains("CAD") || fixture.Calls.Count != before)
                    throw new InvalidOperationException("CAD started without confirmation or missing confirmation panel.");
                dismiss.Command.Execute(null);
                if (l4.HasLiveConfirmation || fixture.Calls.Count != before) throw new InvalidOperationException("Dismissal started CAD.");
                cad.Command.Execute(null);
                await l4.ConfirmLiveCommand.ExecuteAsync();
                await Render("08b-dual-readback", 1190, 1170, focus: "DualAssemblyCard");
                if (!l4.AssemblyFiles[0].FileLabel.Contains("Rebuilt") || l4.InterferenceReadings.Count != 2 ||
                    notice.Visibility != Visibility.Collapsed) throw new InvalidOperationException(l4.Status);

                shell.Command.Execute(null);
                await Render("08c-confirm-shell", 760, 870, focus: "NativeActions");
                if (!l4.LiveDetail.Contains("SHELL181") || !confirm.IsEnabled || notice.Visibility != Visibility.Visible)
                    throw new InvalidOperationException("Missing shell confirmation.");
                var entered = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                using var resume = new ManualResetEventSlim();
                fixture.OnNativeDispatch = _ =>
                {
                    entered.SetResult();
                    if (!resume.Wait(TimeSpan.FromSeconds(45))) throw new TimeoutException("UI did not release fixture.");
                };
                var running = l4.ConfirmLiveCommand.ExecuteAsync();
                try
                {
                    await entered.Task.WaitAsync(TimeSpan.FromSeconds(10));
                    await Render("08d-busy", 1150, 900, focus: "NativeActions");
                    if (cad.IsEnabled || shell.IsEnabled || confirm.IsEnabled || blind.IsEnabled ||
                        cancel.Visibility != Visibility.Visible || !cancel.IsEnabled || !l4.LiveRunning)
                        throw new InvalidOperationException("Live lock or cancel control is ineffective.");
                    cancel.Command.Execute(null);
                    await Render("08e-cancelling", 760, 850, focus: "NativeActions");
                    if (!l4.LiveRunning || !l4.Status.Contains("安全退出") || cad.IsEnabled || shell.IsEnabled)
                        throw new InvalidOperationException("Cancellation released live lock early.");
                }
                finally { resume.Set(); await running; fixture.OnNativeDispatch = null; }
                if (!cad.IsEnabled || !shell.IsEnabled || l4.JointReadings.Count != 0)
                    throw new InvalidOperationException("Stale shell results or live buttons did not recover.");
                shell.Command.Execute(null);
                await l4.ConfirmLiveCommand.ExecuteAsync();
                Control<Expander>("ShellEvidence").IsExpanded = true;
                await Render("08f-joint-evidence", 1450, 1170, focus: "NativeActions");
                if (Control<ItemsControl>("JointResults").Items.Count != 3 || !l4.HasSubmodelEvidence ||
                    !l4.SubmodelNote.Contains("Miner 损伤 3/3") || l4.JointReadings.Any(r => r.Cycles != "1"))
                    throw new InvalidOperationException(l4.Status);
                Control<Expander>("ShellEvidence").IsExpanded = false;
                fixture.EditResponse = (command, receipt) =>
                {
                    if (command == "build-sw-dual") receipt.Remove("dual_assembly_paths");
                    if (command != "run-submodel") return;
                    var rows = receipt["reports"]!.AsArray();
                    rows.RemoveAt(2);
                    foreach (var row in rows) row!["assessment"]!.AsObject().Remove("welded_fatigue");
                    receipt["coverage_complete"] = false;
                    receipt["excluded_joints"] = System.Text.Json.Nodes.JsonNode.Parse(
                        """[{"joint_id":"m4_j03","reason":"缺少节点边界条件"}]""");
                };
                cad.Command.Execute(null);
                await l4.ConfirmLiveCommand.ExecuteAsync();
                shell.Command.Execute(null);
                await l4.ConfirmLiveCommand.ExecuteAsync();
                fixture.EditResponse = null;
                await Render("08g-incomplete", 885, 1040, focus: "NativeActions");
                if (l4.HasAssemblyPaths || !l4.AssemblyNote.Contains("尚未返回") ||
                    !l4.SubmodelNote.Contains("缺少节点边界条件")) throw new InvalidOperationException("Missing incomplete evidence notice.");

                fixture.UnknownClauses = ["额外增加一层检修平台", "请为所有连接件预留与现场既有管线、支架和后续维护通道相匹配的净距"];
                l4.Instruction = string.Join("，", fixture.UnknownClauses.Prepend("减重优先"));
                await l4.SteeringCommand.ExecuteAsync();
                await Render("08h-clause-warning", 1240, 1040, focus: "ClauseWarning");
                await Render("08i-compact-warning", 760, 900, focus: "InstructionInput");
                var warning = Control<Border>("ClauseWarning");
                if (warning.Visibility != Visibility.Visible || Control<Border>("AutoRedesignBadge").Visibility != Visibility.Collapsed ||
                    warning.Background is not SolidColorBrush { Color: { R: 255, G: 242, B: 191 } } ||
                    !Control<ItemsControl>("ClauseList").Items.Cast<string>().SequenceEqual(fixture.UnknownClauses))
                    throw new InvalidOperationException("Missing yellow warning or clauses.");
                fixture.EditResponse = (_, data) => data["decision_status"] = "UNRECOGNIZED_CLAUSES";
                await l4.SteeringCommand.ExecuteAsync();
                await Render("08i2-refusal", 1175, 960, focus: "InstructionInput");
                if (warning.Visibility != Visibility.Visible || cad.IsEnabled || shell.IsEnabled ||
                    !Control<TextBlock>("DiffCard").Text.Contains("未更新") || !l4.CanSteer || l4.CanExport)
                    throw new InvalidOperationException("Refused steering enabled delivery.");
                fixture.EditResponse = null;
                fixture.UnknownClauses = [];
                l4.Instruction = "减重优先";
                await l4.SteeringCommand.ExecuteAsync();
                var storeToggle = Control<CheckBox>("StoreToggle");
                storeToggle.SetCurrentValue(ToggleButton.IsCheckedProperty, true);
                if (!l4.UsePersistentStore || !l4.PersistentStorePath.EndsWith("evolution.json"))
                    throw new InvalidOperationException("Store opt-in did not set a stable path.");
                Control<TextBox>("StorePath").SetCurrentValue(TextBox.TextProperty, fixture.Store);
                await l4.ConfirmSectionCommand.ExecuteAsync();
                await Render("08j-persistent", 1230, 1060, focus: "EvolutionCard");
                if (settings.Visibility != Visibility.Visible || warning.Visibility != Visibility.Collapsed ||
                    Control<TextBlock>("SampleCount").Text != "128" || Control<TextBlock>("SkillCount").Text != "17" ||
                    Control<TextBlock>("BoundaryCount").Text != "0")
                    throw new InvalidOperationException("Missing persistent counters or stale warning.");
                fixture.EditResponse = M4OfflineFacade.UseQueryCounts;
                await l4.ConfirmSectionCommand.ExecuteAsync();
                await Render("08j2-query-counts", 890, 940, focus: "EvolutionCard");
                if (Control<TextBlock>("SampleCount").Text != "—" || Control<TextBlock>("SkillCount").Text != "6" ||
                    Control<TextBlock>("BoundaryCount").Text != "2" || !l4.CountNote.Contains("恢复 9"))
                    throw new InvalidOperationException("Query counters misrepresented as a cumulative journal.");
                fixture.EditResponse = null;
                blind.SetCurrentValue(ToggleButton.IsCheckedProperty, true);
                await l4.ConfirmSectionCommand.ExecuteAsync();
                await Render("08k-blind", 1440, 1040, focus: "EvolutionCard");
                await Render("08l-compact-blind", 760, 880, focus: "EvolutionCard");
                if (!l4.BlindIsolation || !l4.HasDesign || l4.UsePersistentStore || badge.Visibility != Visibility.Visible ||
                    settings.Visibility != Visibility.Collapsed || Control<TextBlock>("SampleCount").Text != "—")
                    throw new InvalidOperationException("Cross-session controls visible in blind mode.");
                blind.SetCurrentValue(ToggleButton.IsCheckedProperty, false);
                await l4.ConfirmSectionCommand.ExecuteAsync();
            }
            if (full || fixture is not null)
            {
                l4.Mass += 1;
                if (l4.CanExport || l4.HasBundle || !l4.CanSteer) throw new InvalidOperationException("Stale weights");
                l4.Rails = 4;
                if (l4.HasDesign || l4.HasPreview || l4.CanExport) throw new InvalidOperationException("Stale design");
            }
            l4.CloseCommand.Execute(null);
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            if (l4.IsOpen) throw new InvalidOperationException("L4 workspace remained open");
            if (fixture is not null)
            {
                var lab = new SectionLabWindow(null, autoCalculateExample: false);
                try
                {
                    root = (FrameworkElement)lab.Content;
                    panel = (L4Workbench)lab.FindName("LabWorkbench");
                    scroll = (ScrollViewer)panel.FindName("Scroller");
                    await Render("09-lab", 1440, 940);
                    await Render("09b-lab-min", 1040, 750);
                    var count = fixture.Searches;
                    var workbench = (L4WorkbenchViewModel)panel.DataContext;
                    await workbench.ImportSectionFileAsync(fixture.Vector);
                    await Render("10-lab-review", 1320, 1020);
                    if (panel.Visibility != Visibility.Visible || !workbench.CanConfirmSection || fixture.Searches != count)
                        throw new InvalidOperationException("Section lab review was hidden or skipped.");
                    fixture.LegacyOnly = true;
                    await workbench.ImportSectionFileAsync(fixture.Dxf);
                    await workbench.ConfirmSectionCommand.ExecuteAsync();
                    if (!workbench.CanExport || workbench.SearchTimeline.Count != 0 || workbench.HasAssemblyPaths ||
                        workbench.ShowRedesignBadge) throw new InvalidOperationException("Invalid legacy display.");
                    await Render("11-legacy", 1440, 1040);
                    if (Control<TextBlock>("SampleCount").Text != "—" || Control<TextBlock>("SkillCount").Text != "—" ||
                        Control<TextBlock>("BoundaryCount").Text != "—")
                        throw new InvalidOperationException("Invented counters in legacy receipt.");
                    fixture.LegacyOnly = false;
                    count = fixture.Searches;
                    var samples = new L4WorkbenchViewModel(null, fixture.SampleDirectory);
                    panel.DataContext = samples;
                    await samples.OpenCommand.ExecuteAsync();
                    await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
                    if (Control<Button>("SampleBox").Command != samples.LoadBoxSampleCommand ||
                        Control<Button>("SampleRib").Command != samples.LoadRibSampleCommand)
                        throw new InvalidOperationException("Missing PDF example controls.");
                    await samples.LoadBoxSampleCommand.ExecuteAsync();
                    await Render("12-sample-box", 1440, 1040);
                    if (!samples.CanConfirmSection || samples.HasDesign) throw new InvalidOperationException(samples.Status);
                    await samples.LoadRibSampleCommand.ExecuteAsync();
                    await Render("13-sample-rib", 1040, 860);
                    if (!samples.CanConfirmSection || fixture.Searches != count) throw new InvalidOperationException(samples.Status);
                    samples = new L4WorkbenchViewModel(null, Path.Combine(temp, "missing"));
                    panel.DataContext = samples;
                    await samples.OpenCommand.ExecuteAsync();
                    await samples.LoadBoxSampleCommand.ExecuteAsync();
                    await Render("14-missing-sample", 1180, 910);
                    if (samples.HasDesign || samples.HasPreview || fixture.Searches != count)
                        throw new InvalidOperationException("Missing PDF started a search.");
                }
                finally { lab.Close(); }
            }
            capture.Flush();
            var issues = stream.ToString().Trim();
            if (issues.Length > 0)
            {
                File.WriteAllText(Path.Combine(folder, "bindings.log"), issues);
                throw new InvalidOperationException("Data binding errors detected");
            }
            File.WriteAllText(Path.Combine(folder, "render.json"), JsonSerializer.Serialize(new
            {
                engineering_release = false, full_command_flow = full, offline_receipts = fixture is not null,
                binding_errors = 0, layout_overflows = 0, card_overlaps = 0, dpi = 144, pages, comparison,
                sample_source = fixture is null ? null : Environment.GetEnvironmentVariable("JC_M4_SAMPLE_TEST_DIR") is { Length: > 0 }
                    ? "read_only_pdf_files_with_isolated_parser" : "fixture_files_with_isolated_parser",
                panel = l4.PanelStatus, evolution_points = l4.AfterCurve.Count, native_sessions = false
            }, new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine($"PASS WPF L4 render, pages={pages.Count}, dpi=144, bindings=0, overflows=0, full={full}");
        }
        finally
        {
            M4FacadeBridgeService.TestTransport.Value = null;
            trace.Listeners.Remove(capture);
            win.Close();
        }
    }
}
