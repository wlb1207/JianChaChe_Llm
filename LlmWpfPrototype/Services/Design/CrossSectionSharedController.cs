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
        foreach (var value in new[] { script, stage, "--request", input, "--output", output })
            info.ArgumentList.Add(value);
        using var process = new Process { StartInfo = info };
        process.Start();
        var errorTask = process.StandardError.ReadToEndAsync(ct);
        try
        {
            while (await process.StandardOutput.ReadLineAsync(ct) is { } line)
            {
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
            if (!process.HasExited) process.Kill(entireProcessTree: true);
        }
    }
}
