using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

/// <summary>One isolated, solver-free Python process per command. No shell, COM, or native rebuild.</summary>
public sealed class M4FacadeBridgeService
{
    private const string Python = @"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe";
    private const string Module = "IntelligentDesignEngine.deep_span.m4_facade.cli";
    private static readonly UTF8Encoding Utf8 = new(false, true);
    private static readonly JsonSerializerOptions Json = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull
    };

    public Task<CadSupportDomainVerdict> AssessCadSupportAsync(string braceTopology,
        bool customAngleMode = false, string? framingMode = null, string? portalStays = null,
        IReadOnlyDictionary<string, string>? materialZones = null, CancellationToken ct = default) =>
        InvokeAsync<CadSupportDomainVerdict>("cad-support", new
        {
            braceTopology, customAngleMode, framingMode, portalStays, materialZones, interfaceLock = true
        }, ct);

    public Task<M4SectionPreview> ParseDxfAsync(M4DesignRequest request, string outputDir,
        CancellationToken ct = default)
    {
        var payload = JsonSerializer.SerializeToElement(request, Json).EnumerateObject()
            .ToDictionary(x => x.Name, x => x.Value);
        payload["output_dir"] = JsonSerializer.SerializeToElement(AppPaths.RequireWorkPath(outputDir));
        return InvokeAsync<M4SectionPreview>("parse-dxf", payload, ct);
    }

    public Task<M4UniversalDesign> DesignUniversalAsync(M4DesignRequest request, CancellationToken ct = default) =>
        InvokeAsync<M4UniversalDesign>("design-universal", request, ct);

    public Task<EvolutionPanelState> EvolutionPanelAsync(string? surrogateEventsPath = null,
        CancellationToken ct = default) =>
        InvokeAsync<EvolutionPanelState>("evolution-panel", new { surrogateEventsPath }, ct);

    public Task<M4SteeringResult> SteerAsync(M4UniversalDesign design, string steeringText,
        IReadOnlyDictionary<string, double>? weights = null, CancellationToken ct = default) =>
        InvokeAsync<M4SteeringResult>("steering", new { design = design.Raw, steeringText, weights }, ct);

    public Task<M4DeliveryBundle> ExportDeliveryAsync(M4UniversalDesign design, string outputDir,
        CancellationToken ct = default) => HandoffAsync<M4DeliveryBundle>("export-delivery", design, outputDir, ct);

    public Task<M4CadManifest> CadManifestAsync(M4UniversalDesign design, string outputDir,
        CancellationToken ct = default) => HandoffAsync<M4CadManifest>("cad-manifest", design, outputDir, ct);

    public Task<M4JointExtraction> SubmodelExtractAsync(M4UniversalDesign design, string outputDir,
        CancellationToken ct = default) => HandoffAsync<M4JointExtraction>("submodel-extract", design, outputDir, ct);

    public Task<M4ReplayVerdict> VerifyReplayAsync(string manifestPath, JsonElement? expectedProvenance = null,
        CancellationToken ct = default) => InvokeAsync<M4ReplayVerdict>("verify-replay",
        new { manifestPath = AppPaths.RequireWorkPath(manifestPath), expectedProvenance }, ct);

    private static Task<T> HandoffAsync<T>(string command, M4UniversalDesign design, string outputDir,
        CancellationToken ct) where T : M4Response
    {
        if (!design.Ready) throw new InvalidOperationException("全部物理与制造检查通过后方可导出研究资料。");
        return InvokeAsync<T>(command, new { design = design.Raw, outputDir = AppPaths.RequireWorkPath(outputDir) }, ct);
    }

    private static ProcessStartInfo CreateStartInfo(string command)
    {
        var root = AppPaths.RepositoryRoot ?? throw new DirectoryNotFoundException("未找到本地设计引擎目录。");
        if (!File.Exists(Python) || !File.Exists(Path.Combine(root, "IntelligentDesignEngine",
                "deep_span", "m4_facade", "cli.py")))
            throw new FileNotFoundException("缺少 E 盘设计引擎或 Python 环境。");
        var psi = new ProcessStartInfo(Python)
        {
            WorkingDirectory = AppPaths.RequireWorkPath(root),
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = Utf8, StandardOutputEncoding = Utf8, StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var token in new[] { "-B", "-X", "utf8", "-m", Module, command })
            psi.ArgumentList.Add(token);
        // Inherit only OS runtime variables. Model credentials and user Python overrides stay out.
        psi.Environment.Clear();
        foreach (var key in new[] { "SystemRoot", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "NUMBER_OF_PROCESSORS",
                     "PROCESSOR_ARCHITECTURE", "ProgramFiles", "ProgramFiles(x86)" })
            if (Environment.GetEnvironmentVariable(key) is { } value) psi.Environment[key] = value;
        var temp = AppPaths.TempDirectory;
        foreach (var key in new[] { "TEMP", "TMP", "TMPDIR", "MPLCONFIGDIR", "XDG_CACHE_HOME",
                     "NUMBA_CACHE_DIR", "HOME", "USERPROFILE" })
            psi.Environment[key] = temp;
        // appdirs resolves the Windows shell folders below USERPROFILE at import time.
        foreach (var (key, folder) in new[] { ("LOCALAPPDATA", "Local"), ("APPDATA", "Roaming") })
        {
            var path = AppPaths.RequireWorkPath(Path.Combine(temp, "AppData", folder));
            Directory.CreateDirectory(path);
            psi.Environment[key] = path;
        }
        foreach (var key in new[] { "PYTHONUTF8", "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE",
                     "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS" })
            psi.Environment[key] = "1";
        return psi;
    }

    private static async Task<T> InvokeAsync<T>(string command, object payload, CancellationToken ct) where T : M4Response
    {
        ct.ThrowIfCancellationRequested();
        using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(ct);
        lifetime.CancelAfter(TimeSpan.FromMinutes(command == "design-universal" ? 15 : 3));
        var token = lifetime.Token;
        using var child = new Process { StartInfo = CreateStartInfo(command) };
        if (!child.Start()) throw new InvalidOperationException("设计引擎进程无法启动。");
        var output = child.StandardOutput.ReadToEndAsync(token);
        var diagnostics = child.StandardError.ReadToEndAsync(token);
        try
        {
            var input = JsonSerializer.Serialize(payload, Json);
            await child.StandardInput.WriteAsync(input.AsMemory(), token).ConfigureAwait(false);
            child.StandardInput.Close();
            await child.WaitForExitAsync(token).ConfigureAwait(false);
            await diagnostics.ConfigureAwait(false); // Do not echo Python environment details.
            var text = await output.ConfigureAwait(false);
            if (string.IsNullOrWhiteSpace(text))
                throw new InvalidDataException($"设计引擎没有返回 JSON（退出码 {child.ExitCode}）。");
            using var doc = JsonDocument.Parse(text);
            var root = doc.RootElement;
            RequireResearchOnly(root);
            if (root.TryGetProperty("error", out var error))
                throw new InvalidDataException(error.GetString() ?? "设计引擎输入无效。");
            if (child.ExitCode != 0 && !(command == "verify-replay" && child.ExitCode == 1))
                throw new InvalidDataException($"设计引擎异常退出（{child.ExitCode}）。");
            var result = root.Deserialize<T>(Json) ?? throw new InvalidDataException("无法读取门面回执。");
            result.Raw = root.Clone();
            if (result is M4SteeringResult updated)
                updated.Design.Raw = result.Raw.GetProperty("design");
            if (result is M4UniversalDesign { DecisionStatus: "READY", Ready: false } or
                M4SteeringResult { Design: { DecisionStatus: "READY", Ready: false } })
                throw new InvalidDataException("设计回执缺少完整反力、工况或证据标识。");
            if (root.TryGetProperty("paths", out var paths))
                foreach (var path in paths.EnumerateObject())
                    if (!File.Exists(AppPaths.RequireWorkPath(path.Value.GetString() ?? "")))
                        throw new InvalidDataException("未能读回导出文件。");
            return result;
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            throw new TimeoutException("本次设计引擎调用超时，请检查输入和计算环境。");
        }
        finally
        {
            // Only our private Python child may be stopped. Never enumerate or signal CAD/CAE processes.
            if (!child.HasExited)
            {
                try { child.Kill(); }
                catch (InvalidOperationException) when (child.HasExited) { }
                await child.WaitForExitAsync(CancellationToken.None).ConfigureAwait(false);
            }
        }
    }

    private static void RequireResearchOnly(JsonElement root)
    {
        if (!root.TryGetProperty("engineering_release", out var flag) || flag.ValueKind != JsonValueKind.False)
            throw new InvalidDataException("缺少研究级非放行标识。");
        Visit(root);

        static void Visit(JsonElement node)
        {
            if (node.ValueKind == JsonValueKind.Object)
                foreach (var property in node.EnumerateObject())
                {
                    if (property.Name is "engineering_release" or "allow_live_solvers" or "live_compute_claimed" or "live_sw_readback_passed"
                        && property.Value.ValueKind != JsonValueKind.False)
                        throw new InvalidDataException("拒绝含放行或外部求解标记的结果。");
                    Visit(property.Value);
                }
            else if (node.ValueKind == JsonValueKind.Array)
                foreach (var child in node.EnumerateArray()) Visit(child);
        }
    }
}
