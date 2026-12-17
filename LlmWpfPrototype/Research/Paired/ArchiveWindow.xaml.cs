using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Media;
using Storage = LlmWpfPrototype.Services.Simulation.SolverResultArchive;

namespace LlmWpfPrototype.Research.Paired;

internal sealed partial class ArchiveWindow : Window
{
    private Storage.Entry[] records = [];
    private bool reading, retrying;
    private string? checking;

    internal ArchiveWindow()
    {
        InitializeComponent();
        Query.TextChanged += (_, _) => ApplyFilter();
        Which.SelectionChanged += (_, _) => ApplyFilter();
        Files.SelectionChanged += (_, _) => ShowSelection();
        Loaded += async (_, _) => { Query.Focus(); await RefreshAsync(); };
        Closing += (_, e) =>
        {
            if (!retrying) return;
            e.Cancel = true;
            Notice.Text = "正在归档，完成核验后可关闭窗口。";
        };
    }

    private async void RefreshClick(object sender, RoutedEventArgs e) => await RefreshAsync();

    private async Task RefreshAsync()
    {
        if (reading || retrying || checking != null) return;
        reading = true;
        Refresh.IsEnabled = Retry.IsEnabled = Verify.IsEnabled = false;
        Notice.Text = "正在读取本机记录…";
        try
        {
            var catalog = await Task.Run(Storage.ReadCatalogAsync);
            records = catalog.Items;
            Drive.Text = catalog.Wlb ? "WLB 已连接   F:" : "WLB 未连接或盘符不符";
            DriveBackground.Background = new SolidColorBrush(catalog.Wlb
                ? System.Windows.Media.Color.FromRgb(226, 238, 239) : System.Windows.Media.Color.FromRgb(255, 240, 217));
            Drive.Foreground = new SolidColorBrush(catalog.Wlb
                ? System.Windows.Media.Color.FromRgb(18, 100, 95) : System.Windows.Media.Color.FromRgb(130, 73, 16));
            var done = records.Where(x => !x.Pending).ToArray();
            var pending = records.Length - done.Length;
            Totals.Text = $"已归档 {done.Length:N0} 个文件，共 {done.Sum(x => x.Bytes) / 1073741824d:N2} GiB　｜　待归档 {pending:N0} 个"
                + (catalog.Unfinished > 0 ? $"　｜　历史清单还差 {catalog.Unfinished:N0} 个" : "")
                + (catalog.Skipped > 0 ? $"　｜　有 {catalog.Skipped} 份索引无法读取" : "");
            ApplyFilter();
        }
        catch (Exception ex)
        {
            Trace.TraceWarning("Archive catalog unavailable ({0}).", ex.GetType().Name);
            Drive.Text = "状态未知";
            Totals.Text = "无法刷新本机归档记录，请检查 E 盘和归档程序。";
            Notice.Text = "尚未确认文件状态。";
        }
        finally
        {
            reading = false;
            Refresh.IsEnabled = true;
            EnableChecks();
        }
    }

