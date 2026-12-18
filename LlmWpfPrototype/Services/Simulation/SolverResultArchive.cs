using System.Diagnostics;
using System.IO;
using System.Text.Json;

namespace LlmWpfPrototype.Services.Simulation;

/// <summary>The solver always works on E:. Only validated, closed cases are submitted.</summary>
internal static class SolverResultArchive
{
    internal const long MinimumBytes = 16L * 1024 * 1024;
    private const string Python = @"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe";
    private const string LocalRuns = @"E:\ANSYS_APDL_Workspace\runs";
    private const string Script = @"Research\Storage\archive_results.py";

    internal static string RunsRoot
    {
        get
        {
            var configured = Environment.GetEnvironmentVariable("JC_APDL_RUNS_ROOT");
            return RequireLocal(string.IsNullOrWhiteSpace(configured) ? LocalRuns : configured.Trim());
        }
    }

    internal static string RequireLocal(string path)
    {
        if (!Path.IsPathFullyQualified(path) ||
            !string.Equals(Path.GetPathRoot(path), @"E:\", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("ANSYS 运行目录必须在本机 E 盘。");
        var root = Path.GetFullPath(path);
        if (!Directory.Exists(@"E:\"))
            throw new IOException("本机 E 盘不可用，已停止写入仿真数据。");
        ApdlBatchRunner.RejectReparsePoints(root);
        return root;
    }

    internal static void UseLocalScratch(ProcessStartInfo start, string folder)
    {
        foreach (string key in new[] { "TEMP", "TMP", "TMPDIR", "ANSYS_TMP", "ANSYS_TMP_DIR", "ANSYS_SCRATCH" })
            start.Environment[key] = folder;
    }

    // Storage failure must not change a successful physical verification into
    // a failed solve, cause an automatic second solve or remove local binaries.
    internal static Task<string> SubmitAsync(string folder, string job, string kind) =>
        RunAsync(folder, ["--submit", folder, job, kind]);

    internal static Task<string> RetryAsync() => RunAsync(LocalRuns, ["--retry"]);

    private static async Task<(int Exit, JsonElement Data)> InvokeAsync(
        string folder, string relativeScript, params string[] arguments)
    {
        RequireLocal(folder);
        var archive = Path.Combine(AppContext.BaseDirectory, relativeScript);
        if (!File.Exists(archive) || !File.Exists(Python))
            throw new FileNotFoundException("本机归档程序不可用。");
        ApdlBatchRunner.RejectReparsePoints(archive);
        var info = new ProcessStartInfo(Python)
        {
            WorkingDirectory = folder,
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        };
        // Pass neither WPF credentials nor Python startup customizations.
        info.Environment.Clear();
        info.Environment["SystemRoot"] = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        UseLocalScratch(info, folder);
        foreach (string arg in new[] { "-I", "-B", "-S", "-X", "utf8", archive }.Concat(arguments))
            info.ArgumentList.Add(arg);
        using var child = Process.Start(info) ?? throw new IOException("无法启动本机归档程序。");
        var output = child.StandardOutput.ReadToEndAsync();
        var errors = child.StandardError.ReadToEndAsync();
        await child.WaitForExitAsync().ConfigureAwait(false);
        await errors.ConfigureAwait(false);
        using var reply = JsonDocument.Parse(await output.ConfigureAwait(false));
        return (child.ExitCode, reply.RootElement.Clone());
    }

    private static async Task<string> RunAsync(string folder, string[] arguments)
    {
        var submitting = arguments[0] == "--submit";
        var deferred = submitting
            ? "本次归档登记未确认，请保留 E 盘算例，核对求解日志和归档记录。"
            : "补归档未完成，请检查 WLB 和本机归档记录。";
        try
        {
            var (exit, data) = await InvokeAsync(folder, Script, arguments).ConfigureAwait(false);
            return DescribeReceipt(data, submitting, exit, deferred);
        }
        catch (Exception ex) when (ex is IOException or ArgumentException or InvalidOperationException
            or System.ComponentModel.Win32Exception or UnauthorizedAccessException or JsonException
            or KeyNotFoundException or FormatException)
        {
            Trace.TraceWarning("ANSYS archive deferred ({0}).", ex.GetType().Name);
            return deferred;
        }
    }

    // Python Ch5 already submitted this job. Describe the bound receipt without re-submitting it.
    internal static string DescribeSubmission(JsonElement data) =>
        DescribeReceipt(data, true, 0, "本次归档登记未确认，请保留 E 盘算例，核对求解日志和归档记录。");

    private static string DescribeReceipt(JsonElement data, bool submitting, int exit, string deferred)
    {
        if (!data.TryGetProperty("pending", out var pending)) return deferred;
        var caseNote = "";
        if (submitting)
        {
            if (!data.TryGetProperty("case_unconfirmed", out var unknown) || unknown.GetInt32() != 0)
                return deferred;
            var remaining = data.GetProperty("case_pending").GetInt32();
            var archived = data.GetProperty("case_archived").GetInt32();
            if (remaining < 0 || archived < 0 ||
                data.GetProperty("case_registered").GetInt32() != (long)remaining + archived)
                return deferred;
            if (remaining == 0)
            {
                var note = archived > 0 ? "大文件已归档至 WLB。" : "";
                return pending.GetInt32() == 0 ? note : note + $"另有 {pending.GetInt32()} 个文件待归档。请查看归档记录。";
            }
            caseNote = $"本次已归档 {archived} 个文件，待归档 {remaining} 个。";
        }
        if (pending.GetInt32() > 0)
        {
            var help = (data.TryGetProperty("reason", out var reason) ? reason.GetString() : "") switch
            {
                "offline" => "请将 WLB 接回 F 盘后点击“补归档”。",
                "busy" => "归档程序正在使用中，请稍后补归档。",
                "reserve" => "请补充原路径链接后重试，操作见归档说明。",
                "space" => "WLB 空间不足，请腾出空间后补归档。",
                "review" => "请在“归档记录”核对原文件及求解日志。",
                _ => "点击“补归档”可处理剩余文件。"
            };
            return $"{caseNote}E 盘共有 {pending.GetInt32()} 个文件待归档。{help}";
        }
        if (exit != 0) return deferred;
        var count = data.GetProperty("archived").GetInt32();
        if (submitting) return deferred;
        return count == 0 ? "没有待归档文件。" : $"已将 {count} 个文件补归档至 WLB。";
    }

    private const string CatalogScript = @"Research\Storage\archive_catalog.py";
    internal sealed record Entry(string Id, string Source, string Old, string Target, string Group,
        string Sha256, long Bytes, string Time, bool Pending, string FileName)
    {
        public string State => Pending ? "待归档" : "已归档";
        public double Size => Bytes / 1048576d;
        public string Case => Path.GetFileName(Path.GetDirectoryName(Source)) ?? "";
        public bool Matches(string text) =>
            FileName.Contains(text, StringComparison.OrdinalIgnoreCase) ||
            Source.Contains(text, StringComparison.OrdinalIgnoreCase) ||
            Old.Contains(text, StringComparison.OrdinalIgnoreCase) ||
            Target.Contains(text, StringComparison.OrdinalIgnoreCase) ||
            Sha256.Contains(text, StringComparison.OrdinalIgnoreCase) ||
            Group.Contains(text, StringComparison.OrdinalIgnoreCase);
    }

    internal sealed record Catalog(Entry[] Items, bool Wlb, int Skipped, int Unfinished);
    private static readonly JsonSerializerOptions JsonOptions = new() { PropertyNameCaseInsensitive = true };

    internal static async Task<Catalog> ReadCatalogAsync()
    {
        var (exit, data) = await InvokeAsync(LocalRuns, CatalogScript, "--list").ConfigureAwait(false);
        if (exit != 0 || data.Deserialize<Catalog>(JsonOptions) is not { Items: not null } view)
            throw new InvalidDataException("无法读取 E 盘归档记录。");
        return view;
    }

    internal static async Task<string> VerifyAsync(Entry entry)
    {
        // Send a receipt ID only. Neither a file path nor a search term is executed.
        var (exit, data) = await InvokeAsync(LocalRuns, CatalogScript, "--verify", entry.Id).ConfigureAwait(false);
        if (exit == 0 && data.GetProperty("verified").GetBoolean())
        {
            if (entry.Pending) return "E 盘原文件的大小和 SHA-256 与待归档记录一致。";
            return (entry.Old.Length > 0 ? "C、E 盘旧路径均指向同一归档文件。" : "原路径可读。")
                + "文件大小和 SHA-256 与归档记录一致。";
        }
        return data.TryGetProperty("reason", out var reason) ? reason.GetString() switch
        {
            "offline" => "请将 WLB 接回 F 盘后核验。",
            "checksum" => "文件校验值已改变，请保留现状并核对记录。",
            _ => "无法核验。请刷新记录，检查磁盘、文件和原路径。"
        } : "无法核验，请刷新记录。";
    }
}
