using System.IO;
using System.Text;
using System.Windows;
using LlmWpfPrototype.Services;

namespace LlmWpfPrototype;

public partial class App : System.Windows.Application
{
    private static readonly string LogDirectory = AppPaths.LogsDirectory;
    private static readonly string StartupLogPath = Path.Combine(LogDirectory, "startup.log");

    private bool _offlineRenderHost;
    private bool _sectionLabHost;

    // WPF reads the process command line independently of the caller's Main(args).
    public static App CreateSectionLabHost() => new() { _sectionLabHost = true };

    /// <summary>Host the production BAML on a dedicated STA without interactive startup or network probes.</summary>
    public static App CreateOfflineRenderHost() => new()
    {
        _offlineRenderHost = true, ShutdownMode = ShutdownMode.OnExplicitShutdown
    };

    protected override void OnStartup(StartupEventArgs e)
    {
        AppPaths.InitializeProcessStorage();
        if (_offlineRenderHost)
        {
            base.OnStartup(e);
            return;
        }
        if (e.Args is ["--render-wave4b", var directory])
        {
            base.OnStartup(e);
            ShutdownMode = ShutdownMode.OnExplicitShutdown;
            Environment.SetEnvironmentVariable("JC_DISABLE_WEB_FALLBACK", "1");
            _ = RenderMainWindowAsync(directory, designCanvas: true);
            return;
        }
        Directory.CreateDirectory(LogDirectory);
        WriteStartupInfo("应用启动开始。");

        DispatcherUnhandledException += (_, args) =>
        {
            WriteStartupLog("未处理的界面异常", args.Exception);
            System.Windows.MessageBox.Show(
                $"程序启动或运行时发生异常。\n\n{args.Exception.Message}\n\n详细日志：{StartupLogPath}",
                "桥梁检查车智能设计",
                MessageBoxButton.OK,
                MessageBoxImage.Error);
            args.Handled = true;
            Shutdown(-1);
        };

        AppDomain.CurrentDomain.UnhandledException += (_, args) =>
        {
            if (args.ExceptionObject is Exception exception)
            {
                WriteStartupLog("未处理的应用域异常", exception);
            }
        };

        base.OnStartup(e);

        try
        {
            if (e.Args is ["--archive-results"])
            {
                // Offline access to receipts does not depend on CAD, the design
                // evidence package or initialization of the chat service.
                var archive = new Research.Paired.ArchiveWindow
                {
                    WindowStartupLocation = WindowStartupLocation.CenterScreen,
                    ShowInTaskbar = true
                };
                MainWindow = archive;
                ShutdownMode = ShutdownMode.OnMainWindowClose;
                archive.Show();
                return;
            }
            if (e.Args.Length == 2 && e.Args[0] == "--render-section-lab")
            {
                ShutdownMode = ShutdownMode.OnExplicitShutdown;
                _ = RenderLabAsync(e.Args[1]);
                return;
            }
            if (e.Args.Length == 2 && e.Args[0] == "--render-main-window")
            {
                ShutdownMode = ShutdownMode.OnExplicitShutdown;
                _ = RenderMainWindowAsync(e.Args[1]);
                return;
            }
            if (_sectionLabHost || e.Args.Contains("--section-lab") || Path.GetFileNameWithoutExtension(Environment.ProcessPath) == "桥车断面设计")
            {
                var lab = new SectionLabWindow();
                MainWindow = lab;
                ShutdownMode = ShutdownMode.OnMainWindowClose;
                lab.Show();
                return;
            }
            WriteStartupInfo("开始创建主窗口。");
            var window = new MainWindow();
            MainWindow = window;
            ShutdownMode = ShutdownMode.OnMainWindowClose;
            window.Show();
            WriteStartupInfo("主窗口已显示。");
        }
        catch (Exception ex)
        {
            WriteStartupLog("主窗口创建失败", ex);
            System.Windows.MessageBox.Show(
                $"主窗口创建失败。\n\n{ex.Message}\n\n详细日志：{StartupLogPath}",
                "桥梁检查车智能设计",
                MessageBoxButton.OK,
                MessageBoxImage.Error);
            Shutdown(-1);
        }
    }

    private async Task RenderLabAsync(string directory)
    {
        try
        {
            var lab = new SectionLabWindow();
            await lab.RenderVerification(directory);
            Shutdown(0);
        }
        catch (Exception ex)
        {
            WriteStartupLog("断面工作台离屏绘制失败", ex);
            File.WriteAllText(Path.Combine(directory, "error.txt"), ex.ToString());
            Shutdown(2);
        }
    }

    private sealed class PreviewNetworkMeter : System.Diagnostics.Tracing.EventListener
    {
        internal int Requests;
        protected override void OnEventSourceCreated(System.Diagnostics.Tracing.EventSource source)
        {
            if (source.Name == "System.Net.Http") EnableEvents(source, System.Diagnostics.Tracing.EventLevel.Informational);
        }
        protected override void OnEventWritten(System.Diagnostics.Tracing.EventWrittenEventArgs e)
        {
            if (e.EventName == "RequestStart") Interlocked.Increment(ref Requests);
        }
    }

    private async Task RenderMainWindowAsync(string directory, bool designCanvas = false)
    {
        try
        {
            using var meter = new PreviewNetworkMeter();
            var isolated = Path.Combine(directory, "preview", Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(isolated);
            Environment.SetEnvironmentVariable("JC_CUSTOM_MATERIALS_PATH", Path.Combine(isolated, "custom-materials.json"));
            Services.Database.EngineeringDatabaseService.AmbientOverrideForTests =
                new(Path.Combine(isolated, "engineering.db"), autoSeedOnInit: false);
            var window = LlmWpfPrototype.MainWindow.CreateOfflinePreview(isolated);
            var angles = await window.RenderVerification(directory, designCanvas);
            window.Close();
            if (meter.Requests != 0) throw new InvalidOperationException("离屏绘制出现网络请求。");
            if (designCanvas)
                File.WriteAllText(Path.Combine(directory, "render.json"), System.Text.Json.JsonSerializer.Serialize(new
                {
                    http = meter.Requests, mode = "Mock", width = 1920, height = 1200, pages = 5, angle_views = 2 * angles.Count, angles,
                    web_fallback_disabled = true, engineering_release = false, whole_vehicle_verified = false
                }));
            Shutdown(0);
        }
        catch (Exception ex)
        {
            Directory.CreateDirectory(directory);
            File.WriteAllText(Path.Combine(directory, "error.txt"), ex.GetType().Name + "\n" + ex.StackTrace);
            Shutdown(2);
        }
    }

    public static void WriteStartupInfo(string message)
    {
        var builder = new StringBuilder();
        builder.Append('[')
            .Append(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"))
            .AppendLine($"] {message}")
            .AppendLine();

        File.AppendAllText(StartupLogPath, builder.ToString(), Encoding.UTF8);
    }

    public static void WriteStartupLog(string title, Exception exception)
    {
        var builder = new StringBuilder();
        builder.Append('[')
            .Append(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss"))
            .AppendLine($"] {title}")
            .AppendLine(exception.ToString())
            .AppendLine();

        File.AppendAllText(StartupLogPath, builder.ToString(), Encoding.UTF8);
    }
}