    private void ApplyFilter()
    {
        string[] terms = Query.Text.Split(' ', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        int state = Which.SelectedIndex;
        var rows = records.Where(r => (state == 0 || r.Pending == (state == 1)) && terms.All(r.Matches)).ToArray();
        string? selected = (Files.SelectedItem as Storage.Entry)?.Id;
        Files.ItemsSource = rows;
        Found.Text = $"共 {rows.Length:N0} 条";
        Files.SelectedItem = rows.FirstOrDefault(x => x.Id == selected) ?? rows.FirstOrDefault();
        if (Files.SelectedItem != null) Files.ScrollIntoView(Files.SelectedItem);
        ShowSelection();
    }

    private void EnableChecks()
    {
        CopyPath.IsEnabled = Open.IsEnabled = Files.SelectedItem is Storage.Entry;
        CopyPath.ToolTip = (Files.SelectedItem as Storage.Entry)?.Source;
        Verify.IsEnabled = Open.IsEnabled && !reading && !retrying && checking == null;
        Retry.IsEnabled = !reading && !retrying && checking == null && records.Any(r => r.Pending);
    }

    private void ShowSelection()
    {
        EnableChecks();
        if (Files.SelectedItem is not Storage.Entry item)
        {
            Paths.Text = records.Length == 0 ? "暂无归档记录。" : "没有符合当前筛选条件的文件。";
            Notice.Text = "";
            return;
        }
        Paths.Text = $"原路径　{item.Source}\n" +
            (item.Old.Length > 0 ? $"旧路径　{item.Old}\n" : "") +
            (item.Pending ? "归档位置　等待归档\n" : $"归档位置　{item.Target}\n") +
            $"SHA-256　{item.Sha256}";
        Paths.ScrollToHome();
        Notice.Text = checking == item.Id ? "正在从原路径读取整个文件并计算 SHA-256…" :
            retrying ? "正在补归档，完成后会刷新记录。请保持 WLB 连接。" :
            item.FileName != Path.GetFileName(item.Source) ? "列表采用可读的中文名。上方路径保留原文件名，便于旧程序访问。" :
            item.Pending ? "连接 WLB 后，点击右上方的“补归档”。" :
            item.Old.Length > 0 ? "“复制读取路径”会复制 E 盘路径，适用于不支持中文旧路径的读取器。" :
            "核验会从原路径读取文件，不会重新求解。";
    }

    private async void RetryClick(object sender, RoutedEventArgs e)
    {
        if (!Retry.IsEnabled || retrying || reading || checking != null) return;
        retrying = true;
        Refresh.IsEnabled = Retry.IsEnabled = Verify.IsEnabled = false;
        Retry.Content = "正在归档…";
        Notice.Text = "正在核验并归档 E 盘待处理文件。请保持 WLB 连接。";
        string message;
        try
        {
            message = await Task.Run(Storage.RetryAsync);
        }
        catch (Exception ex)
        {
            Trace.TraceWarning("Archive retry unavailable ({0}).", ex.GetType().Name);
            message = "归档未完成，请核对 E 盘的待归档记录。";
        }
        finally
        {
            Retry.Content = "补归档";
            retrying = false;
        }
        if (!IsLoaded) return;
        await RefreshAsync();
        Notice.Text = message;
    }

    private async void VerifyClick(object sender, RoutedEventArgs e)
    {
        if (checking != null || reading || retrying || Files.SelectedItem is not Storage.Entry item) return;
        checking = item.Id;
        Refresh.IsEnabled = false;
        Verify.Content = "正在核验…";
        ShowSelection();
        try
        {
            string result = await Task.Run(() => Storage.VerifyAsync(item));
            if (ReferenceEquals(Files.SelectedItem, item)) Notice.Text = result;
        }
        catch (Exception ex)
        {
            Trace.TraceWarning("Archive verification unavailable ({0}).", ex.GetType().Name);
            if (ReferenceEquals(Files.SelectedItem, item)) Notice.Text = "无法读取结果，请检查磁盘连接及原路径。";
        }
        finally
        {
            checking = null;
            Verify.Content = "核验原路径";
            Refresh.IsEnabled = true;
            EnableChecks();
        }
    }

    private void CopyPathClick(object sender, RoutedEventArgs e)
    {
        if (Files.SelectedItem is not Storage.Entry item) return;
        try
        {
            // Copy the stable local name, never the user-profile alias or an
            // auto-generated archive ID. The clipboard only changes on click.
            System.Windows.Clipboard.SetText(item.Source);
            Notice.Text = item.Source.All(char.IsAscii)
                ? "已复制 E 盘原路径。已归档的结果需连接 WLB 才能读取。"
                : "已复制 E 盘原路径。如旧版读取器不支持中文路径，请进入算例目录后只传文件名。";
        }
        catch (System.Runtime.InteropServices.ExternalException)
        {
            Notice.Text = "剪贴板正在使用，可在上方选中原路径手动复制。";
        }
    }

    private void OpenClick(object sender, RoutedEventArgs e)
    {
        if (Files.SelectedItem is not Storage.Entry item) return;
        try
        {
            var folder = Storage.RequireLocal(Path.GetDirectoryName(item.Source) ?? "");
            if (!Directory.Exists(folder)) throw new DirectoryNotFoundException();
            Process.Start(new ProcessStartInfo(folder) { UseShellExecute = true });
        }
        catch (Exception)
        {
            Notice.Text = "无法打开 E 盘原目录，请检查本机路径。";
        }
    }
}

