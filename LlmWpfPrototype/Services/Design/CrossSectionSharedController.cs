using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;

namespace LlmWpfPrototype.Services.Design;

/// <summary>Hosts the shared Python controller while retaining the desktop's configured LLM client.</summary>
public static class CrossSectionSharedController
{
    public static async Task<JsonDocument> RunAsync(string stage, object request,
        ILlmService? llmService = null, Action<string>? onProgress = null, CancellationToken ct = default)
    {
        var root = Path.Combine(CrossSectionClosedLoopBridgeService.DefaultApdlRunsRoot, "desktop_shared");
        Directory.CreateDirectory(root);
        var id = Guid.NewGuid().ToString("N");
        var input = Path.Combine(root, id + ".request.json");
        var output = Path.Combine(root, id + ".result.json");
        await File.WriteAllTextAsync(input, JsonSerializer.Serialize(request), new UTF8Encoding(false), ct);
        var script = Path.Combine(Path.GetDirectoryName(CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!,
            "closed_loop_runner.py");
        var info = new ProcessStartInfo
        {
            FileName = CrossSectionClosedLoopBridgeService.DefaultAnsysPythonExe,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        info.Environment["PYTHONUTF8"] = "1";
        if (stage == "search") CrossSectionClosedLoopBridgeService.ConfigureSolverEnvironment(info);
        foreach (var value in new[] { "-B", script, stage, "--request", input, "--output", output })
            info.ArgumentList.Add(value);
        var process = Process.Start(info) ?? throw new IOException("无法启动共享设计控制器");
        var errorTask = process.StandardError.ReadToEndAsync();
        Task<string?>? pendingRead = null;
        try
        {
            while (true)
            {
                // A Windows pipe read may outlive cancellation. Stop waiting immediately
                // and hand that same read to the cleanup task before draining the pipe.
                pendingRead = process.StandardOutput.ReadLineAsync();
                if (await pendingRead.WaitAsync(ct) is not { } line) break;
                ct.ThrowIfCancellationRequested();
                if (!line.StartsWith('{')) continue;
                using var message = JsonDocument.Parse(line);
                var node = message.RootElement;
                switch (node.GetProperty("kind").GetString())
                {
                    case "progress":
                        onProgress?.Invoke(node.GetProperty("message").GetString() ?? "正在校核候选方案");
                        break;
                    case "llm_request":
                        if (llmService is null || !llmService.IsLiveLlmAvailable)
                            throw new InvalidOperationException("当前大模型连接不可用，无法继续反馈驱动搜索。");
                        onProgress?.Invoke("正在由当前配置的大模型读取校核反馈并选择下一方案");
                        var raw = await llmService.CompleteAgentPromptAsync(
                            node.GetProperty("system").GetString()!, node.GetProperty("user").GetString()!,
                            cancellationToken: ct);
                        await process.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new { raw }).AsMemory(), ct);
                        await process.StandardInput.FlushAsync(ct);
                        break;
                }
            }
            await process.WaitForExitAsync(ct);
            var error = await errorTask;
            if (process.ExitCode != 0 || !File.Exists(output))
                throw new IOException($"共享设计控制器执行失败 ({process.ExitCode})：{error}");
            return JsonDocument.Parse(await File.ReadAllTextAsync(output, ct));
        }
        finally
        {
            if (process.HasExited)
                process.Dispose();
            else
                await CancelAsync(process, pendingRead, errorTask);
        }
    }

    private static async Task CancelAsync(Process process, Task<string?>? pendingRead, Task<string> errorTask)
    {
        // Python owns the solver lock, result checks and archive receipt. Killing even
        // the wrapper can release the lock while MAPDL is still writing its results.
        var cleanup = FinishStepAsync(process, pendingRead, errorTask);
        if (await Task.WhenAny(cleanup, Task.Delay(TimeSpan.FromSeconds(30))) != cleanup)
            Trace.TraceWarning("共享设计控制器取消等待超过 30 秒，后台继续等待当前步骤完成，保留求解器及其归档流程。");
    }

    private static async Task FinishStepAsync(Process process, Task<string?>? pendingRead, Task<string> errorTask)
    {
        using (process)
        {
            try
            {
                using (var input = process.StandardInput)
                {
                    await input.WriteLineAsync(JsonSerializer.Serialize(new { kind = "cancel" }));
                    await input.FlushAsync();
                }
                if (pendingRead != null) await pendingRead.ConfigureAwait(false);
                await Task.WhenAll(process.WaitForExitAsync(), process.StandardOutput.ReadToEndAsync(), errorTask)
                    .ConfigureAwait(false);
            }
            catch (Exception ex) when (ex is IOException or InvalidOperationException)
            {
                // The wrapper may have closed its pipe concurrently with cancellation.
                Trace.TraceWarning("共享设计控制器取消时管道已关闭，未终止任何进程。{0}", ex.GetType().Name);
            }
        }
    }
}
