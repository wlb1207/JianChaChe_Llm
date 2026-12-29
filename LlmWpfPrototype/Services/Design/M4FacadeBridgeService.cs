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

    // A scoped transport keeps offline checks on the same serializer and evidence gates as stdio.
    internal static readonly AsyncLocal<Func<string, JsonElement, (string Text, int ExitCode)>?> TestTransport = new();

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
        if (request.PdfPath is not null)
            throw new InvalidDataException("PDF 须先识别为断面草稿。");
        var payload = JsonSerializer.SerializeToElement(request with { SearchBudget = null }, Json).EnumerateObject()
            .ToDictionary(x => x.Name, x => x.Value);
        payload["output_dir"] = JsonSerializer.SerializeToElement(AppPaths.RequireWorkPath(outputDir));
        return InvokeAsync<M4SectionPreview>("parse-dxf", payload, ct);
    }

    public Task<M4SectionPreview> ParsePdfAsync(string pdfPath, string outputDir, CancellationToken ct = default)
    {
        if (!Path.GetExtension(pdfPath).Equals(".pdf", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("请选择矢量 PDF 断面。");
        return InvokeAsync<M4SectionPreview>("parse-pdf", new
        {
            pdfPath = Path.GetFullPath(pdfPath), outputDir = AppPaths.RequireWorkPath(outputDir),
            engineeringRelease = false
        }, ct);
    }

    public async Task<M4UniversalDesign> DesignUniversalAsync(M4DesignRequest request, CancellationToken ct = default)
    {
        if (request.PdfPath is not null || request.DxfPath is not null || request.RequiresConfirmation)
            throw new InvalidDataException("请先人工确认断面。设计只接收经核对的轮廓或封存断面。");
        if (request.Envelope is { } envelope)
        {
            RequireResearchOnly(envelope);
            if (M4SectionAdapter.Seal(envelope) is null || M4SectionAdapter.ManualReason(envelope) is not null ||
                envelope.TryGetProperty("pdf_section_draft", out _) || envelope.TryGetProperty("dxf_section_draft", out _))
                throw new InvalidDataException("断面尚未确认或缺少封存信息。");
        }
        if (request.SearchBudget is not (null or 6 or 12 or 24))
            throw new InvalidDataException("搜索预算只能选择 6、12 或 24。");
        try
        {
            return await InvokeAsync<M4UniversalDesign>("design-universal", request, ct).ConfigureAwait(false);
        }
        catch (InvalidDataException ex) when (request.SearchBudget.HasValue &&
            ex.Message.Contains("UniversalDesignRequest", StringComparison.Ordinal) &&
            ex.Message.EndsWith("unexpected keyword argument 'search_budget'", StringComparison.Ordinal))
        {
            // Legacy request construction failed before search. Never retry a solver or geometry failure.
            var legacy = await InvokeAsync<M4UniversalDesign>("design-universal",
                request with { SearchBudget = null }, ct).ConfigureAwait(false);
            return legacy with { LegacyBudgetIgnored = true };
        }
    }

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
        var input = JsonSerializer.SerializeToElement(payload, Json);
        var (text, exitCode) = TestTransport.Value is { } send
            ? send(command, input)
            : await ExchangeAsync(command, input, ct).ConfigureAwait(false);
        ct.ThrowIfCancellationRequested();
        if (string.IsNullOrWhiteSpace(text))
            throw new InvalidDataException(command == "parse-pdf"
                ? "当前引擎未返回 PDF 识别结果。请升级识别模块或手动输入闭合轮廓。"
                : $"设计引擎没有返回 JSON（退出码 {exitCode}）。");
        return ReadReceipt<T>(text, exitCode);
    }

    internal static T ReadReceipt<T>(string text, int exitCode = 0) where T : M4Response
    {
        using var doc = JsonDocument.Parse(text);
        var root = doc.RootElement;
        RequireResearchOnly(root);
        if (typeof(T) == typeof(M4SectionPreview) && M4SectionAdapter.ManualReason(root) is { } reason)
        {
            M4Response manual = new M4SectionPreview(default, null, null)
            {
                ParseMode = reason, Raw = root.Clone(),
                PdfSectionDraft = new() { ParseMode = reason, RequiresManualPolygon = true }
            };
            return (T)manual;
        }
        if (root.TryGetProperty("error", out var error) && error.ValueKind != JsonValueKind.Null)
        {
            var message = ResearchScope.NeutralText(error.ToString());
            if (message.Contains("unexpected keyword argument 'soffit_clearance_mm'", StringComparison.Ordinal))
                throw new InvalidDataException("当前引擎不支持编辑梁底净空。请升级断面模块后再确认。");
            throw new InvalidDataException(message);
        }
        if (exitCode != 0 && !(typeof(T) == typeof(M4ReplayVerdict) && exitCode == 1))
            throw new InvalidDataException($"设计引擎异常退出（{exitCode}）。");
        var result = root.Deserialize<T>(Json) ?? throw new InvalidDataException("无法读取门面回执。");
        result.Raw = root.Clone();
        if (result is M4SteeringResult updated)
            updated.Design.Raw = result.Raw.GetProperty("design");
        if (result is M4UniversalDesign { DecisionStatus: "READY", Ready: false } or
            M4SteeringResult { Design: { DecisionStatus: "READY", Ready: false } })
            throw new InvalidDataException("设计回执缺少完整反力、工况或证据标识。");
        if (root.TryGetProperty("paths", out var paths) && paths.ValueKind == JsonValueKind.Object)
            foreach (var path in paths.EnumerateObject())
                if (!File.Exists(AppPaths.RequireWorkPath(path.Value.GetString() ?? "")))
                    throw new InvalidDataException("未能读回导出文件。");
        return result;
    }

    private static async Task<(string Text, int ExitCode)> ExchangeAsync(
        string command, JsonElement payload, CancellationToken ct)
    {
        using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(ct);
        lifetime.CancelAfter(TimeSpan.FromMinutes(command is "design-universal" or "steering" ? 15 : 3));
        var token = lifetime.Token;
        using var child = new Process { StartInfo = CreateStartInfo(command) };
        if (!child.Start()) throw new InvalidOperationException("设计引擎进程无法启动。");
        var output = child.StandardOutput.ReadToEndAsync(token);
        var diagnostics = child.StandardError.ReadToEndAsync(token);
        try
        {
            await child.StandardInput.WriteAsync(payload.GetRawText().AsMemory(), token).ConfigureAwait(false);
            child.StandardInput.Close();
            await child.WaitForExitAsync(token).ConfigureAwait(false);
            await diagnostics.ConfigureAwait(false); // Do not echo Python environment details.
            return (await output.ConfigureAwait(false), child.ExitCode);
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

    internal static void RequireResearchOnly(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("engineering_release", out var flag) ||
            flag.ValueKind != JsonValueKind.False)
            throw new InvalidDataException("缺少研究级非放行标识。");
        RejectReleaseFlags(root);
    }

    internal static void RejectReleaseFlags(JsonElement root)
    {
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
