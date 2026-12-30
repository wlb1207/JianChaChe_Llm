using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

/// <summary>One isolated stdio process per command. Native work requires a separate, explicit approval.</summary>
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
        // Geometry validation must never read a history file or open a persistent store.
        var geometry = request with
        {
            SearchBudget = null, BlindIsolation = false, PersistentStorePath = null, SurrogateEventsPath = null
        };
        var payload = JsonSerializer.SerializeToElement(geometry, Json).EnumerateObject()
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
        request = request with
        {
            PersistentStorePath = StorePath(request.BlindIsolation, request.PersistentStorePath),
            SurrogateEventsPath = request.BlindIsolation ? null : request.SurrogateEventsPath
        };
        M4UniversalDesign design;
        try
        {
            design = await InvokeAsync<M4UniversalDesign>("design-universal", request, ct).ConfigureAwait(false);
        }
        catch (InvalidDataException ex) when (request.SearchBudget.HasValue &&
            ex.Message.Contains("UniversalDesignRequest", StringComparison.Ordinal) &&
            ex.Message.EndsWith("unexpected keyword argument 'search_budget'", StringComparison.Ordinal))
        {
            // Legacy request construction failed before search. Never retry a solver or geometry failure.
            var legacy = await InvokeAsync<M4UniversalDesign>("design-universal",
                request with { SearchBudget = null }, ct).ConfigureAwait(false);
            design = legacy with { LegacyBudgetIgnored = true };
        }
        if (request.BlindIsolation) RequireBlindResponse(design);
        return design;
    }

    private static string? StorePath(bool blind, string? path)
    {
        if (blind || string.IsNullOrWhiteSpace(path)) return null;
        var full = RequireEPath(path);
        if (!Path.GetExtension(full).Equals(".json", StringComparison.OrdinalIgnoreCase) || Directory.Exists(full))
            throw new InvalidDataException("跨会话进化库须指定本机 E 盘的 JSON 文件。");
        return full;
    }

    public async Task<EvolutionPanelState> EvolutionPanelAsync(string? surrogateEventsPath = null,
        CancellationToken ct = default, bool blindIsolation = false, string? persistentStorePath = null)
    {
        var store = StorePath(blindIsolation, persistentStorePath);
        try
        {
            return await InvokeAsync<EvolutionPanelState>("evolution-panel", new
            {
                surrogateEventsPath = blindIsolation ? null : surrogateEventsPath,
                blindIsolation = blindIsolation ? true : (bool?)null,
                evolutionEvents = blindIsolation ? Array.Empty<JsonElement>() : null,
                persistentStorePath = store, engineeringRelease = false
            }, ct).ConfigureAwait(false);
        }
        catch (InvalidDataException ex) when (store is not null && !blindIsolation &&
            ex.Message.EndsWith("unexpected keyword argument 'persistent_store_path'", StringComparison.Ordinal))
        {
            // The original read-only telemetry endpoint understands events only.
            return await InvokeAsync<EvolutionPanelState>("evolution-panel",
                new { surrogateEventsPath, engineeringRelease = false }, ct).ConfigureAwait(false);
        }
    }

    private static bool IsBlind(M4UniversalDesign design) =>
        design.Raw.TryGetProperty("request", out var request) && request.ValueKind == JsonValueKind.Object &&
        request.TryGetProperty("blind_isolation", out var flag) && flag.ValueKind == JsonValueKind.True;

    private static void RequireBlindResponse(M4UniversalDesign design)
    {
        static bool UsesHistory(M4Screen? screen) => screen is { BlindIsolation: false } or { PersistenceEnabled: true }
            or { RestoredObservations: not null and not 0 };
        if (!IsBlind(design) || !design.Raw.TryGetProperty("request", out var request) ||
            request.TryGetProperty("persistent_store_path", out var store) && store.ValueKind != JsonValueKind.Null ||
            request.TryGetProperty("surrogate_events_path", out var events) && events.ValueKind != JsonValueKind.Null ||
            request.TryGetProperty("evolution_events", out var stream) && stream.ValueKind == JsonValueKind.Array && stream.GetArrayLength() > 0 ||
            UsesHistory(design.SurrogateScreen) || UsesHistory(design.Selected?.SurrogateScreen) ||
            design.Candidates.Any(c => UsesHistory(c.SurrogateScreen)))
            throw new InvalidDataException("后端未确认盲测隔离或返回了跨会话数据。已拒绝该方案。");
    }

    public async Task<M4SteeringResult> SteerAsync(M4UniversalDesign design, string steeringText,
        IReadOnlyDictionary<string, double>? weights = null, CancellationToken ct = default)
    {
        var blind = IsBlind(design);
        if (blind) RequireBlindResponse(design);
        var store = !blind && design.Raw.TryGetProperty("request", out var request) && request.ValueKind == JsonValueKind.Object &&
                    request.TryGetProperty("persistent_store_path", out var path) ? StorePath(false, path.GetString()) : null;
        var result = await InvokeAsync<M4SteeringResult>("steering",
            new
            {
                design = design.Raw, steeringText, weights, engineeringRelease = false,
                blindIsolation = blind ? true : (bool?)null, persistentStorePath = store
            }, ct).ConfigureAwait(false);
        if (blind && result.Design is not null) RequireBlindResponse(result.Design);
        return result;
    }

    public Task<M4DeliveryBundle> ExportDeliveryAsync(M4UniversalDesign design, string outputDir,
        CancellationToken ct = default) => HandoffAsync<M4DeliveryBundle>("export-delivery", design, outputDir, ct);

    public Task<M4CadManifest> CadManifestAsync(M4UniversalDesign design, string outputDir,
        CancellationToken ct = default) => HandoffAsync<M4CadManifest>("cad-manifest", design, outputDir, ct);

    public Task<M4JointExtraction> SubmodelExtractAsync(M4UniversalDesign design, string outputDir,
        CancellationToken ct = default) => HandoffAsync<M4JointExtraction>("submodel-extract", design, outputDir, ct);

    public Task<M4DualBuildResult> BuildSwDualAsync(M4UniversalDesign design, string outputDir,
        bool confirmLiveCad, CancellationToken ct = default) =>
        RunExclusiveAsync<M4DualBuildResult>("build-sw-dual", design, outputDir, confirmLiveCad, ct);

    public Task<M4SubmodelResult> RunSubmodelAsync(M4UniversalDesign design, string outputDir,
        bool confirmLiveSolver, CancellationToken ct = default) =>
        RunExclusiveAsync<M4SubmodelResult>("run-submodel", design, outputDir, confirmLiveSolver, ct);

    // Main window and section lab each own a view model. Never queue a stale confirmation.
    private static readonly SemaphoreSlim NativeSlot = new(1, 1);
    internal static bool NativeBusy => NativeSlot.CurrentCount == 0;
    internal static event Action? NativeBusyChanged;
    private static bool IsHeavy(string command) => command is "build-sw-dual" or "run-submodel";

    private static async Task<T> RunExclusiveAsync<T>(string command, M4UniversalDesign design, string outputDir,
        bool confirmed, CancellationToken ct) where T : M4Response
    {
        if (!confirmed) throw new InvalidOperationException("真机操作需要本次明确确认。");
        if (design is not { Ready: true }) throw new InvalidOperationException("请先完成当前方案的物理与制造校核。");
        ct.ThrowIfCancellationRequested();
        RequireResearchOnly(design.Raw);
        if (IsBlind(design)) RequireBlindResponse(design);
        var folder = RequireEPath(outputDir);
        if (!NativeSlot.Wait(0, ct))
            throw new InvalidOperationException("已有真机任务运行。建装与局部壳复核只能串行执行。");
        try
        {
            NativeBusyChanged?.Invoke();
            var result = await InvokeAsync<T>(command, new
            {
                design = design.Raw, outputDir = folder, engineeringRelease = false,
                confirmLiveCad = command == "build-sw-dual" ? true : (bool?)null,
                confirmLiveSolver = command == "run-submodel" ? true : (bool?)null
            }, ct).ConfigureAwait(false);
            var root = result.Raw;
            if ((root.TryGetProperty("design_id", out var id) && id.GetString() != design.SelectedDesignId) ||
                (root.TryGetProperty("command", out var operation) && operation.GetString() != command))
                throw new InvalidDataException("真机回执与当前方案不一致，未采用该结果。");
            if (root.TryGetProperty("provenance", out var source))
            {
                RequireResearchOnly(source);
                foreach (var key in new[] { "structural_graph_sha256", "geometry_sha256", "physics_sha256", "evidence_sha256" })
                    if (!source.TryGetProperty(key, out var hash) || hash.GetString() != design.Raw.GetProperty(key).GetString())
                        throw new InvalidDataException("真机回执的来源摘要与当前设计不一致。");
            }
            if (root.TryGetProperty("receipt_path", out var receipt) && !string.IsNullOrWhiteSpace(receipt.GetString()) &&
                !Path.GetFullPath(receipt.GetString()!).Equals(Path.Combine(folder, command + ".json"), StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("真机回执路径与本次工作目录不一致。");
            if (result is M4SubmodelResult { Reports: { } reports } &&
                reports.Any(r => r.Assessment?.StructuralGraphSha256 is { } hash && hash != design.StructuralGraphSha256))
                throw new InvalidDataException("局部壳节点的结构摘要与当前设计不一致。");
            if (result is M4DualBuildResult cad)
                return (T)(M4Response)await ReadAssemblyAuditsAsync(cad, ct).ConfigureAwait(false);
            return result;
        }
        finally
        {
            NativeSlot.Release();
            NativeBusyChanged?.Invoke();
        }
    }

    private static string RequireEPath(string path)
    {
        var full = AppPaths.RequireWorkPath(path);
        if (!full.StartsWith(@"E:\", StringComparison.OrdinalIgnoreCase) || !Directory.Exists(@"E:\"))
            throw new InvalidOperationException("本机 E 盘不可用，操作已停止。");
        return full;
    }

    // Track D may put the two interference volumes in the linked CAD evidence instead of
    // duplicating them in the command response. Stream only the fields needed by this card.
    private sealed record AssemblyAudit(string Path, string Sha256, AssemblyProof Evidence) : M4Response;
    private sealed record AssemblyProof(bool ReopenedFromDisk, bool ForceRebuild3, int? NeedsRebuildAfter,
        JsonElement Interference) : M4Response;

    private static async Task<M4DualBuildResult> ReadAssemblyAuditsAsync(M4DualBuildResult result, CancellationToken ct)
    {
        if (result is not { ExecutionMode: "native", NativeReadbackVerified: true, Readback.Length: > 0 } ||
            result.PlannedOnly == true || result.AssemblyEvidence is not { PlannedOnly: not true } paths)
            return result;
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in result.Readback)
        {
            var model = RequireEPath(entry.Path);
            var pure = model.Equals(paths.PureSldasm, StringComparison.OrdinalIgnoreCase);
            if ((!pure && !model.Equals(paths.BridgeSceneSldasm, StringComparison.OrdinalIgnoreCase)) ||
                !model.EndsWith(".SLDASM", StringComparison.OrdinalIgnoreCase) || !seen.Add(model))
                throw new InvalidDataException("装配回读对象与本次总装不一致。");
            if (string.IsNullOrWhiteSpace(entry.Receipt)) continue;
            var file = RequireEPath(entry.Receipt);
            if (!file.EndsWith(".json", StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("装配回读记录须为 E 盘 JSON 文件。");
            if (!File.Exists(file) || !File.Exists(model)) continue;
            await using var stream = File.OpenRead(file);
            var audit = await JsonSerializer.DeserializeAsync<AssemblyAudit>(stream, Json, ct).ConfigureAwait(false);
            if (audit?.Evidence is not { ReopenedFromDisk: true, ForceRebuild3: true, NeedsRebuildAfter: 0 } proof ||
                !model.Equals(audit.Path, StringComparison.OrdinalIgnoreCase) ||
                !string.Equals(entry.FileSha256, audit.Sha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("装配重开回读与本次建装记录不一致。");
            await using var document = File.OpenRead(model);
            var hash = Convert.ToHexString(await SHA256.HashDataAsync(document, ct).ConfigureAwait(false));
            if (!hash.Equals(audit.Sha256, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("装配文件内容已变化，请核对原始回读记录。");
            RejectReleaseFlags(proof.Interference);
            if (proof.Interference.ValueKind != JsonValueKind.Object ||
                !proof.Interference.TryGetProperty("volume_mm3", out var volumes) || volumes.ValueKind != JsonValueKind.Object ||
                !volumes.TryGetProperty(pure ? "vehicle" : "vehicle_bridge", out var reading) ||
                reading.ValueKind != JsonValueKind.Number) continue;
            var value = reading.GetDouble();
            var reported = pure ? paths.PureSelfInterferenceMm3 : paths.VehicleBridgeInterferenceMm3;
            if (!double.IsFinite(value) || value < 0 || reported.HasValue && reported != value)
                throw new InvalidDataException("装配干涉读数无效或与回读记录不一致。");
            paths = pure ? paths with { PureSelfInterferenceMm3 = value } : paths with { VehicleBridgeInterferenceMm3 = value };
        }
        return result with { DualAssemblyPaths = paths };
    }

    private static void ValidateLiveReceipt(M4Response result)
    {
        var root = result.Raw;
        if ((root.TryGetProperty("status", out var status) && status.GetString() is "FAIL" or "FAILED" or "ERROR") ||
            (root.TryGetProperty("success", out var success) && success.ValueKind == JsonValueKind.False))
            throw new InvalidDataException("后端未完成本次真机任务，请核对工作目录中的记录。");
        if (root.TryGetProperty("schema", out var schema) &&
            schema.GetString() != (result is M4DualBuildResult ? "M4-SW-DUAL-1" : "M4-SUBMODEL-1"))
            throw new InvalidDataException("真机回执的命令类型不匹配。");
        if (result is M4DualBuildResult cad)
        {
            var paths = cad.DualAssemblyPaths;
            if (cad.Readback?.Any(r => r is null || string.IsNullOrWhiteSpace(r.Path)) == true)
                throw new InvalidDataException("装配回读记录缺少总装标识。");
            if (paths?.BomExcludedRef == false)
                throw new InvalidDataException("场景参考桥梁未排除在 BOM 外，已停止采用该总装。");
            foreach (var path in new[] { cad.ReceiptPath, paths?.PureSldasm, paths?.BridgeSceneSldasm, paths?.InspectionHtml })
                if (!string.IsNullOrWhiteSpace(path)) RequireEPath(path);
        }
        if (result is M4SubmodelResult shell)
        {
            if (shell.Reports?.Any(r => r is null || string.IsNullOrWhiteSpace(r.JointId)) == true ||
                shell.ExcludedJoints?.Any(r => r is null || string.IsNullOrWhiteSpace(r.JointId)) == true)
                throw new InvalidDataException("局部壳回执缺少节点标识。");
            foreach (var path in shell.EvidencePaths) RequireEPath(path);
            var rows = shell.Summary;
            var ids = (shell.Reports ?? []).Select(r => r.JointId).Concat((shell.ExcludedJoints ?? []).Select(r => r.JointId)).ToArray();
            if (ids.Length > 3 || ids.Distinct(StringComparer.Ordinal).Count() != ids.Length ||
                rows.Any(x => x is null || string.IsNullOrWhiteSpace(x.JointKind) || x.TotalCycles < 0 ||
                    x.MinerDamage is { } loss && (!double.IsFinite(loss) || loss < 0) ||
                    x.HotspotMpa is { } stress && !double.IsFinite(stress)) ||
                rows.Select(x => x.JointKind).Distinct().Count() != rows.Length || rows.Length > 3)
                throw new InvalidDataException("局部壳回执包含异常或重复节点，请核对原始证据。");
        }
    }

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
        var send = TestTransport.Value;
        if (send is null && (Environment.GetEnvironmentVariable("JC_M4_OFFLINE") == "1" ||
            (IsHeavy(command) && Environment.GetEnvironmentVariable("JC_RAG_ISOLATED_CAD") == "1")))
            throw new InvalidOperationException("离线模式缺少隔离传输，已阻止启动外部进程。");
        var (text, exitCode) = send is null ? await ExchangeAsync(command, input, ct).ConfigureAwait(false)
            : IsHeavy(command) ? await Task.Run(() => send(command, input), ct).ConfigureAwait(false)
            : send(command, input);
        ct.ThrowIfCancellationRequested();
        if (IsHeavy(command) && string.IsNullOrWhiteSpace(text))
            throw new InvalidDataException("当前后端未返回真机回执。请核对引擎版本和工作目录，勿重复提交。");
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
        var warning = typeof(T) == typeof(M4SteeringResult) ? M4ClauseWarning.Read(root) : null;
        if (warning is { Present: true } &&
            (warning.Rejected || exitCode != 0 || !root.TryGetProperty("design", out var design) || design.ValueKind != JsonValueKind.Object ||
             root.TryGetProperty("status", out var status) && status.GetString() is "FAIL" or "ERROR" ||
             root.TryGetProperty("error", out var failure) && failure.ValueKind != JsonValueKind.Null))
        {
            // The CLI returns status FAIL and exit 1 on UNRECOGNIZED_CLAUSES, even with a design body.
            return (T)(M4Response)SteeringRefusal(root, warning);
        }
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
        T result;
        try { result = root.Deserialize<T>(Json) ?? throw new InvalidDataException("无法读取门面回执。"); }
        catch (JsonException) when (warning is { Present: true })
        {
            // A partial diff card must still expose its unparsed instructions, without authorizing the proposal.
            return (T)(M4Response)SteeringRefusal(root, warning);
        }
        result.Raw = root.Clone();
        if (result is M4SteeringResult turn)
        {
            if (turn.Design is null) throw new InvalidDataException("指令回执缺少更新的方案。");
            turn.Design.Raw = result.Raw.GetProperty("design");
            if (warning is { Present: true })
                result = (T)(M4Response)(turn with { HasUnrecognizedClauses = true, UnrecognizedClauses = warning.Clauses });
        }
        var selected = result as M4UniversalDesign ?? (result as M4SteeringResult)?.Design;
        if (selected is not null && IsBlind(selected)) RequireBlindResponse(selected);
        if (selected is { DecisionStatus: "READY", Ready: false })
            throw new InvalidDataException("设计回执缺少完整反力、工况或证据标识。");
        if (result is M4DualBuildResult or M4SubmodelResult)
            ValidateLiveReceipt(result);
        else if (root.TryGetProperty("paths", out var paths) && paths.ValueKind == JsonValueKind.Object)
            foreach (var path in paths.EnumerateObject())
                if (!File.Exists(AppPaths.RequireWorkPath(path.Value.GetString() ?? "")))
                    throw new InvalidDataException("未能读回导出文件。");
        return result;
    }

    private static M4SteeringResult SteeringRefusal(JsonElement root, M4ClauseWarning warning)
    {
        SteeringDiffCard? card = null;
        if (root.TryGetProperty("steering_diff_card", out var diff) && diff.ValueKind == JsonValueKind.Object)
        {
            try { card = diff.Deserialize<SteeringDiffCard>(Json); }
            catch (JsonException) { /* Older refusal cards may contain only a status and the clauses. */ }
        }
        return new(card, default, null)
        {
            Raw = root.Clone(), HasUnrecognizedClauses = true, UnrecognizedClauses = warning.Clauses,
            Status = root.TryGetProperty("status", out var status) ? status.ToString() : null,
            DecisionStatus = root.TryGetProperty("decision_status", out var decision) ? decision.ToString() : null
        };
    }

    private static async Task<(string Text, int ExitCode)> ExchangeAsync(
        string command, JsonElement payload, CancellationToken ct)
    {
        using var lifetime = CancellationTokenSource.CreateLinkedTokenSource(ct);
        var heavy = IsHeavy(command);
        if (!heavy) lifetime.CancelAfter(TimeSpan.FromMinutes(command is "design-universal" or "steering" ? 15 : 3));
        // After dispatch the private bridge owns the native session. Drain it before releasing
        // the shared slot, even on UI cancellation. Killing it could strand a solver or CAD job.
        var token = heavy ? CancellationToken.None : lifetime.Token;
        using var child = new Process { StartInfo = CreateStartInfo(command) };
        ct.ThrowIfCancellationRequested();
        if (!child.Start()) throw new InvalidOperationException("设计引擎进程无法启动。");
        var output = child.StandardOutput.ReadToEndAsync(token);
        var diagnostics = child.StandardError.ReadToEndAsync(token);
        try
        {
            try { await child.StandardInput.WriteAsync(payload.GetRawText().AsMemory(), token).ConfigureAwait(false); }
            finally { child.StandardInput.Close(); }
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
                if (!heavy)
                {
                    try { child.Kill(); }
                    catch (InvalidOperationException) when (child.HasExited) { }
                }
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
