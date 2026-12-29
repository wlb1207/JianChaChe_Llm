using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using LlmWpfPrototype;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;
using LlmWpfPrototype.Views;

internal static class M4RenderChecks
{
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
                    try { await RenderAsync(folder, temp, dxf, full); }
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
        async Task Render(string name, int width, int height, bool bottom = false, double offset = 0)
        {
            var size = new Size(width, height);
            root.Measure(size);
            root.Arrange(new Rect(size));
            root.UpdateLayout();
            if (bottom) scroll.ScrollToEnd(); else scroll.ScrollToHome();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            root.UpdateLayout();
            if (bottom) scroll.ScrollToEnd();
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
            pages.Add(new { name, width, height, pixels = new[] { bmp.PixelWidth, bmp.PixelHeight },
                horizontal_overflow = scroll.ScrollableWidth, scroll_offset = scroll.VerticalOffset });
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
                binding_errors = 0, dpi = 144, pages, comparison,
                panel = l4.PanelStatus, evolution_points = l4.AfterCurve.Count, native_sessions = false
            }, new JsonSerializerOptions { WriteIndented = true }));
            Console.WriteLine($"PASS WPF L4 render, pages={pages.Count}, dpi=144, bindings=0, full={full}");
        }
        finally
        {
            M4FacadeBridgeService.TestTransport.Value = null;
            trace.Listeners.Remove(capture);
            win.Close();
        }
    }
}
