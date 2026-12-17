using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services.Simulation;

/// <summary>
/// CAD/CAE single-source automatic synchronization & triple-consistency audit service.
/// Every time a SolidWorks parametric transaction commits (8-domain edit, single-chord edit,
/// version rollback, or baseline reset), this service materializes a versioned, directly runnable
/// pure-ASCII ANSYS 18.0 APDL script (<c>jc_gd_ng_V{n}.inp</c> &amp; <c>current_model.inp</c>)
/// inside an isolated off-C: sync workspace and enforces three-fold cross-model verification:
///   (1) Version tag parity (<c>V{n}</c>),
///   (2) Numeric readback parity (<c>|x_SW - x_APDL| &lt;= 1e-3 mm</c>) across all controlled parameters,
///   (3) Section local-axis order (<c>SECDATA,H,B,t,t,t,t</c> aligning W1 with vertical strong-axis H), inclined orientation keypoints
///       (<c>K,10003/10004</c>), and BC3 support integrity (zero fake cantilever-tip constraints).
/// Never overwrites APDL files when a SolidWorks transaction fails or rolls back.
/// </summary>
public static class CadCaeApdlSyncService
{
    public const double MaxAllowedParameterDiffMm = 1e-3;

    private static readonly Regex PlaceholderPattern = new(
        @"@@PARAM:([A-Z][A-Z0-9_]{0,63})@@",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex ScalarAssignmentPattern = new(
        @"^\s*([A-Z][A-Z0-9_]{1,31})\s*=\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\s*(?:!.*)?$",
        RegexOptions.Compiled | RegexOptions.Multiline | RegexOptions.CultureInvariant);

    private static readonly Regex SyncVersionHeaderPattern = new(
        @"^!\s*CAD_CAE_SYNC_VERSION\s*:\s*(V\d+)\s*$",
        RegexOptions.Compiled | RegexOptions.Multiline | RegexOptions.CultureInvariant);

    /// <summary>
    /// Resolves an isolated sync directory strictly off C: (alongside the APDL run root)
    /// and never overlapping any protected CAD/source directories.
    /// </summary>
    public static string ResolveProjectSyncDirectory(
        string projectId,
        IEnumerable<string>? protectedPaths = null)
    {
        var safeId = Regex.Replace(string.IsNullOrWhiteSpace(projectId) ? "default" : projectId, @"[^A-Za-z0-9_-]", "_");
        var runRoot = FiveDomainApdlVerificationService.ResolveIsolatedRunRoot(protectedPaths);
        var parent = Path.GetDirectoryName(Path.TrimEndingDirectorySeparator(runRoot)) ?? runRoot;
        return Path.Combine(parent, "apdl_sync", safeId);
    }

    /// <summary>
    /// Materializes the versioned APDL script for the current project state, writes
    /// <c>jc_gd_ng_{versionTag}.inp</c> and <c>current_model.inp</c> atomically, and executes
    /// the triple consistency audit against the written file on disk.
    /// </summary>
    public static CadCaeSyncAuditRecord SyncProjectToApdl(
        DesignProjectRecord project,
        string? syncDirectoryOverride = null,
        IEnumerable<string>? protectedPaths = null,
        string? templatePathOverride = null)
    {
        ArgumentNullException.ThrowIfNull(project);

        var templatePath = string.IsNullOrWhiteSpace(templatePathOverride)
            ? FiveDomainApdlVerificationService.ResolveReviewedTemplatePath()
            : templatePathOverride;

        if (!File.Exists(templatePath))
        {
            throw new FileNotFoundException("未找到已审阅的实车 APDL 参数化模板。", templatePath);
        }

        // Sync chords -> FiveDomainState so single-chord edits and 8-domain edits share one source of truth
        var syncedState = BuildUnifiedState(project);
        var target = syncedState.ToParameterTarget();
        var bindings = target.ToApdlNumericBindings(includeModal: false, renderContours: true, fatigueWorkClass: syncedState.FatigueWorkClass);
        var versionTag = project.VersionTag;

        var templateBytes = File.ReadAllBytes(templatePath);
        var templateSha = Convert.ToHexString(SHA256.HashData(templateBytes));
        var templateText = Encoding.ASCII.GetString(templateBytes);

        var header = BuildSyncHeader(project.Id, versionTag, templateSha, syncedState);
        var materialized = header + MaterializeTemplate(templateText, bindings);

        var syncDir = string.IsNullOrWhiteSpace(syncDirectoryOverride)
            ? ResolveProjectSyncDirectory(project.Id, protectedPaths)
            : Path.GetFullPath(syncDirectoryOverride);
        Directory.CreateDirectory(syncDir);

        var versionFileName = $"jc_gd_ng_{versionTag}.inp";
        var versionFullPath = Path.Combine(syncDir, versionFileName);
        var currentFullPath = Path.Combine(syncDir, "current_model.inp");

        WriteAsciiAtomically(versionFullPath, materialized);
        WriteAsciiAtomically(currentFullPath, materialized);

        // Read back directly from disk to execute an independent Triple Consistency Audit
        var readbackText = File.ReadAllText(versionFullPath, Encoding.ASCII);
        var audit = RunTripleConsistencyAudit(
            readbackText,
            expectedVersionTag: versionTag,
            expectedBindings: bindings,
            templateSha256: templateSha,
            syncedFileName: versionFileName,
            syncedFullPath: versionFullPath,
            compactSpec: syncedState.CompactSummary);

        project.LastCadCaeSync = audit;
        return audit;
    }

    /// <summary>
    /// Exports a standalone, directly runnable ANSYS Mechanical APDL script (<c>.mac</c>)
    /// for the current project state (defaulting to vivid 3D contour output + optional modal solve),
    /// suitable for direct <c>/INPUT</c> inside ANSYS GUI or batch submission.
    /// </summary>
    public static (string ExportedPath, CadCaeSyncAuditRecord Audit) ExportStandaloneRunnableApdl(
        DesignProjectRecord project,
        string exportDirectory,
        bool includeModal = false,
        bool renderContours = true,
        string? templatePathOverride = null)
    {
        ArgumentNullException.ThrowIfNull(project);
        ArgumentException.ThrowIfNullOrWhiteSpace(exportDirectory);

        var templatePath = string.IsNullOrWhiteSpace(templatePathOverride)
            ? FiveDomainApdlVerificationService.ResolveReviewedTemplatePath()
            : templatePathOverride;

        if (!File.Exists(templatePath))
        {
            throw new FileNotFoundException("未找到已审阅的实车 APDL 参数化模板。", templatePath);
        }

        var syncedState = BuildUnifiedState(project);
        var target = syncedState.ToParameterTarget();
        var bindings = target.ToApdlNumericBindings(includeModal: includeModal, renderContours: renderContours, fatigueWorkClass: syncedState.FatigueWorkClass);
        var versionTag = project.VersionTag;

        var templateBytes = File.ReadAllBytes(templatePath);
        var templateSha = Convert.ToHexString(SHA256.HashData(templateBytes));
        var templateText = Encoding.ASCII.GetString(templateBytes);

        var header = BuildSyncHeader(project.Id, versionTag, templateSha, syncedState, isStandaloneExport: true);
        var materialized = header + MaterializeTemplate(templateText, bindings);

        Directory.CreateDirectory(exportDirectory);
        var safeProj = Regex.Replace(string.IsNullOrWhiteSpace(project.Id) ? "bridge_car" : project.Id, @"[^A-Za-z0-9_-]", "_");
        var fileName = $"jc_gd_ng_{safeProj}_{versionTag}_{DateTime.Now:yyyyMMdd_HHmmss}.mac";
        var fullPath = Path.Combine(exportDirectory, fileName);

        WriteAsciiAtomically(fullPath, materialized);

        var readbackText = File.ReadAllText(fullPath, Encoding.ASCII);
        var audit = RunTripleConsistencyAudit(
            readbackText,
            expectedVersionTag: versionTag,
            expectedBindings: bindings,
            templateSha256: templateSha,
            syncedFileName: fileName,
            syncedFullPath: fullPath,
            compactSpec: syncedState.CompactSummary);

        return (fullPath, audit);
    }

    public static CadCaeSyncAuditRecord RunTripleConsistencyAudit(
        string materializedApdlText,
        string expectedVersionTag,
        IReadOnlyDictionary<string, double> expectedBindings,
        string templateSha256,
        string syncedFileName,
        string syncedFullPath,
        string compactSpec)
    {
        // 1. Version Tag Consistency
        var verMatch = SyncVersionHeaderPattern.Match(materializedApdlText);
        var versionMatched = verMatch.Success &&
            string.Equals(verMatch.Groups[1].Value, expectedVersionTag, StringComparison.OrdinalIgnoreCase);

        // 2. Numeric Parameter Readback Consistency (|x_SW - x_APDL| <= 1e-3 mm)
        var parsedAssignments = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
        foreach (Match m in ScalarAssignmentPattern.Matches(materializedApdlText))
        {
            if (double.TryParse(m.Groups[2].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var val))
            {
                parsedAssignments[m.Groups[1].Value] = val;
            }
        }

        var hasUnresolvedToken = PlaceholderPattern.IsMatch(materializedApdlText);
        var maxDiff = 0.0;
        var verifiedCount = 0;
        var allFoundAndWithinTol = !hasUnresolvedToken;
        var mismatchDetails = new List<string>();

        foreach (var (key, expected) in expectedBindings)
        {
            if (!parsedAssignments.TryGetValue(key, out var actual))
            {
                allFoundAndWithinTol = false;
                mismatchDetails.Add($"{key}:缺失");
                continue;
            }

            var diff = Math.Abs(actual - expected);
            var relative = key.EndsWith("_RHO", StringComparison.OrdinalIgnoreCase) ||
                           key.Equals("PLATE_MAT_RATIO", StringComparison.OrdinalIgnoreCase);
            if (!relative && diff > maxDiff) maxDiff = diff;
            var tolerance = relative ? Math.Abs(expected) * 1e-4 : MaxAllowedParameterDiffMm;
            if (double.IsFinite(diff) && (!relative || expected > 0 && actual > 0) && diff <= tolerance)
            {
                verifiedCount++;
            }
            else
            {
                allFoundAndWithinTol = false;
                mismatchDetails.Add($"{key}:Δ={diff:G6}，容差={tolerance:G6}");
            }
        }

        // 3. Local-Axis Order (SECDATA H,B,t -> W1=Vertical Strong Axis H, W2=Lateral B), Inclined Orientation Keypoints (K,10003/10004), & Support Integrity (BC_MODE=3, no fake Y=5014.86 support)
        var hasUpperHrecOrder = materializedApdlText.Contains("SECDATA,UPPER_H,UPPER_B,UPPER_T,UPPER_T,UPPER_T,UPPER_T", StringComparison.OrdinalIgnoreCase);
        var hasLowerHrecOrder = materializedApdlText.Contains("SECDATA,LOWER_H,LOWER_B,LOWER_T,LOWER_T,LOWER_T,LOWER_T", StringComparison.OrdinalIgnoreCase);
        var hasInclinedOrientKp =
            (materializedApdlText.Contains("K,10003,", StringComparison.OrdinalIgnoreCase) || materializedApdlText.Contains("k,10003,", StringComparison.OrdinalIgnoreCase)) &&
            (materializedApdlText.Contains("K,10004,", StringComparison.OrdinalIgnoreCase) || materializedApdlText.Contains("k,10004,", StringComparison.OrdinalIgnoreCase));
        var hasBc3 = parsedAssignments.TryGetValue("BC_MODE", out var bcMode) && Math.Abs(bcMode - 3.0) < 1e-6;
        var hasPositiveGrav = parsedAssignments.TryGetValue("GRAV_Y", out var gravY) && gravY > 9800.0;
        var noFakeCantileverSupport = !materializedApdlText.Contains("Y,5014.86", StringComparison.OrdinalIgnoreCase);

        var axisAndBcChecked = hasUpperHrecOrder && hasLowerHrecOrder && hasInclinedOrientKp && hasBc3 && hasPositiveGrav && noFakeCantileverSupport;
        var triplePassed = versionMatched && allFoundAndWithinTol && axisAndBcChecked;

        var summary = triplePassed
            ? $"CAD/CAE 三重一致性校验通过（版本 {expectedVersionTag} 绑定一致；{verifiedCount}/{expectedBindings.Count} 项参数回读一致，密度与板材密度比相对容差 1e-4，其他标量绝对容差 0.001；SECDATA 局部轴序/斜桁架定向点 K10003·K10004/BC3 支座与重力方向校验通过）。"
            : $"CAD/CAE 三重一致性存在异常：版本匹配={versionMatched}，参数回读={allFoundAndWithinTol}（{string.Join("、", mismatchDetails)}），轴向与支座校验={axisAndBcChecked}。";

        return new CadCaeSyncAuditRecord
        {
            VersionTag = expectedVersionTag,
            SyncedAt = DateTime.Now,
            SyncedFileName = syncedFileName,
            CurrentModelFileName = "current_model.inp",
            SyncedFullPath = syncedFullPath,
            TemplateSha256 = templateSha256,
            TripleCheckPassed = triplePassed,
            VersionTagMatched = versionMatched,
            NumericParityPassed = allFoundAndWithinTol,
            MaxAbsDiffMm = Math.Round(maxDiff, 6),
            AxisOrientationChecked = axisAndBcChecked,
            VerifiedParameterCount = verifiedCount,
            CompactParameterSpec = compactSpec,
            AuditSummary = summary
        };
    }

    public static FiveDomainStateRecord BuildUnifiedState(DesignProjectRecord project)
    {
        var s = project.FiveDomainState?.Clone() ?? FiveDomainStateRecord.CreateBaseline();
        s.UpperB = project.UpperChord.WidthMm;
        s.UpperH = project.UpperChord.HeightMm;
        s.UpperT = project.UpperChord.ThicknessMm;
        s.LowerB = project.LowerChord.WidthMm;
        s.LowerH = project.LowerChord.HeightMm;
        s.LowerT = project.LowerChord.ThicknessMm;
        return s;
    }

    private static string MaterializeTemplate(string templateText, IReadOnlyDictionary<string, double> bindings)
    {
        var missing = new List<string>();
        var result = PlaceholderPattern.Replace(templateText, match =>
        {
            var key = match.Groups[1].Value;
            if (!bindings.TryGetValue(key, out var val))
            {
                missing.Add(key);
                return match.Value;
            }

            return val.ToString("G17", CultureInfo.InvariantCulture);
        });

        if (missing.Count > 0 || result.Contains("@@PARAM:", StringComparison.Ordinal))
        {
            throw new InvalidOperationException($"APDL 模板参数替换不完整，缺失参数：{string.Join(", ", missing.Distinct())}");
        }

        return result;
    }

    private static string BuildSyncHeader(
        string projectId,
        string versionTag,
        string templateSha256,
        FiveDomainStateRecord state,
        bool isStandaloneExport = false)
    {
        var sb = new StringBuilder();
        sb.AppendLine("! ==============================================================================");
        sb.AppendLine($"! CAD_CAE_SYNC_VERSION: {versionTag}");
        sb.AppendLine($"! PROJECT_ID: {Regex.Replace(projectId ?? "default", @"[^\x20-\x7E]", "_")}");
        sb.AppendLine($"! SYNCED_UTC: {DateTime.UtcNow:yyyy-MM-ddTHH:mm:ssZ}");
        sb.AppendLine($"! TEMPLATE_SHA256: {templateSha256}");
        sb.AppendLine(string.Format(
            CultureInfo.InvariantCulture,
            "! SPEC_SUMMARY: G1={0:0.#}x{1:0.#}x{2:0.#} G2={3:0.#}x{4:0.#}x{5:0.#} G2C=t{6:0.#} G3=t{7:0.#} G4=t{8:0.#} G5=H150({9:0.#}/{10:0.#}) G6=t{11:0.#}/{12:0.#} G7=t{13:0.#} G8=t{14:0.#} LIVE={15:0}kg",
            state.UpperB, state.UpperH, state.UpperT,
            state.LowerB, state.LowerH, state.LowerT,
            state.Col70T, state.WebT, state.TowerT,
            state.PortalTf, state.PortalTw,
            state.PlateMidT, state.PlateIncT,
            state.GuardrailT, state.FlangeT,
            state.RatedLiveLoadKg));
        if (isStandaloneExport)
        {
            sb.AppendLine("! STANDALONE_EXPORT: Ready for direct /INPUT in ANSYS Mechanical APDL 18.0+ GUI or -b batch mode.");
        }
        sb.AppendLine("! ==============================================================================");
        return sb.ToString();
    }

    private static void WriteAsciiAtomically(string targetPath, string content)
    {
        var tempPath = targetPath + ".tmp." + Guid.NewGuid().ToString("N")[..8];
        File.WriteAllText(tempPath, content, Encoding.ASCII);
        File.Move(tempPath, targetPath, overwrite: true);
    }
}
