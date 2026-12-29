using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.Services.Design;

/// <summary>The UI lock is nominally 32°. The frozen model uses the measured chord axis.</summary>
public sealed record CrossSectionLayout(double ArmAngleDeg, string BraceTopology, bool CustomAngleMode)
{
    public const double MeasuredAngle = 31.890791801845708;
    public static CrossSectionLayout Mother { get; } = new(MeasuredAngle, "standard", false);
    // Retained for saved view bindings. Compiler eligibility comes from the M4 verdict.
    public bool IsConcept => CustomAngleMode;
    public bool IsMotherTemplate => !CustomAngleMode && BraceTopology == "standard";
    public bool NeedsL4 => !CustomAngleMode && !IsMotherTemplate;
    // Historical APDL files use their own static-only response schema, even for a
    // brace which the L4 compiler can now build. Never treat them as a modal run.
    public bool LegacyStaticOnly => !IsMotherTemplate;
    public const string CadBlock = "APDL_CONCEPT · 连续自定义倾角尚未进入 cad_verified_domain。请恢复锁定倾角，再核验所选腹杆。";

    public Task<Models.CadSupportDomainVerdict> AssessAsync(
        IReadOnlyDictionary<string, string>? zones = null, CancellationToken ct = default) =>
        new M4FacadeBridgeService().AssessCadSupportAsync(BraceTopology, CustomAngleMode, materialZones: zones, ct: ct);

    public void Validate()
    {
        var known = Wave2EContract.BraceTopologies.Contains(BraceTopology) ||
                    (!CustomAngleMode && BraceTopology is "pratt" or "warren");
        if (!Wave2EContract.IsControlledAngle(ArmAngleDeg) || !known ||
            (!CustomAngleMode && ArmAngleDeg != MeasuredAngle))
            throw new InvalidDataException("倾角、母型锁定状态或腹杆拓扑不符合受控范围。");
    }

    internal static CrossSectionLayout Read(JsonElement data)
    {
        if (!data.TryGetProperty("custom_angle_mode", out var mode))
        {
            if (data.TryGetProperty("arm_angle_deg", out _) || data.TryGetProperty("brace_topology", out _) ||
                data.TryGetProperty("n2_left", out _) || data.TryGetProperty("n2_right", out _))
                throw new InvalidDataException("APDL_CONCEPT · 侧别参数缺少明确的桌面倾角模式，不能按母型执行。");
            return Mother; // Pre-4B canonical symmetric requests.
        }
        var layout = new CrossSectionLayout(data.GetProperty("arm_angle_deg").GetDouble(),
            data.GetProperty("brace_topology").GetString() ?? "", mode.GetBoolean());
        layout.Validate();
        return layout;
    }
}

public enum MassCapMode
{
    None,
    Hard,
    SoftWaivable,
    PendingClarification
}

public enum CrossSectionFieldState
{
    DefaultPreset,
    UserSpecified,
    CarriedOver,
    EstimatedReference,
    PendingClarification,
    UserAdjustable
}

public sealed record CrossSectionNlParseOutcome(
    bool UsedLiveLlm,
    BridgeCrossSectionInput ParsedInput,
    IReadOnlyList<string> HardLocks,
    IReadOnlyList<string> SoftPreferences,
    IReadOnlyList<string> ClarificationQuestions,
    string Note,
    double? SoftMassCapKg = null,
    bool SoftMassWaivable = false,
    MassCapMode MassCapMode = MassCapMode.None,
    string? MassCapScope = null,
    bool RequiresLocalZoneCheck = false,
    IReadOnlyDictionary<string, CrossSectionFieldState>? FieldStates = null,
    IReadOnlyList<string>? DesignLocks = null);

public sealed record CrossSectionRepairSuggestion(
    bool UsedLiveLlm,
    CrossLayerFaultTarget FaultLayer,
    int N1,
    int N2,
    decimal ChordB,
    decimal ChordH,
    decimal ChordT,
    decimal WebT,
    decimal Col70T,
    bool WaiveSoftMassCap,
    string Reasoning,
    string Action = "PROPOSE_SPEC",
    string? AskField = null,
    string? TargetLocalZone = null);

public sealed record CrossSectionApdlResult(
    bool Succeeded,
    bool OverallPass,
    int AnsysErrors,
    int AnsysWarnings,
    int N1,
    int N2,
    double MassTotKg,
    double Lc2UyTipMm,
    double LimCantMm,
    double Lc2UyMidMm,
    double LimMidMm,
    double Lc2SmainMpa,
    double SAllowLc2Mpa,
    double Lc5UyTipMm,
    double FMode1Hz,
    double NfK4,
    double MaxEqErrPct,
    IReadOnlyList<string> Violations,
    string Workdir,
    string ErrorMessage = "")
{
    public Models.M4UniversalDesign? L4Design { get; init; }
    public bool EngineeringRelease => false;
}

public sealed record CrossSectionCadResult(
    bool Succeeded,
    int N1,
    int N2,
    string OutFolder,
    double VolCm3,
    double EstMassKg,
    int RedErrors,
    int YellowWarnings,
    string IsoBmpPath,
    string ErrorMessage = "",
    string AcceptanceStatusText = "",
    double? BRepWidthMm = null,
    double? BRepHeightMm = null,
    double? BRepGaugeMm = null,
    double? BRepPlatformYMm = null,
    IReadOnlyList<string>? ModifiedPartNames = null,
    string StaticClearanceText = "")
{
    public Models.M4UniversalDesign? L4Design { get; init; }
    public Models.M4CadManifest? L4Manifest { get; init; }
    public bool EngineeringRelease => false;
}

public sealed record CleanPiGpScalarPrediction(double Mean, double Std, double Ucb95, double Lower95, double Upper95);

public sealed record CleanPiGpPredictionSummary(
    CleanPiGpScalarPrediction MassKg,
    CleanPiGpScalarPrediction Lc2GlobalUyminMm,
    CleanPiGpScalarPrediction ComboBPeakMpa);

public sealed record CleanPiGpGateReadback(
    CleanPiGpGateDecision Decision,
    int TrainingPoolSize,
    string TrainingPoolSource,
    CleanPiGpPredictionSummary? Prediction,
    bool SurrogateRejected,
    string Advisory,
    string RawStatus)
{
    public string StatusText => RawStatus switch
    {
        CleanPiGpGateService.InDomainHighConfidence => "域内高置信 · 可用于候选排序，仍须实算",
        CleanPiGpGateService.BorderlineActiveVerifyRequired => "边界样本 · 请主动复核，须独立实算",
        _ => "域外或证据不足 · 代理拒判，须独立实算"
    };
}

/// <summary>
/// Connects the WPF desktop app to:
///  1. Live ILlmService + local JT/T 1430-2022 KB for NL cross-section parsing & cross-layer repair,
///     with a deterministic rule fallback when offline.
///  2. Verified variable-(N1,N2) ANSYS 18.0 parametric APDL generator (build_parametric_apdl.py).
///  3. Isolated SolidWorks 2018 generator with per-run evidence and acceptance gates (generate_car.py).
/// </summary>
public static class CrossSectionClosedLoopBridgeService
{
    public const double StandardGravityMps2 = 9.80665;

    public static HardLockValidationResult ValidateClosedLoopHardLocks(
        IReadOnlyDictionary<string, object?> proposal,
        IReadOnlyDictionary<string, object?> hardLocks) =>
        Wave3BClosedLoopGovernance.ValidateHardLocks(proposal, hardLocks);

    public static FinalAcceptanceGateResult EvaluateClosedLoopFinalGate(FinalAcceptanceGateInput input) =>
        Wave3BClosedLoopGovernance.EvaluateFinalAcceptance(input);

    public static CrossSectionReviewReviseResult ValidateReviewReviseRequest(
        CrossSectionReviewReviseRequest request) =>
        Wave3BClosedLoopGovernance.ValidateReviewRequest(request);

    public static Task<CrossSectionReviewReviseResult> ReviewReviseAsync(
        CrossSectionReviewReviseRequest request,
        Action<string>? onProgress = null,
        CancellationToken ct = default) =>
        CrossSectionSharedController.RunReviewReviseAsync(request, onProgress, ct);

    // Embed the same data that Ch5 reads. Native generation and saved CAD evidence
    // are distinct: a topology alone cannot qualify a new section or gauge.
    private static readonly JsonElement Space = ReadSpace();

    private static JsonElement ReadSpace()
    {
        using var stream = typeof(CrossSectionClosedLoopBridgeService).Assembly
            .GetManifestResourceStream("Ch5.design_space_contract.json")
            ?? throw new InvalidDataException("缺少 Ch5 设计空间契约");
        using var document = JsonDocument.Parse(stream);
        return document.RootElement.Clone();
    }

    public static decimal CadZeroPortalContactMaxChordHMm =>
        Space.GetProperty("native_copy").GetProperty("portal7_y_mm").GetDecimal();

    public static decimal Portal7OffsetMm(decimal heightMm) =>
        heightMm <= CadZeroPortalContactMaxChordHMm ? 0m :
            heightMm - CadZeroPortalContactMaxChordHMm + Space.GetProperty("native_copy").GetProperty("portal7_linked_gap_mm").GetDecimal();

    private static bool HasFrozenPortalLink(string? file, int n1, int n2,
        decimal b, decimal h, decimal t, decimal web, decimal col)
    {
        if (file is null || !File.Exists(file)) return false;
        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllBytes(file));
            var d = doc.RootElement;
            return d.ValueKind == JsonValueKind.Object &&
                d.TryGetProperty("portal7_offset_mm", out var offset) && offset.ValueKind == JsonValueKind.Number &&
                offset.TryGetDecimal(out var value) && value == Portal7OffsetMm(h) &&
                d.TryGetProperty("n1", out var a) && a.GetInt32() == n1 &&
                d.TryGetProperty("n2", out var c) && c.GetInt32() == n2 &&
                d.TryGetProperty("chord_mm", out var chord) &&
                chord.EnumerateArray().Select(x => x.GetDecimal()).SequenceEqual(new[] { b, h, t }) &&
                d.TryGetProperty("web_mm", out var w) && w.GetDecimal() == web &&
                d.TryGetProperty("col70_mm", out var column) && column.GetDecimal() == col;
        }
        catch (Exception ex) when (ex is JsonException or InvalidOperationException or FormatException or IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }

    internal static double GaugeNumericalZeroMm =>
        Space.GetProperty("apdl_supported_domain").GetProperty("nominal_tolerance_mm").GetDouble();

    public static bool CanRequestNativeCheck(int n1, int n2) =>
        Space.GetProperty("native_copy").GetProperty("pairs").EnumerateArray()
            .Any(pair => pair[0].GetInt32() == n1 && pair[1].GetInt32() == n2);

    public static bool IsApdlTopologySupported(int n1, int n2)
    {
        var domain = Space.GetProperty("apdl_supported_domain");
        static bool Within(int value, JsonElement range) =>
            value >= range[0].GetInt32() && value <= range[1].GetInt32();
        return Within(n1, domain.GetProperty("n1")) && Within(n2, domain.GetProperty("n2"));
    }

    private static string ResolvePath(string envVar, string fallback, string? repoRelative = null,
        [System.Runtime.CompilerServices.CallerFilePath] string sourceFile = "")
    {
        var env = Environment.GetEnvironmentVariable(envVar);
        if (!string.IsNullOrWhiteSpace(env)) return env.Trim();
        if (!string.IsNullOrWhiteSpace(repoRelative))
        {
            var dir = new DirectoryInfo(AppContext.BaseDirectory);
            for (var i = 0; i < 6 && dir is not null; i++, dir = dir.Parent)
            {
                var cand = Path.Combine(dir.FullName, repoRelative);
                if (File.Exists(cand) || Directory.Exists(cand)) return cand;
            }
            // Debug and Release outputs can be redirected outside the checkout. Prefer the
            // sources of the running assembly over a different checkout on the same machine.
            if (Path.IsPathFullyQualified(sourceFile) && File.Exists(sourceFile) &&
                new FileInfo(sourceFile).Directory?.Parent?.Parent?.Parent is { } checkout)
            {
                var fromBuild = Path.Combine(checkout.FullName, repoRelative);
                if (File.Exists(fromBuild)) return fromBuild;
            }
        }
        return fallback;
    }

    public static string DefaultAnsysPythonExe => ResolvePath("JC_ANSYS_PYTHON", @"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe");
    public static string DefaultSwPythonExe => ResolvePath("JC_SW_PYTHON", @"E:\SolidWorks_CAD_Workspace\.venv\Scripts\python.exe");
    public static string DefaultParametricApdlScript => ResolvePath(
        "JC_PARAMETRIC_APDL_SCRIPT",
        Path.Combine(AppPaths.RepositoryRoot ?? AppContext.BaseDirectory, "ThesisExperiments", "Ch5_CrossSectionDesign", "build_parametric_apdl.py"),
        Path.Combine("ThesisExperiments", "Ch5_CrossSectionDesign", "build_parametric_apdl.py"));
    public static string DefaultSwGeneratorScript => ResolvePath("JC_SW_GENERATOR_SCRIPT", @"E:\SolidWorks_CAD_Workspace\models\generate_car.py");
    public static string DefaultApdlRunsRoot => Simulation.SolverResultArchive.RunsRoot;
    public static string DefaultSwWorkspaceRoot => ResolvePath("JC_SW_WORKSPACE_ROOT", @"E:\SolidWorks_CAD_Workspace");

    // Compatibility query: at least one bound historical readback for these bay counts.
    // The current section, gauge, material and arm still need their own checks.
    public static bool IsCadVerifiedCoreTopology(int n1, int n2) =>
        Space.GetProperty("cad_verified_domain").GetProperty("verified").EnumerateArray()
            .Select(row => row.GetProperty("parameters"))
            .Any(p => p[0].GetInt32() == n1 && p[1].GetInt32() == n2);

    public static async Task<CrossSectionNlParseOutcome> ParseNaturalLanguageAsync(
        ILlmService? llmService,
        string userText,
        CancellationToken ct = default,
        BridgeCrossSectionInput? current = null)
    {
        if (llmService is not null && llmService.IsLiveLlmAvailable)
        {
            try
            {
                var kbExcerpt = LoadUnifiedKnowledgeExcerpt(userText + " 断面 轨距 净距 额定载荷");
                using var promptDocument = await CrossSectionSharedController.RunAsync("parser-prompt", new { }, ct: ct);
                var sysPrompt = promptDocument.RootElement.GetProperty("system").GetString()!;
                var context = current is null ? string.Empty :
                    $"当前表单（长度 mm，载荷 kN）：{JsonSerializer.Serialize(current)}\n这是对该任务的补充。保留未改条件；追加部位取并集，只检修某部位则替换范围，取消的部位移除；明确待定的值留空。\n";
                context += "\n本地六库命中条文（只作约束依据，不得用默认值补填客户条件）：\n" + kbExcerpt + "\n";
                var raw = await llmService.CompleteAgentPromptAsync(
                    sysPrompt,
                    $"{context}客户需求原文：\n{userText}\n\n请仅输出严格合法的单个 JSON 对象。",
                    cancellationToken: ct);
                using var parsedDocument = JsonDocument.Parse(ExtractFirstJsonObject(raw));
                object? prevState = current is null ? null : new
                {
                    bottom_width_mm = current.BottomWidthMm,
                    web_top_width_mm = current.WebTopWidthMm,
                    deck_total_width_mm = current.DeckTotalWidthMm,
                    girder_height_mm = current.GirderHeightMm,
                    is_streamlined_box = current.IsStreamlinedBox,
                    nose_tip_height_mm = current.NoseTipHeightMm,
                    rail_mode = current.RailMode,
                    rail_gauge_mm = current.RailGaugeMm,
                    walkway_to_soffit_mm = current.WalkwayToSoffitMm,
                    rated_load_kn = current.RatedLoadKn,
                    inspection_targets = current.InspectionTargets
                };
                using var normalized = await CrossSectionSharedController.RunAsync("normalize-requirement",
                    new { parsed = parsedDocument.RootElement.Clone(), text = userText, current_state = prevState }, ct: ct);
                return PreserveExplicitLayoutFacts(
                    ParseLlmJsonOutcomeCore(normalized.RootElement.GetRawText(), userText, current), userText, current);
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; }
            catch
            {
                // Fall back to deterministic rule parser cleanly if API fails/times out
            }
        }

        ct.ThrowIfCancellationRequested();
        return RuleParseNaturalLanguage(userText, current);
    }

    public static async Task<CrossSectionRepairSuggestion> ProposeCrossLayerRepairAsync(
        ILlmService? llmService,
        string customerText,
        BridgeCrossSectionInput bridge,
        CrossSectionCandidateResult currentGeom,
        CrossSectionApdlResult? latestApdl,
        decimal curB,
        decimal curH,
        decimal curT,
        decimal curWebT,
        decimal curCol70T,
        double? softMassCapKg = null,
        CancellationToken ct = default)
    {
        if (llmService is not null && llmService.IsLiveLlmAvailable)
        {
            try
            {
                var payload = JsonSerializer.Serialize(new
                {
                    customer_text = customerText,
                    knowledge_excerpt = LoadUnifiedKnowledgeExcerpt(customerText + " 挠度 刚度 断面 轨距 净距 走道板"),
                    bridge_constraints = new
                    {
                        bridge.BottomWidthMm,
                        bridge.WebTopWidthMm,
                        bridge.DeckTotalWidthMm,
                        bridge.GirderHeightMm,
                        bridge.RailMode,
                        bridge.RailGaugeMm,
                        bridge.RatedLoadKn,
                        soft_mass_cap_kg = softMassCapKg
                    },
                    current_candidate = new
                    {
                        n1 = currentGeom.N1,
                        n2 = currentGeom.N2,
                        chord = $"{curB:0}x{curH:0}x{curT:0}",
                        web_t = curWebT,
                        col70_t = curCol70T
                    },
                    geom_2d = new
                    {
                        geom_pass = currentGeom.IsFeasible,
                        currentGeom.MinClearanceMm,
                        currentGeom.WorstReachMm,
                        currentGeom.TowerEdgeGapMm,
                        violations = currentGeom.Violations.Select(v => new { v.Code, v.Detail })
                    },
                    apdl = latestApdl is null ? null : new
                    {
                        latestApdl.OverallPass,
                        latestApdl.MassTotKg,
                        latestApdl.Lc2UyTipMm,
                        latestApdl.Lc5UyTipMm,
                        lc5LimitMm = latestApdl.LimCantMm,
                        latestApdl.Lc2SmainMpa,
                        latestApdl.SAllowLc2Mpa,
                        latestApdl.Violations
                    }
                });

                var raw = await llmService.CompleteAgentPromptAsync(
                    BuildRepairSystemPrompt(),
                    "请基于以下工程冲突报告与客户原话输出下一步最优修正方案 JSON：\n" + payload,
                    cancellationToken: ct);
                return ParseRepairJson(raw, currentGeom.N1, currentGeom.N2, curB, curH, curT, curWebT, curCol70T);
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested) { throw; }
            catch
            {
                // Fall back cleanly to deterministic cross-layer repair rule
            }
        }

        ct.ThrowIfCancellationRequested();
        return DeterministicCrossLayerRepair(customerText, bridge, currentGeom, latestApdl, curB, curH, curT, curWebT, curCol70T);
    }

    internal static object DesignPayload(BridgeCrossSectionInput bridge, int n1, int n2,
        decimal b, decimal h, decimal t, decimal web, decimal col, Models.FiveDomainStateRecord? state = null)
    {
        object spec;
        if (state is null)
            spec = new { schema = 1, n1, n2, chord_mm = new[] { b, h, t }, web_mm = web, col70_mm = col, material = "Q355B", bridge };
        else
        {
            var profile = new { truss = state.TrussMaterialCode, portal = state.PortalMaterialCode,
                guard = state.GuardrailMaterialCode, plate = state.EffectivePlateMaterialCode,
                p16_mm = state.CrossSectionPlatformT, plate_mm = new[] { state.PlateMidT, state.PlateIncT, state.EffectivePlateKickT } };
            spec = new { schema = 2, n1, n2, chord_mm = new[] { b, h, t }, web_mm = web, col70_mm = col,
                material = profile.truss, material_profile = profile, bridge };
        }
        // Preserve existing hashes for the entire unshifted domain.
        if (h > CadZeroPortalContactMaxChordHMm)
        {
            var linked = JsonSerializer.SerializeToNode(spec)!.AsObject();
            linked["portal7_offset_mm"] = Portal7OffsetMm(h);
            return linked;
        }
        return spec;
    }

    public static string FreezeDesign(BridgeCrossSectionInput bridge, int n1, int n2,
        decimal b, decimal h, decimal t, decimal web, decimal col, Models.FiveDomainStateRecord? state = null,
        CrossSectionLayout? layout = null)
    {
        var bytes = DesktopRequest(bridge, n1, n2, b, h, t, web, col, state, layout ?? CrossSectionLayout.Mother);
        return StoreFrozenDesign(bytes);
    }

    internal static byte[] DesktopRequest(BridgeCrossSectionInput bridge, int n1, int n2,
        decimal b, decimal h, decimal t, decimal web, decimal col, Models.FiveDomainStateRecord? state,
        CrossSectionLayout layout)
    {
        layout.Validate();
        var spec = JsonSerializer.SerializeToNode(DesignPayload(bridge, n1, n2, b, h, t, web, col, state))!.AsObject();
        spec["arm_angle_deg"] = layout.ArmAngleDeg;
        spec["brace_topology"] = layout.BraceTopology;
        spec["custom_angle_mode"] = layout.CustomAngleMode;
        if (state is not null && state.WindPressurePa != 125.0)
            spec["bridge"]!["wind_q_pa"] = state.WindPressurePa;
        return JsonSerializer.SerializeToUtf8Bytes(spec, new JsonSerializerOptions { WriteIndented = true });
    }

    // Keep the original, sealed 3A routing decision available to legacy callers.
    internal static async Task<string> ReadCleanGateAsync(byte[] payload)
    {
        using var doc = await RunScreenAsync("--gate", payload, CancellationToken.None);
        return ValidateLegacyGate(doc.RootElement);
    }

    internal static async Task<CleanPiGpGateReadback> ReadCleanGateResultAsync(byte[] payload, CancellationToken ct = default)
    {
        using var doc = await RunScreenAsync("--gate", payload, ct);
        ValidateLegacyGate(doc.RootElement);
        return ParseScreen(doc.RootElement, doc.RootElement.GetProperty("screening_metrics"));
    }

    internal static async Task<IReadOnlyList<CleanPiGpGateReadback>> ScreenCandidatesAsync(
        IReadOnlyList<byte[]> requests, CancellationToken ct = default)
    {
        if (requests.Count == 0) return [];
        var candidates = requests.Select((bytes, index) =>
        {
            var spec = System.Text.Json.Nodes.JsonNode.Parse(bytes)!.AsObject();
            spec["candidate_id"] = index;
            return spec;
        }).ToArray();
        using var doc = await RunScreenAsync("--screen-candidates", JsonSerializer.SerializeToUtf8Bytes(candidates), ct);
        var root = doc.RootElement;
        var rows = root.GetProperty("candidates");
        if (rows.GetArrayLength() != candidates.Length) throw new InvalidDataException("预筛返回数量不一致。");
        var results = new List<CleanPiGpGateReadback>(candidates.Length);
        foreach (var row in rows.EnumerateArray())
        {
            if (row.GetProperty("candidate_id").GetInt32() != results.Count ||
                root.GetProperty("training_pool_size").GetInt32() != row.GetProperty("training_pool_size").GetInt32() ||
                root.GetProperty("training_pool_source").GetString() != row.GetProperty("training_pool_source").GetString())
                throw new InvalidDataException("候选顺序或预筛训练池不一致。");
            results.Add(ParseScreen(row, row));
        }
        return results;
    }

    private static async Task<JsonDocument> RunScreenAsync(string mode, byte[] payload, CancellationToken ct)
    {
        ct.ThrowIfCancellationRequested();
        var start = new ProcessStartInfo(DefaultAnsysPythonExe)
        {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-X");
        start.ArgumentList.Add("utf8");
        start.ArgumentList.Add(Path.Combine(Path.GetDirectoryName(DefaultParametricApdlScript)!, "wave4b_layout.py"));
        start.ArgumentList.Add(mode);
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeout.CancelAfter(TimeSpan.FromSeconds(25));
        using var process = Process.Start(start) ?? throw new IOException("无法执行本地预筛。");
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        try
        {
            await process.StandardInput.BaseStream.WriteAsync(payload, timeout.Token).ConfigureAwait(false);
            process.StandardInput.Close();
            await process.WaitForExitAsync(timeout.Token).ConfigureAwait(false);
            await errors.ConfigureAwait(false);
            if (process.ExitCode != 0) throw new InvalidDataException("未取得有效的 Clean 预筛结果。");
            return JsonDocument.Parse(await output.ConfigureAwait(false));
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            throw new TimeoutException("本地只读预筛超时。");
        }
        finally
        {
            // Only this invocation of the read-only Python child belongs to us.
            try { if (!process.HasExited) process.Kill(); } catch (InvalidOperationException) { }
        }
    }

    private static string ValidateLegacyGate(JsonElement r)
    {
        var status = r.GetProperty("status").GetString();
        if (!r.GetProperty("final_ansys_required").GetBoolean() ||
            r.GetProperty("allow_surrogate_sort").GetBoolean() != (status == CleanPiGpGateService.InDomainHighConfidence) ||
            r.GetProperty("direct_ansys_required").GetBoolean() == (status == CleanPiGpGateService.InDomainHighConfidence))
            throw new InvalidDataException("门控的判定与允许动作不符。");
        if (status == CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly)
            return "域外或证据不足 · 代理拒判，须独立实算";
        if (r.GetProperty("clean_training_sample_count").GetInt32() < 4 || !r.GetProperty("clean_only").GetBoolean() ||
            !r.GetProperty("quarantine_excluded").GetBoolean())
            throw new InvalidDataException("训练池来源不完整。");
        var check = CleanPiGpGateService.Evaluate(new("0A-3A", r.GetProperty("clean_training_sample_count").GetInt32(),
            true, true, true, r.GetProperty("max_ard_distance").GetDouble(), r.GetProperty("max_kernel_correlation").GetDouble(),
            r.GetProperty("relative_prediction_uncertainty").GetDouble()));
        if (check.OodStatus != status) throw new InvalidDataException("门控双端复核不一致。");
        return check.AllowSurrogateDecision ? "域内高置信 · 可用于候选排序，仍须实算" : "边界样本 · 请主动复核，须独立实算";
    }

    internal static CleanPiGpGateReadback ParseScreen(JsonElement item, JsonElement metrics)
    {
        var status = item.GetProperty("ood_status").GetString();
        int size = item.GetProperty("training_pool_size").GetInt32();
        var source = item.GetProperty("training_pool_source").GetString();
        if ((size, source) is not ((56, "wave4c_clean_dataset.csv") or (42, "clean_pigp_v3_dataset.csv")))
            throw new InvalidDataException("Clean 训练池来源与样本数不匹配。");
        bool rejected = item.GetProperty("surrogate_rejected").GetBoolean();
        var pred = item.GetProperty("prediction");
        if (rejected != (status == CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly) ||
            rejected != (pred.ValueKind == JsonValueKind.Null) ||
            (rejected && item.TryGetProperty("intervals95", out _)))
            throw new InvalidDataException("预筛拒判标记与预测值冲突。");

        double Metric(string key) => metrics.GetProperty(key).ValueKind == JsonValueKind.Null && rejected
            ? double.NaN : metrics.GetProperty(key).GetDouble();
        var decision = CleanPiGpGateService.Evaluate(new(CleanPiGpGateService.ConventionVersion, size, true, true,
            !rejected, Metric("max_ard_distance"), Metric("max_kernel_correlation"), Metric("relative_prediction_uncertainty")));
        if (status != decision.OodStatus) throw new InvalidDataException("预筛结果与本地门控不一致。");

        CleanPiGpScalarPrediction Read(string key)
        {
            var row = pred.GetProperty(key);
            var interval = item.GetProperty("intervals95").GetProperty(key);
            var value = new CleanPiGpScalarPrediction(row.GetProperty("mean").GetDouble(),
                row.GetProperty("std").GetDouble(), row.GetProperty("ucb95").GetDouble(),
                interval[0].GetDouble(), interval[1].GetDouble());
            if (!new[] { value.Mean, value.Std, value.Ucb95, value.Lower95, value.Upper95 }.All(double.IsFinite)
                || value.Std < 0 || value.Mean < 0 || value.Ucb95 < value.Mean ||
                value.Lower95 > value.Mean || value.Upper95 < value.Mean)
                throw new InvalidDataException("预筛统计量或区间无效。");
            return value;
        }
        var prediction = rejected ? null : new CleanPiGpPredictionSummary(
            Read("mass_kg"), Read("lc2_global_uymin_mm"), Read("combo_b_peak_mpa"));
        return new(decision, size, source!, prediction, rejected,
            item.GetProperty("surrogate_advisory").GetString()!, status!);
    }

    private static string StoreFrozenDesign(byte[] bytes)
    {
        var hash = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)).ToLowerInvariant();
        var root = Path.Combine(DefaultApdlRunsRoot, "section_designs");
        Directory.CreateDirectory(root);
        var file = Path.Combine(root, hash + ".json");
        if (!File.Exists(file))
        {
            var temp = Path.Combine(root, Guid.NewGuid().ToString("N") + ".tmp");
            File.WriteAllBytes(temp, bytes);
            try { File.Move(temp, file); }
            catch (IOException) when (File.Exists(file)) { File.Delete(temp); }
        }
        if (!File.ReadAllBytes(file).AsSpan().SequenceEqual(bytes))
            throw new IOException("联合设计参数文件校验失败。");
        return file;
    }

    private static bool MatchesFrozenDesign(JsonElement audit, string? file)
    {
        if (file is null) return true;
        var expected = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(file)));
        return audit.TryGetProperty("request_sha256", out var digest) &&
            string.Equals(digest.GetString(), expected, StringComparison.OrdinalIgnoreCase);
    }

    private static string JointArguments(string stage, string file, string tag)
    {
        var runner = Path.Combine(Path.GetDirectoryName(DefaultParametricApdlScript)!, "run_section_design.py");
        return $"\"{runner}\" {stage} --spec \"{file}\" --tag {tag}";
    }

    private static string RequireFrozenHash(string file, byte[] bytes)
    {
        var hash = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(bytes)).ToLowerInvariant();
        if (!string.Equals(Path.GetFileNameWithoutExtension(file), hash, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("冻结文件名与内容摘要不匹配。");
        return hash;
    }

    // Shared by the live runner and the solver-free, in-memory CLI regression.
    public static string BuildFrozenApdlArguments(string file, string tag, CrossSectionLayout layout,
        bool run, bool modal = false, bool footprint = false)
    {
        layout.Validate();
        if (!Regex.IsMatch(tag, @"\A[A-Za-z0-9_-]{1,64}\z") || file.Contains('"'))
            throw new ArgumentException("无效的任务标识或冻结文件路径。");
        var bytes = File.ReadAllBytes(file);
        using var doc = JsonDocument.Parse(bytes);
        if (CrossSectionLayout.Read(doc.RootElement) != layout)
            throw new InvalidDataException("当前倾角或拓扑与冻结参数不一致。");
        var hash = RequireFrozenHash(file, bytes);
        var flags = layout.LegacyStaticOnly ? "" : " --figures" + (modal ? " --modal" : "") + (footprint ? " --footprint" : "");
        return $"\"{DefaultParametricApdlScript}\" --spec \"{file}\" --tag {tag} --request-sha256 {hash} " +
            $"--arm-angle-deg {layout.ArmAngleDeg.ToString("R", CultureInfo.InvariantCulture)} --brace-topology {layout.BraceTopology}" +
            (layout.CustomAngleMode ? " --custom-angle" : "") + flags + (run ? " --run" : "");
    }

    public static async Task<CrossSectionApdlResult> RunParametricApdlAsync(
        int n1,
        int n2,
        decimal upperB,
        decimal upperH,
        decimal upperT,
        decimal lowerB,
        decimal lowerH,
        decimal lowerT,
        decimal webT,
        decimal col70T,
        double liveKn,
        bool runModal = false,
        Action<string>? onProgress = null,
        CancellationToken ct = default,
        string? designFile = null, bool footprint = false, CrossSectionLayout? layout = null)
    {
        var pyExe = File.Exists(DefaultAnsysPythonExe) ? DefaultAnsysPythonExe : "python";
        var tag = $"wpf_apdl_{n1}_{n2}_{Guid.NewGuid():N}";
        var workdir = Path.Combine(DefaultApdlRunsRoot, tag);
        var modalFlag = runModal ? " --modal" : string.Empty;
        var args =
            $"\"{DefaultParametricApdlScript}\" --n1 {n1} --n2 {n2} " +
            $"--upper {upperB.ToString(CultureInfo.InvariantCulture)},{upperH.ToString(CultureInfo.InvariantCulture)},{upperT.ToString(CultureInfo.InvariantCulture)} " +
            $"--lower {lowerB.ToString(CultureInfo.InvariantCulture)},{lowerH.ToString(CultureInfo.InvariantCulture)},{lowerT.ToString(CultureInfo.InvariantCulture)} " +
            $"--web-t {webT.ToString(CultureInfo.InvariantCulture)} --col70-t {col70T.ToString(CultureInfo.InvariantCulture)} " +
            $"--live-kn {liveKn.ToString("0.###", CultureInfo.InvariantCulture)} " +
            $"--workdir \"{workdir}\" --jobname wpf{n1}{n2}{modalFlag} --run";

        if (designFile is null && layout is not null)
            return FailedApdl(n1, n2, "倾角与拓扑必须和桥梁参数一起冻结。");
        if (designFile is not null)
        {
            var bytes = File.ReadAllBytes(designFile);
            using var frozen = JsonDocument.Parse(bytes);
            var data = frozen.RootElement;
            if (data.GetProperty("n1").GetInt32() != n1 || data.GetProperty("n2").GetInt32() != n2)
                return FailedApdl(n1, n2, "冻结节数与当前选择不一致。");
            if (layout is not null || data.TryGetProperty("custom_angle_mode", out _))
            {
                layout ??= CrossSectionLayout.Read(data);
                if (layout.NeedsL4)
                {
                    if (CrossSectionLayout.Read(data) != layout)
                        return FailedApdl(n1, n2, "当前倾角或拓扑与冻结参数不一致。");
                    RequireFrozenHash(designFile, bytes);
                    var request = M4SectionAdapter.FromFrozen(data, layout);
                    var service = new M4FacadeBridgeService();
                    var analysis = await service.DesignUniversalAsync(request, ct);
                    var note = analysis.Ready ? "L4 逐工况校核完成，未执行传统 APDL。"
                        : analysis.CadSupportDomain.SupportedBySwCompiler ? "L4 逐工况或制造校核未通过。"
                        : analysis.CadSupportDomain.Explanation;
                    onProgress?.Invoke(note);
                    return FailedApdl(n1, n2, note) with { L4Design = analysis };
                }
                args = BuildFrozenApdlArguments(designFile, tag, layout, run: true, modal: runModal, footprint: footprint);
                if (layout.LegacyStaticOnly) workdir = Path.Combine(DefaultApdlRunsRoot, "wave4b_ui_concept", tag);
            }
            else
            {
                // Historical calibrated controller output has no side fields.
                _ = CrossSectionLayout.Read(data);
                args = JointArguments("apdl", designFile, tag) + modalFlag + " --figures" + (footprint ? " --footprint" : "");
            }
        }
        // Only the legacy solver needs a macro and a calibrated bay-count mapping.
        if (!IsApdlTopologySupported(n1, n2))
            return FailedApdl(n1, n2, $"MAPPING_REVIEW_REQUIRED · ({n1},{n2}) 的 APDL 节数映射待复核。");
        if (!File.Exists(DefaultParametricApdlScript))
        {
            return FailedApdl(n1, n2, $"未找到参数化 APDL 生成脚本：{DefaultParametricApdlScript}");
        }

        var concept = layout?.LegacyStaticOnly == true;
        onProgress?.Invoke($"正在调用 ANSYS 18.0 实算 ({n1},{n2}) {upperB:0}×{upperH:0}×{upperT:0} / 腹杆 {webT:0}mm @ {liveKn:0.##} kN ...");
        var (exitCode, stdout, stderr) = await RunProcessAsync(pyExe, args, ct);
        var auditFile = Path.Combine(workdir, concept ? "wpf_result.json" : "apdl_audit.json");
        if (exitCode != 0 || !File.Exists(auditFile))
        {
            var errDetail = string.IsNullOrWhiteSpace(stderr) ? stdout : stderr;
            if (exitCode == 2 && stdout.Contains("MAPPING_REVIEW_REQUIRED", StringComparison.Ordinal))
                return FailedApdl(n1, n2, $"命令流映射待复核，未启动求解。{stdout.Trim()}");
            return FailedApdl(n1, n2, $"ANSYS 18.0 执行失败 (exit={exitCode})：{errDetail.Trim()}");
        }

        using var doc = JsonDocument.Parse(await File.ReadAllTextAsync(auditFile, ct));
        var root = doc.RootElement;
        if (!MatchesFrozenDesign(root, designFile))
            return FailedApdl(n1, n2, $"求解记录与当前设计参数不匹配：{auditFile}");
        if (concept)
        {
            var frame = root.GetProperty("meta").GetProperty("frame_2e").GetProperty("layout");
            if (!root.GetProperty("concept_only").GetBoolean() || root.GetProperty("engineering_release").GetBoolean() ||
                root.GetProperty("whole_vehicle_verified").GetBoolean() ||
                frame.GetProperty("arm_angle_deg").GetDouble() != layout!.ArmAngleDeg ||
                frame.GetProperty("brace_topology").GetString() != layout.BraceTopology)
                return FailedApdl(n1, n2, "APDL_CONCEPT 回读与冻结拓扑、倾角或验收域不符。");
        }
        var audit = root.GetProperty("audit");
        if (audit.TryGetProperty("evidence_status", out var status) && status.GetString() == "MISSING_RESULT")
            return FailedApdl(n1, n2, "缺少有限元结果，须补算：" + audit.GetProperty("violations").ToString());
        var kr = audit.GetProperty("key_responses");
        var lims = audit.GetProperty("limits");
        var hasStiffness = audit.TryGetProperty("static_stiffness", out var stiffness)
            && stiffness.GetProperty("step").GetString() == "LC5";
        var eq = audit.GetProperty("eq_err_pct");
        var maxEq = new[] { "lc1", "lc2", "lc5", "lc6" }
            .Select(k => eq.TryGetProperty(k, out var el) ? el.GetDouble() : 0.0)
            .Max();
        var violations = audit.GetProperty("violations").EnumerateArray().Select(x => x.GetString() ?? string.Empty).ToList();
        var patchesOk = !footprint && !root.TryGetProperty("independent_patches_pass", out _)
            || DesignRequirementMemory.ValidPatches(root);
        if (!patchesOk) violations.Add("P11/P16/P18 独立踩踏局部复核未通过或证据缺失");
        var nfK4 = audit.TryGetProperty("fatigue_e4_gb3811", out var fat) && fat.TryGetProperty("nf_k4", out var nfk)
            ? nfk.GetDouble()
            : 0.0;

        return new CrossSectionApdlResult(
            Succeeded: root.GetProperty("ok").GetBoolean(),
            OverallPass: !concept && patchesOk && audit.GetProperty("overall_pass").GetBoolean(),
            AnsysErrors: root.GetProperty("ansys_errors").GetInt32(),
            AnsysWarnings: root.GetProperty("ansys_warnings").GetInt32(),
            N1: n1,
            N2: n2,
            MassTotKg: kr.GetProperty("mass_tot_kg").GetDouble(),
            Lc2UyTipMm: kr.GetProperty("lc2_uytip_mm").GetDouble(),
            LimCantMm: hasStiffness ? stiffness.GetProperty("cant_limit_mm").GetDouble() : lims.GetProperty("lim_cant_mm").GetDouble(),
            Lc2UyMidMm: kr.GetProperty("lc2_uymid_mm").GetDouble(),
            LimMidMm: lims.GetProperty("lim_mid_mm").GetDouble(),
            Lc2SmainMpa: kr.GetProperty("lc2_smain_mpa").GetDouble(),
            SAllowLc2Mpa: lims.GetProperty("s_allow_lc2_mpa").GetDouble(),
            Lc5UyTipMm: hasStiffness ? stiffness.GetProperty("cant_mm").GetDouble() : kr.GetProperty("lc5_uytip_mm").GetDouble(),
            FMode1Hz: kr.TryGetProperty("f_mode1_hz", out var fm) ? fm.GetDouble() : 0.0,
            NfK4: nfK4,
            MaxEqErrPct: maxEq,
            Violations: violations,
            Workdir: workdir);
    }

    public static async Task<CrossSectionCadResult> RunSolidWorksRebuildAsync(
        int n1,
        int n2,
        decimal chordB,
        decimal chordH,
        decimal chordT,
        decimal webT,
        decimal col70T,
        Action<string>? onProgress = null,
        CancellationToken ct = default,
        string? designFile = null,
        bool allowExtendedTopology = false)
    {
        if (designFile is not null)
        {
            try
            {
                var bytes = File.ReadAllBytes(designFile);
                using var frozen = JsonDocument.Parse(bytes);
                var data = frozen.RootElement;
                var layout = CrossSectionLayout.Read(data);
                if (!layout.IsMotherTemplate)
                {
                    RequireFrozenHash(designFile, bytes);
                    if (data.GetProperty("n1").GetInt32() != n1 || data.GetProperty("n2").GetInt32() != n2)
                        throw new InvalidDataException("冻结节数与当前选择不一致。");
                    var verdict = await layout.AssessAsync(M4SectionAdapter.FrozenZones(data), ct);
                    if (!verdict.SupportedBySwCompiler)
                        return new(false, n1, n2, "", 0, 0, -1, 0, "",
                            layout.CustomAngleMode ? CrossSectionLayout.CadBlock : verdict.Explanation);
                    // A native mother-model result would misrepresent a generated Level-3 assembly.
                    // Compile a new IR from the actual bridge and return its distinct evidence instead.
                    var request = M4SectionAdapter.FromFrozen(frozen.RootElement, layout);
                    var service = new M4FacadeBridgeService();
                    var analysis = await service.DesignUniversalAsync(request, ct);
                    if (!analysis.Ready)
                        return new CrossSectionCadResult(false, n1, n2, "", 0, 0, -1, 0, "",
                            analysis.CadSupportDomain.SupportedBySwCompiler
                                ? "L4 逐工况或制造校核未通过。" : analysis.CadSupportDomain.Explanation)
                            { L4Design = analysis };
                    var irFolder = Path.Combine(AppPaths.UserWorkspace, "L4", "cad-" + Guid.NewGuid().ToString("N"));
                    var ir = await service.CadManifestAsync(analysis, irFolder, ct);
                    return new CrossSectionCadResult(false, n1, n2, irFolder, 0, ir.Summary.MassKg, 0, 0, "",
                        AcceptanceStatusText: "L4 清单编译完成，未执行原生重建。engineering_release: false")
                        { L4Design = analysis, L4Manifest = ir };
                }
            }
            catch (Exception ex) when (ex is IOException or JsonException or InvalidDataException or
                InvalidOperationException or FormatException or KeyNotFoundException or UnauthorizedAccessException)
            {
                return new(false, n1, n2, "", 0, 0, -1, 0, "", $"冻结设计无法核对，已阻止原生重建。{ex.Message}");
            }
        }
        // The legacy explicit override applies only to isolated generator trials.
        // Canonical designs must pass the Ch5 mapping check before native execution.
        var explicitTrial = allowExtendedTopology && designFile is null && IsApdlTopologySupported(n1, n2);
        // Only the canonical Ch5 runner can admit isolated 2B/2C points. It checks
        // the exact dimensions, gauge, arm, materials and topology before solving.
        var checkFrozenPoint = designFile is not null && IsCadVerifiedCoreTopology(n1, n2);
        var missingOffset = chordH > CadZeroPortalContactMaxChordHMm &&
            !HasFrozenPortalLink(designFile, n1, n2, chordB, chordH, chordT, webT, col70T);
        if (missingOffset ||
            (!explicitTrial && !checkFrozenPoint && !CanRequestNativeCheck(n1, n2)))
        {
            var reason = missingOffset
                ? $"PORTAL7_OFFSET_REQUIRED · 固定侧门架投影余量 {CadZeroPortalContactMaxChordHMm - chordH:0.###} mm，需联动偏移。"
                : $"NATIVE_TOPOLOGY_READBACK_REQUIRED · ({n1},{n2}) 需原生重建与回读。";
            var admission = IsApdlTopologySupported(n1, n2) ? "READY_FOR_APDL_ONLY" : "MAPPING_REVIEW_REQUIRED";
            return new CrossSectionCadResult(false, n1, n2, string.Empty, 0, 0, -1, 0, string.Empty,
                $"{admission} · {reason} 具体构型还须通过几何审计。");
        }
        if (!File.Exists(DefaultSwGeneratorScript))
        {
            return new CrossSectionCadResult(false, n1, n2, string.Empty, 0, 0, -1, 0, string.Empty, $"未找到 SolidWorks 生成脚本：{DefaultSwGeneratorScript}");
        }

        // The joint runner validates FE data first, then starts its own SolidWorks interpreter.
        var interpreter = designFile is null ? DefaultSwPythonExe : DefaultAnsysPythonExe;
        var pyExe = File.Exists(interpreter) ? interpreter : "python";
        var folder = designFile is null ? $"wpf_car_{n1}_{n2}_{Guid.NewGuid():N}" : $"wpf_{Guid.NewGuid():N}";
        var chordArg = (chordB != 70m || chordH != 70m || chordT != 5m)
            ? $" --chord {chordB.ToString(CultureInfo.InvariantCulture)},{chordH.ToString(CultureInfo.InvariantCulture)},{chordT.ToString(CultureInfo.InvariantCulture)}"
            : string.Empty;
        var webArg = webT != 5m ? $" --web-t {webT.ToString(CultureInfo.InvariantCulture)}" : string.Empty;
        var colArg = col70T != 5m ? $" --col70-t {col70T.ToString(CultureInfo.InvariantCulture)}" : string.Empty;
        var args = $"\"{DefaultSwGeneratorScript}\" --jobs {n1},{n2},{folder}{chordArg}{webArg}{colArg}";

        if (designFile is not null)
        {
            args = JointArguments("cad", designFile, folder);
            onProgress?.Invoke($"已冻结当前参数，正在复核有限元记录并准备副本 {folder}。");
        }
        onProgress?.Invoke($"正在生成并校核当前方案的 SolidWorks 三维装配 ({n1},{n2}) ...");
        var (exitCode, stdout, stderr) = await RunProcessAsync(pyExe, args, ct);
        var exportDir = Path.Combine(DefaultSwWorkspaceRoot, "exports", "oem_span_v1");
        var joined = Path.Combine(DefaultApdlRunsRoot, folder, "native_joined.json");
        var managed = designFile is not null && File.Exists(joined);
        var modelStore = Path.Combine(DefaultSwWorkspaceRoot, "models");
        if (managed)
        {
            modelStore = Path.Combine(modelStore, "wave2_2c_20261218");
            exportDir = modelStore;
        }
        var model = Path.Combine(modelStore, folder);
        var auditPath = managed ? joined : Path.Combine(exportDir, $"{folder}_audit.json");
        var isoPath = Path.Combine(exportDir, $"{folder}_iso.bmp");
        if (exitCode != 0 || !File.Exists(auditPath))
        {
            var detail = (string.IsNullOrWhiteSpace(stderr) ? stdout : stderr).Trim();
            var messages = detail.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
            var cause = messages.LastOrDefault(s => s.StartsWith("RuntimeError:", StringComparison.Ordinal)
                || s.StartsWith("ValueError:", StringComparison.Ordinal)) ?? messages.LastOrDefault() ?? "缺少装配回读。";
            if (cause.Length > 350) cause = cause[..350] + "…";
            return new CrossSectionCadResult(false, n1, n2, folder, 0, 0, -1, 0, string.Empty,
                $"重建未完成（{folder}，退出码 {exitCode}）。{cause}");
        }

        using var doc = JsonDocument.Parse(await File.ReadAllTextAsync(auditPath, ct));
        var root = doc.RootElement;
        if (!MatchesFrozenDesign(root, designFile) ||
            (managed && (!root.TryGetProperty("design_file", out var boundDesign) ||
                         !string.Equals(boundDesign.GetString(), Path.Combine(model, "design.json"), StringComparison.OrdinalIgnoreCase))))
            return new CrossSectionCadResult(false, n1, n2, folder, 0, 0, -1, 0, string.Empty,
                $"CAD 记录与当前设计参数不匹配：{auditPath}");
        var topAud = root.GetProperty("top_audit");
        var materialPending = root.TryGetProperty("joint_acceptance", out var acceptance) &&
            acceptance.TryGetProperty("geometry_verified_material_pending", out var pending) && pending.GetBoolean();
        if (acceptance.ValueKind != JsonValueKind.Object || !acceptance.TryGetProperty("cad", out var cad) ||
            cad.ValueKind != JsonValueKind.Object)
            return new CrossSectionCadResult(false, n1, n2, folder, 0, 0, -1, 0, isoPath,
                $"缺少关联校核记录。{auditPath}");
        var passed = acceptance.TryGetProperty("cad_cae_correspondence_verified", out var verified)
            && verified.ValueKind == JsonValueKind.True;
        var accepted = materialPending || passed;
        var issues = new List<string>();
        if (!accepted)
        {
            bool Flag(string k) => acceptance.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.True;
            if (!Flag("measured_mechanics_pass")) issues.Add("力学复核未通过或证据不足");
            if (!Flag("stair_mapping_current") || !Flag("stair_cad_readback_match")) issues.Add("斜梯映射待核");
            if (Flag("p18_connection_pending")) issues.Add("P18 支承待核");
            if (Flag("lower_chord_reference_pending")) issues.Add("下弦基准待核");
            if (acceptance.TryGetProperty("stair_reference", out var reference) && reference.GetString()=="nominal_unmeasured")
                issues.Add("斜梯仍使用名义坐标");
            if (cad.TryGetProperty("issues", out var items) && items.ValueKind == JsonValueKind.Array)
                foreach (var problem in items.EnumerateArray())
                    issues.Add(problem.GetString() switch
                    {
                        "CAD_MATERIAL_AND_THICKNESS_READBACK_REQUIRED" => "材料与板厚待核",
                        "CAD_COMPONENT_PLACEMENT_UNVERIFIED" => "装配定位待核",
                        "CAD_CONTINUOUS_MIDSPAN_UNVERIFIED" => "连续内跨中跨补偿待核",
                        "P16_CAD_THICKNESS_UNVERIFIED" => "P16 厚度待核",
                        _ => "零件与装配记录待核"
                    });
            if (issues.Count == 0) issues.Add("参数对应证据未齐");
        }
        var modParts = new List<string>();
        var modSeen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        void AddModPart(string? relOrName)
        {
            if (!string.IsNullOrWhiteSpace(relOrName) && modSeen.Add(relOrName.Trim()))
                modParts.Add(relOrName.Trim());
        }
        if (root.TryGetProperty("parts", out var partsEl) && partsEl.ValueKind == JsonValueKind.Array)
        {
            foreach (var p in partsEl.EnumerateArray())
            {
                if (p.TryGetProperty("part", out var pn) && pn.ValueKind == JsonValueKind.String)
                    AddModPart(pn.GetString());
            }
        }
        if (root.TryGetProperty("section_upgrades", out var suEl) && suEl.ValueKind == JsonValueKind.Array)
        {
            foreach (var entry in suEl.EnumerateArray())
            {
                var changed = false;
                if (entry.TryGetProperty("applied", out var apEl) && apEl.ValueKind == JsonValueKind.Array)
                {
                    foreach (var row in apEl.EnumerateArray())
                    {
                        if (row.ValueKind == JsonValueKind.Array && row.GetArrayLength() >= 3 &&
                            row[1].ValueKind == JsonValueKind.Number && row[2].ValueKind == JsonValueKind.Number &&
                            Math.Abs(row[2].GetDouble() - row[1].GetDouble()) > 0.01)
                        {
                            changed = true;
                            break;
                        }
                    }
                }
                if (!changed) continue;
                var rel = entry.TryGetProperty("rel", out var rEl) && rEl.ValueKind == JsonValueKind.String ? rEl.GetString()
                    : (entry.TryGetProperty("part", out var pEl) && pEl.ValueKind == JsonValueKind.String ? pEl.GetString() : null);
                AddModPart(rel);
            }
        }
        if (root.TryGetProperty("continuous_midspan", out var cmEl) && cmEl.ValueKind == JsonValueKind.Object
            && cmEl.TryGetProperty("edited_parts", out var epEl) && epEl.ValueKind == JsonValueKind.Array)
        {
            foreach (var entry in epEl.EnumerateArray())
            {
                if (entry.TryGetProperty("part", out var pEl) && pEl.ValueKind == JsonValueKind.String)
                    AddModPart("桁架1/" + pEl.GetString());
            }
        }
        double? ReadOptDouble(JsonElement parent, string prop) =>
            parent.TryGetProperty(prop, out var el) && el.ValueKind == JsonValueKind.Number ? el.GetDouble() : null;
        double? brepW = null, brepH = null, brepG = null, brepPlatY = null;
        if (root.TryGetProperty("brep_metrology", out var bm) && bm.ValueKind == JsonValueKind.Object)
        {
            brepW = ReadOptDouble(bm, "overall_width_mm");
            brepH = ReadOptDouble(bm, "overall_height_mm");
            brepG = ReadOptDouble(bm, "portal_gauge_mm");
            brepPlatY = ReadOptDouble(bm, "fixed_platform_y_mm");
        }
        var offsets = "";
        if (acceptance.TryGetProperty("native_datum_review", out var review) && review.ValueKind == JsonValueKind.Object)
        {
            if (ReadOptDouble(review,"p13_max_offset_mm") is double s13 && ReadOptDouble(review,"p20_max_offset_mm") is double s20)
                offsets = $" | 支承中心最大坐标差 P13 {s13:0.00} / P20 {s20:0.00} mm";
            if (review.TryGetProperty("issues", out var reviewItems) && reviewItems.GetArrayLength() > 0)
            {
                accepted = false;
                issues.Add("实体与计算坐标待核");
            }
        }
        var clearance = SummarizeStaticProjection(root);
        if (!clearance.Consistent && designFile is not null)
        {
            accepted = false;
            issues.Add("车桥静态净距待复核");
        }
        var interference = cad.TryGetProperty("interference_count",out var c) && c.ValueKind == JsonValueKind.Number
            ? $"装配干涉 {c.GetInt32()} 处" : "干涉未核";
        var reviewText = accepted ? "" : $"副本已生成，联合校核待确认。{string.Join("、",issues.Distinct())} | {interference}{offsets}";
        return new CrossSectionCadResult(
            Succeeded: accepted,
            N1: n1,
            N2: n2,
            OutFolder: model,
            VolCm3: root.GetProperty("vol_cm3").GetDouble(),
            EstMassKg: ReadOptDouble(root, "cad_total_kg") ?? root.GetProperty("est_mass_q355_kg").GetDouble(),
            RedErrors: topAud.GetProperty("red_errors").GetArrayLength(),
            YellowWarnings: topAud.GetProperty("yellow_warnings").GetArrayLength(),
            IsoBmpPath: File.Exists(isoPath) ? isoPath : string.Empty,
            ErrorMessage: accepted ? "" : reviewText,
            AcceptanceStatusText: !accepted ? reviewText : materialPending
                ? $"装配几何已重建，材料与板厚回读待核，{interference}，联合验收待完成{offsets}"
                : $"CAD–CAE 参数对应已核验，{interference}，仍须审查安装与登临条件{offsets}",
            BRepWidthMm: brepW,
            BRepHeightMm: brepH,
            BRepGaugeMm: brepG,
            BRepPlatformYMm: brepPlatY,
            ModifiedPartNames: modParts,
            StaticClearanceText: clearance.Text);
    }

    // Keep interval measurements separate from the section preview and mechanical checks.
    public static (bool Consistent, string Text) SummarizeStaticProjection(JsonElement root)
    {
        const string missing = "缺少可复核的实体投影净距，不能由二维初筛替代。";
        static bool Field(JsonElement node, string key, out JsonElement value)
        {
            value = default;
            return node.ValueKind == JsonValueKind.Object && node.TryGetProperty(key, out value);
        }
        static string? Label(JsonElement node, string key) =>
            Field(node,key,out var e) && e.ValueKind == JsonValueKind.String ? e.GetString() : null;
        static double? Number(JsonElement node, string key) =>
            Field(node,key,out var e) && e.ValueKind == JsonValueKind.Number && e.TryGetDouble(out var n)
                && double.IsFinite(n) ? n : null;
        if (!Field(root,"section_clearance_required",out var required) || required.ValueKind != JsonValueKind.True ||
            !Field(root,"brep_metrology",out var geometry) || !Field(geometry,"static_projection",out var projection) ||
            !Field(root,"joint_acceptance",out var receipt) || !Field(receipt,"native_datum_review",out var review) ||
            Label(root,"design_sha256") is not string identity || identity.Length != 64 ||
            Label(projection,"design_sha256") != identity || Label(geometry,"design_sha256") != identity ||
            Label(projection,"proof_sha256") is not { Length: 64 } ||
            Number(projection,"body_count") is not double count || count <= 0 || count != Number(geometry,"body_count") ||
            Number(projection,"lower_mm") is not double low || Number(projection,"upper_mm") is not double high ||
            Number(projection,"limit_mm") is not double limit || limit < 0 || low < 0 || high < low ||
            Label(projection,"status") is not string status || Label(review,"projection_status") != status)
            return (false,missing);
        var range = high - low < 0.001 ? $"约 {low:0.00} mm" :
            $"{Math.Floor(low * 100) / 100:0.00} 至 {Math.Ceiling(high * 100) / 100:0.00} mm";
        var detail = $"静态实体投影净距 {range}，初筛下限 {limit:0.###} mm";
        var lower = Number(projection,"below_count");
        var pending = Number(projection,"uncertain_count");
        return status switch
        {
            "LOWER_BOUND_AT_LEAST_LIMIT" when low >= limit + .001 && lower == 0 && pending == 0 =>
                (true,detail + "。仅对应当前断面和姿态，登临与运行扫掠待核。"),
            "BOUNDS_STRADDLE" when low < limit + .001 && high >= limit - .001 && lower == 0 && pending > 0 =>
                (false,detail + "。区间跨越判定边界，请核查临界部位。"),
            "POINT_BELOW_LIMIT" when high < limit - .001 && lower > 0 =>
                (false,detail + "。已测到不满足净距的实体点，须调整方案。"),
            _ => (false, missing)
        };
    }

    // Missing dimensions stay blank in the editable form. The historical single-height preview
    // may display an explicitly labelled estimate, which is never submitted for generation.
    // Accept the symbols shown on the drawing in terse follow-up turns.
    private static string ExpandSectionSymbols(string text) =>
        Regex.Replace(text, @"(?<![A-Za-z_])(?:W_web|Wb|Wt|Hg|G|h|H_nose|t_root|t_tip)(?=\s*(?:=|:|：|为|改为|\d))",
            m => m.Value switch
            {
                "W_web" => "腹板顶宽", "Wb" => "底板宽", "Wt" => "桥面总宽", "Hg" => "梁高",
                "G" => "轨距", "h" => "踏板净高", "H_nose" => "风嘴高",
                "t_root" => "翼缘根厚", "t_tip" => "翼缘端厚", _ => m.Value
            });

    internal static (double? Root, double? Tip) ReadWingThickness(string text)
    {
        text = ExpandSectionSymbols(text);
        const string unit = @"\s*(mm|cm|m|毫米|厘米|米)(?![a-z])";
        double? Read(string field)
        {
            var match = Regex.Match(text, field + @"\s*(?:为|是|取|按|改为|调整为|改成|=|：|:)?\s*(\d+(?:\.\d+)?)" + unit, RegexOptions.IgnoreCase);
            return match.Success ? ToMm(double.Parse(match.Groups[1].Value, CultureInfo.InvariantCulture), match.Groups[2].Value) : null;
        }
        const string wing = @"(?:翼缘板?|翼板|悬臂板)";
        var root = Read(wing + @"\s*(?:根部?|内端)(?:板)?厚(?:度)?");
        var tip = Read(wing + @"\s*(?:端部?|外端|尖端|梢部?)(?:板)?厚(?:度)?");
        if (root.HasValue) tip ??= Read(@"(?:^|[，、,；。\s])(?:端部?|外端|梢部?)厚(?:度)?");
        var pair = Regex.Match(text, wing + @"(?:根部?与?端部?|根[、/]端|根部?和端部?)厚(?:度)?(?:分别为|为)?\s*(\d+(?:\.\d+)?)\s*[/、,和]\s*(\d+(?:\.\d+)?)" + unit, RegexOptions.IgnoreCase);
        if (pair.Success)
        {
            root ??= ToMm(double.Parse(pair.Groups[1].Value, CultureInfo.InvariantCulture), pair.Groups[3].Value);
            tip ??= ToMm(double.Parse(pair.Groups[2].Value, CultureInfo.InvariantCulture), pair.Groups[3].Value);
        }
        return (root, tip);
    }

    public static CrossSectionNlParseOutcome RuleParseNaturalLanguage(string text, BridgeCrossSectionInput? current = null)
    {
        const string numU = @"(\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|米)";
        double? FindLen(params string[] pats)
        {
            foreach (var p in pats)
            {
                var m = Regex.Match(text, p, RegexOptions.IgnoreCase);
                if (m.Success) return ToMm(double.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture), m.Groups[2].Value);
            }
            return null;
        }

        text = ExpandSectionSymbols(text);
        var bottomW = FindLen(@"(?:箱梁|平)?底(?:板)?(?:全)?宽[^\d，,。；;]{0,4}" + numU, @"底板\s*" + numU, numU + @"\s*平底");
        var webW = FindLen(@"(?:斜)?腹板顶(?:部)?(?:全)?宽[^\d]{0,4}" + numU);
        var deckW = FindLen(@"(?:桥面(?:带风嘴)?(?:总)?宽|桥宽|总宽)[^\d，,。；;]{0,4}" + numU,
            numU + @"\s*宽(?!\s*(?:的)?(?:底板|腹板|踏板|走道板))",
            @"(?:^|[，,、。；;\s]|箱梁桥?|桥梁?|有个)宽\s*(?:为|是|约|[:：=])?\s*" + numU);
        var girderH = FindLen(@"梁高[^\d]{0,4}" + numU, numU + @"\s*高");
        var walkwayH = FindLen(@"(?:踏板(?:距|到)梁底(?:净高|只能留|留)?|净高)[^\d]{0,4}" + numU);
        var railGauge = FindLen(@"(?:既有)?(?:轨距|轨道(?:中心距)?)[^\d，,。；;、\-]{0,4}" + numU,
            numU + @"\s*(?:的)?(?:既有|固定|老|旧)?轨(?:道|距)");

        var freeKw = Regex.IsMatch(text, @"没(?:有)?装轨道|还没装|推荐轨距|自己选轨距|新建自由轨");
        var fixedKw = Regex.IsMatch(text, @"(?:既有|已有|原有|老|旧|固定)轨(?:道|距)?|轨(?:距|道)[^，,。；;、]{0,12}(?:不能动|不能改|严禁改动|固定不变)");
        var explicitFree = Regex.IsMatch(text, @"(?<!不允许)(?<!禁止)(?<!不)(?<!不能)(?:自由布轨|自由选轨|允许自由推荐轨距)");
        string? railMode = explicitFree || freeKw && !fixedKw && railGauge is null ? "free" : railGauge is > 0 || fixedKw ? "fixed" : null;
        if (railMode == "free") railGauge = null;

        // v2.1 role-aware load vs mass-cap separation: never let "桥梁荷载有限，总重封顶 6.2 吨" hijack rated_load_kn!
        double? ratedLoad = null;
        var loadMatches = Regex.Matches(
            text,
            @"(?:(?:总)?额定(?:总)?(?:载荷|载重|荷载|载)|(?:设计|总)?(?:载荷|载重|荷载)|总载)\s*(?:(?:提高|提升|调整|增加|降低|改|增|降)(?:为|到|至|成)|设计为|核定为|定为|先按|按|为|是|取|达到|至少|不低于|不得低于|约|[:：=])?\s*(\d+(?:\.\d+)?)\s*(kN|kn|千牛|吨|t|kg|千克|公斤|N)(?![A-Za-z])",
            RegexOptions.IgnoreCase);
        foreach (Match mLoad in loadMatches)
        {
            var prefixStart = Math.Max(0, mLoad.Index - 4);
            var prefix = text[prefixStart..mLoad.Index];
            if (Regex.IsMatch(prefix, @"(?:桥梁|箱梁|桥面|轨道|吊点)$")) continue;
            var v = double.Parse(mLoad.Groups[1].Value, CultureInfo.InvariantCulture);
            var u = mLoad.Groups[2].Value.ToLowerInvariant();
            ratedLoad = u is "t" or "吨"
                ? Math.Round(v * StandardGravityMps2, 2)
                : (u is "kg" or "千克" or "公斤"
                    ? Math.Round(v * StandardGravityMps2 / 1000.0, 2)
                    : (u == "n" ? Math.Round(v / 1000.0, 3) : v));
            break;
        }

        double? softMassCapKg = null;
        foreach (Match mMass in Regex.Matches(
            text,
            @"(?<label>(?:整车)?(?:悬吊)?(?:自重|质量|总重)|整车)(?<qual>[^\d，,。；;\n]{0,18})(\d+(?:\.\d+)?)\s*(千克|公斤|吨|kg|t)(?![A-Za-z])",
            RegexOptions.IgnoreCase))
        {
            var qual = mMass.Groups["qual"].Value;
            if (Regex.IsMatch(qual, @"载荷|载重|荷载|总载")) continue;
            var suffixEnd = Math.Min(text.Length, mMass.Index + mMass.Length + 3);
            var suffix = text[(mMass.Index + mMass.Length)..suffixEnd];
            if (!Regex.IsMatch(qual + suffix, @"不超过|不得超过|不能超过|上限|封顶|控制在|控制|别超|不超|以内|以下|至多")) continue;
            var mv = double.Parse(mMass.Groups[1].Value, CultureInfo.InvariantCulture);
            var mu = mMass.Groups[2].Value.ToLowerInvariant();
            softMassCapKg = mu is "t" or "吨" ? Math.Round(mv * 1000.0, 1) : Math.Round(mv, 1);
            break;
        }

        var hasHardMassLock = Regex.IsMatch(text, @"绝不允许(?:适当)?超重|不允许(?:适当)?超重|严禁超重|不得超重|不能超重|不可豁免|不可突破|绝对不能突破|严格封顶|硬封顶|硬性|硬上限");
        var refusesWaiver = Regex.IsMatch(text, @"(?:减重|轻量化).{0,6}(?:不|没|禁止|严禁|拒绝).{0,3}让步|(?:不|禁止|严禁).{0,3}放弃(?:轻量化|减重)|是否允许(?:适当)?超重");
        var hasMassWaiver = !hasHardMassLock && !refusesWaiver && Regex.IsMatch(text,
            @"允许(?:适当)?超重|可以适当超重|放弃(?:轻量化|减重)|(?:减重|轻量化)(?:目标|要求)?(?:可(?:以)?|允许|能够)?让步");

        var isStreamlined = Regex.IsMatch(text, @"扁平(?:流线型)?钢箱梁|流线型(?:扁平)?钢箱梁|风嘴");
        var noseTipH = FindLen(@"风嘴(?:外尖)?(?:距梁底)?(?:高度|高)[^\d]{0,4}" + numU);
        var noseUnknown = Regex.IsMatch(text, @"未提供风嘴|风嘴(?:外尖)?(?:距梁底)?(?:高度|高)[^，。；,;\n]{0,6}(?:待定|未定|未知|不确定|未提供|缺省)");
        if (noseUnknown) noseTipH = null;

        var massCapPending = Regex.IsMatch(text, @"(?:算不算|含不含|是否包含|没弄清|待核实|还要.{0,4}核实|究竟是.{0,10}还是|是否允许(?:适当)?超|口[径徑].{0,6}(?:待|未|不明确))");
        string? massCapScope = null;
        if (softMassCapKg.HasValue)
        {
            if (Regex.IsMatch(text, @"悬吊(?:结构)?(?:模型)?(?:质量|自重|总重)|纯结构"))
                massCapScope = "suspended_model";
            else if (Regex.IsMatch(text, @"整机(?:总重|质量)|含行走"))
                massCapScope = "whole_vehicle_with_travel";
            else
                massCapScope = "unspecified";
        }

        var massCapMode = !softMassCapKg.HasValue
            ? MassCapMode.None
            : (massCapPending
                ? MassCapMode.PendingClarification
                : (hasMassWaiver ? MassCapMode.SoftWaivable : MassCapMode.Hard));

        var requiresLocalZoneCheck = Regex.IsMatch(text, @"P16|端塔(?:出入口|盖板|平台|登临)|逐区踩踏|局部踩踏");

        // Record explicit-turn provenance before inheriting multi-turn values
        var fieldStates = new Dictionary<string, CrossSectionFieldState>(StringComparer.Ordinal);
        void TrackField(string key, bool explicitNow, bool inherited, bool pending = false, bool adjustable = false)
        {
            if (explicitNow) fieldStates[key] = CrossSectionFieldState.UserSpecified;
            else if (pending) fieldStates[key] = CrossSectionFieldState.PendingClarification;
            else if (inherited) fieldStates[key] = CrossSectionFieldState.CarriedOver;
            else if (adjustable) fieldStates[key] = CrossSectionFieldState.UserAdjustable;
        }

        var expBottom = bottomW.HasValue;
        var expWeb = webW.HasValue;
        var expDeck = deckW.HasValue;
        var expGirder = girderH.HasValue;
        var expWalkway = walkwayH.HasValue;
        var expRailMode = railMode is not null;
        var expRailGauge = railGauge.HasValue;
        var expLoad = ratedLoad.HasValue;
        var expNose = noseTipH.HasValue;
        var loadMarkedUnknown = Regex.IsMatch(text, @"(?:载荷|载重|载重量|载荷量)[^，。；,;]{0,6}(?:待定|未定|没定|不确定|未知|未提供)");

        var targets = ParseInspectionTargets(text, current?.InspectionTargets);
        var expTargets = targets.Count > 0 && (current?.InspectionTargets is null || !targets.SequenceEqual(current.InspectionTargets));
        if (current is not null)
        {
            bottomW ??= current.BottomWidthMm;
            webW ??= current.WebTopWidthMm;
            deckW ??= current.DeckTotalWidthMm;
            girderH ??= current.GirderHeightMm;
            walkwayH ??= current.WalkwayToSoffitMm;
            railMode ??= current.RailMode;
            if (railMode == "fixed") railGauge ??= current.RailGaugeMm;
            if (!loadMarkedUnknown)
                ratedLoad ??= current.RatedLoadKn;
            if (!isStreamlined && !Regex.IsMatch(text, @"常规箱梁|普通箱梁|斜腹板箱梁"))
                isStreamlined = current.IsStreamlinedBox;
            if (isStreamlined && !noseUnknown)
                noseTipH ??= current.NoseTipHeightMm;
            if (!isStreamlined)
                noseTipH = null;
        }

        TrackField("bottom_width_mm", expBottom, current?.BottomWidthMm.HasValue == true && bottomW.HasValue, !bottomW.HasValue);
        TrackField("web_top_width_mm", expWeb, !isStreamlined && current?.WebTopWidthMm.HasValue == true && webW.HasValue, !isStreamlined && !webW.HasValue);
        TrackField("deck_total_width_mm", expDeck, current?.DeckTotalWidthMm.HasValue == true && deckW.HasValue, !deckW.HasValue);
        TrackField("girder_height_mm", expGirder, current?.GirderHeightMm.HasValue == true && girderH.HasValue, !girderH.HasValue);
        if (isStreamlined)
            TrackField("nose_tip_height_mm", expNose, current?.NoseTipHeightMm.HasValue == true && noseTipH.HasValue, !noseTipH.HasValue);
        TrackField("walkway_to_soffit_mm", expWalkway, current?.WalkwayToSoffitMm.HasValue == true && walkwayH.HasValue, !walkwayH.HasValue);
        TrackField("rail_mode", expRailMode, current?.RailMode is not null && railMode is not null, railMode is null);
        TrackField("rail_gauge_mm", expRailGauge, railMode == "fixed" && current?.RailGaugeMm.HasValue == true && railGauge.HasValue, railMode == "fixed" && !railGauge.HasValue, railMode == "free");
        TrackField("rated_load_kn", expLoad, !loadMarkedUnknown && current?.RatedLoadKn.HasValue == true && ratedLoad.HasValue, !ratedLoad.HasValue);
        TrackField("inspection_targets", expTargets, current?.InspectionTargets is { Count: > 0 } && targets.Count > 0, targets.Count == 0);
        if (softMassCapKg.HasValue)
            fieldStates["mass_cap_kg"] = massCapMode == MassCapMode.PendingClarification ? CrossSectionFieldState.PendingClarification : CrossSectionFieldState.UserSpecified;

        var hardLocks = new List<string>();
        if (railMode == "fixed") hardLocks.Add("rail_gauge");
        if (targets.Count > 0) hardLocks.Add("inspection_coverage");

        var designLocks = new List<string>(hardLocks);
        if (massCapMode == MassCapMode.Hard) designLocks.Add("hard_mass_cap");
        if (Regex.IsMatch(text, @"板材(?:必须|固定|保留|维持|锁定|不能换|不可换)|保留\s*(?:5052|5083|Q355B)"))
            designLocks.Add("plate_material");
        if (Regex.IsMatch(text, @"板厚(?:必须|固定|保留|维持|锁定|不能改|不可改)"))
            designLocks.Add("plate_thickness");
        if (Regex.IsMatch(text, @"弦杆(?:截面)?(?:必须|固定|保留|维持|锁定|不能改|不可改)"))
            designLocks.Add("chord_section");

        var softPrefs = new List<string>();
        // A preference can be relaxed even when the user specified no numerical cap.
        // That must never synthesize a cap or authorize a hard-limit waiver.
        if (massCapMode == MassCapMode.SoftWaivable || massCapMode == MassCapMode.None && hasMassWaiver)
            softPrefs.Add("waive_lightweight");
        else if (Regex.IsMatch(text, @"尽量轻|控制自重|越轻越好|减重"))
            softPrefs.Add("lightweight");

        var flange = ReadWingThickness(text);
        var inp = new BridgeCrossSectionInput(
            "NL_RuleParsed",
            bottomW, isStreamlined ? null : webW, deckW, girderH,
            WingRootThickMm: flange.Root ?? current?.WingRootThickMm ?? ((girderH ?? 0) >= 3200 ? 450.0 : 400.0),
            WingTipThickMm: flange.Tip ?? current?.WingTipThickMm ?? ((girderH ?? 0) >= 3200 ? 250.0 : 220.0),
            IsStreamlinedBox: isStreamlined,
            NoseTipHeightMm: isStreamlined ? noseTipH : null,
            RailMode: railMode,
            RailGaugeMm: railGauge,
            WalkwayToSoffitMm: walkwayH,
            RatedLoadKn: ratedLoad,
            InspectionTargets: targets.Count > 0 ? targets : null);

        var solve = CrossSectionEnvelopeService.Solve(inp);
        var clarifications = solve.MissingFields.Select(m => m.Prompt).ToList();
        if (isStreamlined && !noseTipH.HasValue)
            clarifications.Add("扁平流线型钢箱梁未提供风嘴外尖高度（已保留为空，不静默写死 2400 mm；几何预筛暂按 0.8×梁高近似，建议补充实测值）。");
        if (massCapMode == MassCapMode.PendingClarification)
            clarifications.Add("质量上限的计重口径或是否允许安全冲突让步尚待确认，请先与业主明确后再签发最终方案。");

        return new CrossSectionNlParseOutcome(
            UsedLiveLlm: false,
            ParsedInput: inp,
            HardLocks: hardLocks,
            SoftPreferences: softPrefs,
            ClarificationQuestions: clarifications,
            Note: "离线确定性规则解析完成（v3 字段来源与三态质量约束契约）。",
            SoftMassCapKg: softMassCapKg,
            SoftMassWaivable: massCapMode == MassCapMode.SoftWaivable,
            MassCapMode: massCapMode,
            MassCapScope: massCapScope,
            RequiresLocalZoneCheck: requiresLocalZoneCheck,
            FieldStates: fieldStates,
            DesignLocks: designLocks);
    }

    internal static List<string> ParseInspectionTargets(string text, IReadOnlyList<string>? previous)
    {
        var targets = previous?.ToList() ?? [];
        var hasScope = false;
        foreach (var clause in Regex.Split(text, @"[，,；;。！!?？\n]+"))
        {
            if (!Regex.IsMatch(clause, @"检修|检查(?!车)|维修|覆盖|修到|只(?:需|要|需要)?修|修(?:底板|梁底|腹板|翼缘|风嘴)|全断面|全截面"))
                continue;

            // Dimension labels in the same sentence describe geometry, not inspection areas.
            var scope = Regex.Replace(clause, @"(?:斜?腹板顶(?:部)?(?:全)?宽|(?:踏板(?:距|到|至))?梁底(?:面)?净高|底板(?:全)?宽)", "");
            var named = new List<string>();
            if (Regex.IsMatch(scope, @"全截面|全断面"))
                named.AddRange(["soffit", "web", "wing_soffit"]);
            else
            {
                if (Regex.IsMatch(scope, @"梁底|底板")) named.Add("soffit");
                if (Regex.IsMatch(scope, @"腹板|风嘴")) named.Add("web");
                if (Regex.IsMatch(scope, @"翼缘|风嘴")) named.Add("wing_soffit");
            }
            if (named.Count == 0) continue;

            var remove = Regex.IsMatch(scope, @"不(?:需要|用|必|再|要求)?(?:检修|检查|维修|覆盖)|取消|排除");
            var append = Regex.IsMatch(scope, @"追加|增加|补充|加上|还要|还需|也要|也需|也(?:检修|检查)|另外");
            if ((!hasScope && !append && !remove) || Regex.IsMatch(scope, @"仅|只(?:需|要|要求|检修|修|检查)"))
                targets.Clear();
            foreach (var target in named)
            {
                if (remove) targets.Remove(target);
                else if (!targets.Contains(target)) targets.Add(target);
            }
            hasScope = true;
        }
        return targets;
    }

    private static CrossSectionRepairSuggestion DeterministicCrossLayerRepair(
        string customerText,
        BridgeCrossSectionInput bridge,
        CrossSectionCandidateResult cur,
        CrossSectionApdlResult? apdl,
        decimal curB,
        decimal curH,
        decimal curT,
        decimal curWebT,
        decimal curCol70T)
    {
        var waive = Regex.IsMatch(customerText, @"减重.{0,8}让步|放弃减重");
        if (!cur.IsFeasible)
        {
            var solved = CrossSectionEnvelopeService.Solve(bridge);
            if (solved.Recommended is { } best)
            {
                return new CrossSectionRepairSuggestion(
                    false, CrossLayerFaultTarget.LayoutLayer,
                    best.N1, best.N2, curB, curH, curT, curWebT, curCol70T, waive,
                    $"定位至总体布置层：由 ({cur.N1},{cur.N2}) 调整至冻结求解器最轻可行构型 ({best.N1},{best.N2})。");
            }
            return new CrossSectionRepairSuggestion(
                false, CrossLayerFaultTarget.LayoutLayer,
                cur.N1, Math.Min(7, cur.N2 + 1), curB, curH, curT, curWebT, curCol70T, waive,
                "定位至总体布置层：当前模板范围内未找到可行解，尝试扩展斜臂或更换桥型模板。");
        }

        if (apdl is not { Succeeded: true })
            return new CrossSectionRepairSuggestion(false, CrossLayerFaultTarget.None, cur.N1, cur.N2,
                curB, curH, curT, curWebT, curCol70T, false,
                "缺少同一构型的有效实算，暂不能判断力学是否合格。请先完成当前方案的 ANSYS 复核。");
        if (!apdl.OverallPass)
        {
            // Candidate sections require subsequent CAD and APDL verification.
            var deficitPct = (Math.Abs(apdl.Lc5UyTipMm) - apdl.LimCantMm) / Math.Max(1.0, apdl.LimCantMm) * 100.0;
            if (curB < 80m || curH < 85m || curWebT < 6m)
            {
                var targetH = deficitPct > 22.0 ? 100m : 85m;
                var reason = deficitPct > 0 ? $"LC5 悬臂静挠度超限 {deficitPct:0.0}%" : "复核未通过项及缺项";
                return new CrossSectionRepairSuggestion(
                    false, CrossLayerFaultTarget.MemberSectionLayer,
                    cur.N1, cur.N2, 80m, targetH, 6m, 6m, 6m, waive,
                    $"二维几何已通过，故障归属构件规格层（{reason}），锁定 ({cur.N1},{cur.N2}) 不动，升级主弦杆至 80×{targetH:0}×6、腹杆/端柱壁厚至 6 mm。");
            }
            return new CrossSectionRepairSuggestion(
                false, CrossLayerFaultTarget.MemberSectionLayer,
                cur.N1, cur.N2, 80m, 100m, 6m, 6m, 6m, waive,
                $"锁定 ({cur.N1},{cur.N2}) 不动，进一步升级强轴高度至 80×100×6 + 腹杆 6 mm。");
        }

        return new CrossSectionRepairSuggestion(
            false, CrossLayerFaultTarget.None,
            cur.N1, cur.N2, curB, curH, curT, curWebT, curCol70T, waive,
            "当前几何与力学均已合格，无需修正。");
    }

    internal static string LoadUnifiedKnowledgeExcerpt(string question)
    {
        try
        {
            var package = new UnifiedEngineeringKnowledgeService(includeUserData: false).Query(question, topK: 2);
            return FormatKnowledgeExcerpt(package);
        }
        catch
        {
            return "本地六库暂不可读，以下 JT/T 1430 摘要仅作补充：\n" + LoadJt1430KbExcerpt();
        }
    }

    internal static string Clause(UnifiedEngineeringKnowledgeHit hit)
    {
        if (hit.StoreId != "standards") return "";
        var parts = hit.Provenance.Split('·', StringSplitOptions.TrimEntries);
        return parts.Length >= 2 ? parts[1] : "";
    }

    internal static string FormatKnowledgeExcerpt(UnifiedEngineeringKnowledgePackage package)
    {
        if (package.Hits.Count == 0) return "本地六库无直接命中，禁止推测条款编号。";
        return string.Join("\n", package.Hits.Select(hit =>
            $"[{hit.StoreId}] 来源编号：{(hit.StoreId == "standards" ? hit.Provenance.Split('·')[0].Trim() : hit.SourceId)} | {hit.Title} {Clause(hit)} | {hit.Snippet}"));
    }

    private static string LoadJt1430KbExcerpt()
    {
        try
        {
            var p = ResolvePath(
                "JC_JT1430_KB_PATH",
                Path.Combine(AppContext.BaseDirectory, "KnowledgeBase", "JT_T_1430_2022", "jt_t_1430_key_rules.json"),
                Path.Combine("KnowledgeBase", "JT_T_1430_2022", "jt_t_1430_key_rules.json"));
            if (File.Exists(p))
            {
                var txt = File.ReadAllText(p, Encoding.UTF8);
                return txt.Length > 2800 ? txt[..2800] : txt;
            }
        }
        catch { }
        return "JT/T 1430-2022: 踏板至梁底净高 1800..2200 mm；轨距适应偏差 <= 50 mm；总额定载荷 >= 15 kN；LC5 纯额定活载下钢桁架跨中 f <= L/800，悬臂 f' <= L'/400。";
    }

    private static string BuildNlParserSystemPrompt(string kbExcerpt) =>
        "你是桥梁检查车（JC-GD-NG 单层不可伸缩 32° 对称桁架车）智能设计系统的需求解析专家。\n" +
        "本地行业标准知识库 JT/T 1430-2022：\n" + kbExcerpt + "\n\n" +
        "严格字段语义定义：\n" +
        "1. 长度统一换算为 mm（1m=1000mm, 1cm=10mm），载重统一按标准重力加速度 g=9.80665 m/s² 换算为 kN（1吨=1000kg=9.80665 kN，如 1.6吨/1600kg=15.69 kN）。\n" +
        "2. rail_mode：\"fixed\"=用户给出任何明确正数轨距，或说明桥底已有/老轨道不可改动（必须读取 rail_gauge_mm）；\"free\"=新建桥尚未装轨道、允许自由推荐轨距（rail_gauge_mm=null 且不算缺失）；只有明确说自由布轨时才能清空正数轨距，未提及时填 null。\n" +
        "3. 严禁臆造缺失值！未提及踏板净高或载重时对应字段填 null，并在 clarification_questions 中给出精准中文追问。\n" +
        "4. 扁平流线型钢箱梁（带风嘴）将 is_streamlined_box 设为 true，web_top_width_mm 设为 null。\n" +
        "5. hard_locks 从 [\"rail_gauge\", \"inspection_coverage\"] 选；soft_preferences 区分 \"lightweight\" 与 \"waive_lightweight\"（明确说减重可让步时用 waive_lightweight）。\n" +
        "6. inspection_targets 从 [\"soffit\", \"web\", \"wing_soffit\"] 选取客户要求检修的区域。尺寸描述中的腹板顶宽、梁底净高等不表示检修要求；未指定区域时返回空数组并追问。\n" +
        "7. 仅输出合法单层 JSON：bottom_width_mm, web_top_width_mm, deck_total_width_mm, girder_height_mm, is_streamlined_box, rail_mode, rail_gauge_mm, walkway_to_soffit_mm, rated_load_kn, inspection_targets, hard_locks, soft_preferences, clarification_questions, note。";

    private static string BuildRepairSystemPrompt() =>
        "你是桥梁检查车（JC-GD-NG 32° 对称桁架车）跨层故障归因与参数修正专家。\n" +
        "规则：1) 二维防撞/可达失败 -> fault_layer=\"LAYOUT_LAYER\"（无碰撞但腹板超距且轨距自由时减 N1；翼缘撞塔且轨距固定时锁 N1 增 N2）。\n" +
        "2) 二维通过仅 ANSYS 挠度/应力超限 -> fault_layer=\"MEMBER_SECTION_LAYER\"，锁定 (n1,n2) 不动，按当前已选材料调整截面（可比较 80x85x6+web6 与 80x100x6+web6，须以实体截面、装配干涉和 APDL 复核作为验收依据）。\n" +
        "3) 客户明确允许减重让步时设 waive_soft_mass_cap=true，严禁擅改固定轨距。\n" +
        "仅输出 JSON：fault_layer, n1, n2, chord_b, chord_h, chord_t, web_t, col70_t, waive_soft_mass_cap, reasoning。";

    private static CrossSectionNlParseOutcome ParseLlmJsonOutcome(string raw, string fallbackText) =>
        ParseLlmJsonOutcomeCore(raw, fallbackText, current: null);

    private static CrossSectionNlParseOutcome ParseLlmJsonOutcomeCore(string raw, string fallbackText, BridgeCrossSectionInput? current)
    {
        var json = ExtractFirstJsonObject(raw);
        using var doc = JsonDocument.Parse(json);
        var r = doc.RootElement;
        double? GetD(string k) => r.TryGetProperty(k, out var el) && el.ValueKind == JsonValueKind.Number ? el.GetDouble() : null;
        string? GetS(string k) => r.TryGetProperty(k, out var el) && el.ValueKind == JsonValueKind.String ? el.GetString() : null;
        List<string> GetArr(string k) => r.TryGetProperty(k, out var el) && el.ValueKind == JsonValueKind.Array
            ? el.EnumerateArray().Where(x => x.ValueKind == JsonValueKind.String).Select(x => x.GetString()!).ToList()
            : [];

        var gh = GetD("girder_height_mm");
        var isStream = r.TryGetProperty("is_streamlined_box", out var sbEl) && sbEl.ValueKind == JsonValueKind.True;
        var noseTipH = isStream ? GetD("nose_tip_height_mm") : null;
        var targets = GetArr("inspection_targets");
        var flange = ReadWingThickness(fallbackText ?? string.Empty);
        var inp = new BridgeCrossSectionInput(
            "NL_LlmParsed",
            GetD("bottom_width_mm"),
            isStream ? null : GetD("web_top_width_mm"),
            GetD("deck_total_width_mm"),
            gh,
            WingRootThickMm: flange.Root ?? current?.WingRootThickMm ?? ((gh ?? 0) >= 3200 ? 450.0 : 400.0),
            WingTipThickMm: flange.Tip ?? current?.WingTipThickMm ?? ((gh ?? 0) >= 3200 ? 250.0 : 220.0),
            IsStreamlinedBox: isStream,
            NoseTipHeightMm: noseTipH,
            RailMode: GetS("rail_mode"),
            RailGaugeMm: GetD("rail_gauge_mm"),
            WalkwayToSoffitMm: GetD("walkway_to_soffit_mm"),
            RatedLoadKn: GetD("rated_load_kn"),
            InspectionTargets: targets.Count > 0 ? targets : null);

        var softMassCap = GetD("soft_mass_cap_kg");
        var softMassWaivable = r.TryGetProperty("soft_mass_waivable", out var waiver) && waiver.ValueKind == JsonValueKind.True;
        var modeStr = GetS("mass_cap_mode");
        var massCapPending = string.Equals(modeStr, "pending", StringComparison.OrdinalIgnoreCase)
            || (softMassCap.HasValue && Regex.IsMatch(fallbackText ?? string.Empty, @"(?:算不算|含不含|是否包含|没弄清|待核实|还要.{0,4}核实|究竟是.{0,10}还是)"));
        var massCapMode = !softMassCap.HasValue
            ? MassCapMode.None
            : (massCapPending
                ? MassCapMode.PendingClarification
                : (softMassWaivable || string.Equals(modeStr, "soft_waivable", StringComparison.OrdinalIgnoreCase)
                    ? MassCapMode.SoftWaivable
                    : MassCapMode.Hard));
        var massCapScope = GetS("mass_cap_scope") ?? (softMassCap.HasValue ? "unspecified" : null);
        var requiresLocalCheck = (r.TryGetProperty("requires_local_zone_check", out var lcEl) && lcEl.ValueKind == JsonValueKind.True)
            || Regex.IsMatch(fallbackText ?? string.Empty, @"P16|端塔(?:出入口|盖板|平台|登临)|逐区踩踏|局部踩踏");

        // Deterministically derive hard_locks from structured parameters (preserves legacy 2-lock contract)
        var hardLocks = new HashSet<string>(GetArr("hard_locks"), StringComparer.OrdinalIgnoreCase);
        if (string.Equals(inp.RailMode, "fixed", StringComparison.OrdinalIgnoreCase)) hardLocks.Add("rail_gauge");
        if (targets.Count > 0) hardLocks.Add("inspection_coverage");

        var designLocks = new HashSet<string>(hardLocks, StringComparer.OrdinalIgnoreCase);
        foreach (var dl in GetArr("design_locks")) designLocks.Add(dl);
        if (massCapMode == MassCapMode.Hard) designLocks.Add("hard_mass_cap");
        if (Regex.IsMatch(fallbackText ?? string.Empty, @"板材(?:必须|固定|保留|维持|锁定|不能换|不可换)|保留\s*(?:5052|5083|Q355B)"))
            designLocks.Add("plate_material");
        if (Regex.IsMatch(fallbackText ?? string.Empty, @"板厚(?:必须|固定|保留|维持|锁定|不能改|不可改)"))
            designLocks.Add("plate_thickness");
        if (Regex.IsMatch(fallbackText ?? string.Empty, @"弦杆(?:截面)?(?:必须|固定|保留|维持|锁定|不能改|不可改)"))
            designLocks.Add("chord_section");

        var fieldStates = new Dictionary<string, CrossSectionFieldState>(StringComparer.Ordinal);
        void SetState(string key, bool hasVal, bool sameAsPrev, bool adjustable = false)
        {
            if (hasVal) fieldStates[key] = sameAsPrev ? CrossSectionFieldState.CarriedOver : CrossSectionFieldState.UserSpecified;
            else if (adjustable) fieldStates[key] = CrossSectionFieldState.UserAdjustable;
            else fieldStates[key] = CrossSectionFieldState.PendingClarification;
        }
        SetState("bottom_width_mm", inp.BottomWidthMm.HasValue, current?.BottomWidthMm == inp.BottomWidthMm);
        if (!isStream) SetState("web_top_width_mm", inp.WebTopWidthMm.HasValue, current?.WebTopWidthMm == inp.WebTopWidthMm);
        else SetState("nose_tip_height_mm", inp.NoseTipHeightMm.HasValue, current?.NoseTipHeightMm == inp.NoseTipHeightMm);
        SetState("deck_total_width_mm", inp.DeckTotalWidthMm.HasValue, current?.DeckTotalWidthMm == inp.DeckTotalWidthMm);
        SetState("girder_height_mm", inp.GirderHeightMm.HasValue, current?.GirderHeightMm == inp.GirderHeightMm);
        SetState("walkway_to_soffit_mm", inp.WalkwayToSoffitMm.HasValue, current?.WalkwayToSoffitMm == inp.WalkwayToSoffitMm);
        SetState("rail_mode", inp.RailMode is not null, current?.RailMode == inp.RailMode);
        SetState("rail_gauge_mm", inp.RailGaugeMm.HasValue, current?.RailGaugeMm == inp.RailGaugeMm, string.Equals(inp.RailMode, "free", StringComparison.OrdinalIgnoreCase));
        SetState("rated_load_kn", inp.RatedLoadKn.HasValue, current?.RatedLoadKn == inp.RatedLoadKn);
        SetState("inspection_targets", targets.Count > 0, current?.InspectionTargets is { } prevT && prevT.SequenceEqual(targets));
        if (softMassCap.HasValue)
            fieldStates["mass_cap_kg"] = massCapMode == MassCapMode.PendingClarification ? CrossSectionFieldState.PendingClarification : CrossSectionFieldState.UserSpecified;

        var clarifications = GetArr("clarification_questions");
        if (isStream && !noseTipH.HasValue && !clarifications.Any(q => q.Contains("风嘴", StringComparison.Ordinal)))
            clarifications.Add("扁平流线型钢箱梁未提供风嘴外尖高度（已保留为空，建议补充实测值）。");
        if (massCapMode == MassCapMode.PendingClarification && !clarifications.Any(q => q.Contains("质量", StringComparison.Ordinal) || q.Contains("口径", StringComparison.Ordinal)))
            clarifications.Add("质量上限的计重口径或是否允许超重让步尚待确认，请先明确后再签发。");

        return new CrossSectionNlParseOutcome(
            UsedLiveLlm: true,
            ParsedInput: inp,
            HardLocks: hardLocks.OrderBy(x => x, StringComparer.Ordinal).ToList(),
            SoftPreferences: GetArr("soft_preferences"),
            ClarificationQuestions: clarifications,
            Note: GetS("note") ?? "大模型需求解析完成（v3 契约与字段来源校验）。",
            SoftMassCapKg: softMassCap,
            SoftMassWaivable: massCapMode == MassCapMode.SoftWaivable,
            MassCapMode: massCapMode,
            MassCapScope: massCapScope,
            RequiresLocalZoneCheck: requiresLocalCheck,
            FieldStates: fieldStates,
            DesignLocks: designLocks.OrderBy(x => x, StringComparer.Ordinal).ToList());
    }

    private static CrossSectionNlParseOutcome PreserveExplicitLayoutFacts(
        CrossSectionNlParseOutcome outcome, string userText, BridgeCrossSectionInput? current)
    {
        // The live parser is allowed to summarize a request, but it cannot
        // discard explicit positive dimensions supplied by the customer.
        var explicitFacts = RuleParseNaturalLanguage(userText);
        var parsed = outcome.ParsedInput;
        var states = (outcome.FieldStates ?? new Dictionary<string, CrossSectionFieldState>())
            .ToDictionary(x => x.Key, x => x.Value, StringComparer.Ordinal);
        var locks = outcome.HardLocks.ToHashSet(StringComparer.OrdinalIgnoreCase);
        var designLocks = (outcome.DesignLocks ?? outcome.HardLocks).ToHashSet(StringComparer.OrdinalIgnoreCase);
        var clarifications = outcome.ClarificationQuestions.ToList();
        var stated = explicitFacts.ParsedInput;
        var mentionsRail = Regex.IsMatch(userText, "轨距|布轨|轨道|选轨|固定轨|自由轨");
        var inherited = stated.RailMode is null && current?.RailMode == "fixed" && !mentionsRail;
        var measured = stated.RailGaugeMm ?? (inherited ? current?.RailGaugeMm : null);
        if (stated.RailMode == "free")
        {
            parsed = parsed with { RailMode = "free", RailGaugeMm = null };
            states["rail_mode"] = CrossSectionFieldState.UserSpecified;
            states["rail_gauge_mm"] = CrossSectionFieldState.UserAdjustable;
            locks.Remove("rail_gauge");
            designLocks.Remove("rail_gauge");
            clarifications.RemoveAll(x => x.Contains("轨距", StringComparison.Ordinal));
        }
        else if (measured is double gauge && gauge > 0)
        {
            parsed = parsed with { RailMode = "fixed", RailGaugeMm = gauge };
            states["rail_mode"] = states["rail_gauge_mm"] = inherited
                ? CrossSectionFieldState.CarriedOver : CrossSectionFieldState.UserSpecified;
            locks.Add("rail_gauge");
            designLocks.Add("rail_gauge");
            clarifications.RemoveAll(x => x.Contains("轨距", StringComparison.Ordinal));
        }
        else if (stated.RailMode == "fixed" || inherited)
        {
            // A fixed track without a dimension always requires clarification.
            // Never let a model's default "free" override an existing rail.
            parsed = parsed with { RailMode = "fixed", RailGaugeMm = current?.RailMode == "fixed" ? current.RailGaugeMm : null };
            states["rail_mode"] = inherited ? CrossSectionFieldState.CarriedOver : CrossSectionFieldState.UserSpecified;
            states["rail_gauge_mm"] = parsed.RailGaugeMm.HasValue ? CrossSectionFieldState.CarriedOver : CrossSectionFieldState.PendingClarification;
            locks.Add("rail_gauge");
            designLocks.Add("rail_gauge");
        }
        else if (!mentionsRail && parsed.RailGaugeMm is not > 0)
        {
            // Discard an unsupported mode-only default. A complete structured
            // requirement may already include an explicit positive gauge.
            parsed = parsed with { RailMode = current?.RailMode, RailGaugeMm = null };
            states["rail_mode"] = current?.RailMode is null ? CrossSectionFieldState.PendingClarification : CrossSectionFieldState.CarriedOver;
            states["rail_gauge_mm"] = CrossSectionFieldState.UserAdjustable;
            locks.Remove("rail_gauge");
            designLocks.Remove("rail_gauge");
        }
        if (stated.DeckTotalWidthMm is double deck && deck > 0)
        {
            parsed = parsed with { DeckTotalWidthMm = deck };
            states["deck_total_width_mm"] = CrossSectionFieldState.UserSpecified;
            clarifications.RemoveAll(x => x.Contains("桥面总宽", StringComparison.Ordinal) || x.Contains("桥宽", StringComparison.Ordinal));
        }
        if (parsed.DeckTotalWidthMm is null && current?.DeckTotalWidthMm is double oldWidth)
        {
            parsed = parsed with { DeckTotalWidthMm = oldWidth };
            states["deck_total_width_mm"] = CrossSectionFieldState.CarriedOver;
        }
        var scope = ParseInspectionTargets(userText, current?.InspectionTargets);
        if (scope.Count > 0)
        {
            parsed = parsed with { InspectionTargets = scope };
            states["inspection_targets"] = ParseInspectionTargets(userText, null).Count > 0
                ? CrossSectionFieldState.UserSpecified : CrossSectionFieldState.CarriedOver;
            locks.Add("inspection_coverage");
            designLocks.Add("inspection_coverage");
            clarifications.RemoveAll(x => x.Contains("检修范围", StringComparison.Ordinal));
        }
        return outcome with
        {
            ParsedInput = parsed,
            HardLocks = locks.OrderBy(x => x, StringComparer.Ordinal).ToArray(),
            DesignLocks = designLocks.OrderBy(x => x, StringComparer.Ordinal).ToArray(),
            FieldStates = states,
            ClarificationQuestions = clarifications
        };
    }

    private static CrossSectionRepairSuggestion ParseRepairJson(
        string raw, int curN1, int curN2, decimal curB, decimal curH, decimal curT, decimal curW, decimal curC)
    {
        var json = ExtractFirstJsonObject(raw);
        using var doc = JsonDocument.Parse(json);
        var r = doc.RootElement;
        var layerStr = r.TryGetProperty("fault_layer", out var fl) ? fl.GetString() ?? "" : "";
        var layer = layerStr switch
        {
            "LAYOUT_LAYER" => CrossLayerFaultTarget.LayoutLayer,
            "MEMBER_SECTION_LAYER" => CrossLayerFaultTarget.MemberSectionLayer,
            "REQUIREMENT_LAYER" => CrossLayerFaultTarget.RequirementLayer,
            _ => CrossLayerFaultTarget.MemberSectionLayer
        };
        int GetI(string k, int def) => r.TryGetProperty(k, out var el) && el.ValueKind == JsonValueKind.Number ? el.GetInt32() : def;
        decimal GetDec(string k, decimal def) => r.TryGetProperty(k, out var el) && el.ValueKind == JsonValueKind.Number ? el.GetDecimal() : def;

        return new CrossSectionRepairSuggestion(
            UsedLiveLlm: true,
            FaultLayer: layer,
            N1: Math.Clamp(GetI("n1", curN1), 2, 7),
            N2: Math.Clamp(GetI("n2", curN2), 3, 7),
            ChordB: Math.Clamp(GetDec("chord_b", curB), 70m, 100m),
            ChordH: Math.Clamp(GetDec("chord_h", curH), 70m, 100m),
            ChordT: Math.Clamp(GetDec("chord_t", curT), 4m, 8m),
            WebT: Math.Clamp(GetDec("web_t", curW), 4m, 8m),
            Col70T: Math.Clamp(GetDec("col70_t", curC), 4m, 8m),
            WaiveSoftMassCap: r.TryGetProperty("waive_soft_mass_cap", out var wv) && wv.ValueKind == JsonValueKind.True,
            Reasoning: r.TryGetProperty("reasoning", out var rs) ? rs.GetString() ?? "" : "大模型跨层归因完成。");
    }

    private static string ExtractFirstJsonObject(string raw)
    {
        var txt = raw.Trim();
        if (txt.StartsWith("```", StringComparison.Ordinal))
        {
            txt = Regex.Replace(txt, @"^```(?:json)?\s*", "");
            txt = Regex.Replace(txt, @"\s*```$", "");
        }
        var start = txt.IndexOf('{');
        var end = txt.LastIndexOf('}');
        if (start >= 0 && end > start) return txt[start..(end + 1)];
        return txt;
    }

    private static double ToMm(double val, string unit) => unit.ToLowerInvariant() switch
    {
        "mm" or "毫米" => val,
        "cm" or "厘米" => val * 10.0,
        _ => val * 1000.0
    };

    private static CrossSectionApdlResult FailedApdl(int n1, int n2, string msg) =>
        new(false, false, -1, 0, n1, n2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, [msg], string.Empty, msg);

    internal static void ConfigureSolverEnvironment(ProcessStartInfo process)
    {
        var scratch = Simulation.SolverResultArchive.RequireLocal(@"E:\ANSYS_APDL_Workspace\tmp");
        Directory.CreateDirectory(scratch);
        Simulation.SolverResultArchive.UseLocalScratch(process, scratch);
        process.Environment["ANSYS_TMP_DIR"] = scratch;
        // Use the project's working 18.0 runtime only for this child process.
        // Respect explicit installations and keep both search and final verification aligned.
        const string runtime = @"E:\ANSYS_APDL_Workspace\tools\v180_flat_runtime_20261211\ANSYS.exe";
        if ((!process.Environment.TryGetValue("ANSYS_MAPDL_EXE", out var configured) ||
             string.IsNullOrWhiteSpace(configured)) && File.Exists(runtime))
            process.Environment["ANSYS_MAPDL_EXE"] = runtime;
    }

    private static async Task<(int ExitCode, string Stdout, string Stderr)> RunProcessAsync(
        string fileName, string arguments, CancellationToken ct)
    {
        var psi = new ProcessStartInfo
        {
            FileName = fileName,
            Arguments = "-B " + arguments,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        psi.Environment["PYTHONUTF8"] = "1";
        psi.Environment["PYTHONDONTWRITEBYTECODE"] = "1";
        if (string.Equals(fileName, DefaultAnsysPythonExe, StringComparison.OrdinalIgnoreCase) ||
            arguments.Contains("run_section_design.py", StringComparison.OrdinalIgnoreCase))
            ConfigureSolverEnvironment(psi);
        using var proc = new Process { StartInfo = psi };
        proc.Start();
        var outTask = proc.StandardOutput.ReadToEndAsync(ct);
        var errTask = proc.StandardError.ReadToEndAsync(ct);
        await proc.WaitForExitAsync(ct);
        return (proc.ExitCode, await outTask, await errTask);
    }
}
