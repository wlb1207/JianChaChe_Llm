using System.IO;
using System.Text;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Cad;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Project;

public sealed record ReleaseGateCheckItem(
    string GateName,
    bool Passed,
    bool IsHardBlock,
    string Detail);

public sealed record DesignReleaseReadinessResult(
    bool CanRelease,
    bool HasWarnings,
    IReadOnlyList<ReleaseGateCheckItem> Checks,
    FiveDomainSimulationRecord? MatchedSimulation,
    IReadOnlyList<string> ParameterMismatches)
{
    [System.Text.Json.Serialization.JsonPropertyName("engineering_release")]
    public bool EngineeringRelease => false;

    public string ToMarkdownSummary(DesignProjectRecord project)
    {
        var sb = new StringBuilder();
        var icon = CanRelease ? (HasWarnings ? "⚠️" : "✅") : "🛑";
        sb.AppendLine($"### {icon} 研究版本归档前一致性与合规闸门检查 · {project.Name}（{project.VersionTag}）");
        sb.AppendLine(ResearchScope.Notice);
        sb.AppendLine();
        foreach (var c in Checks)
        {
            var mark = c.Passed ? "✅" : (c.IsHardBlock ? "❌ [硬拦截]" : "⚠️ [提醒]");
            sb.AppendLine($"- **{c.GateName}**：{mark} {c.Detail}");
        }

        if (!CanRelease)
        {
            sb.AppendLine();
            sb.Append("由于存在上述硬拦截项，系统已暂缓生成研究版计算说明书与交付包，防止把旧仿真结果误配到新改模参数上。请先点击下方按钮补跑一次四维全套实算或修正红线后再归档研究资料。");
        }
        return sb.ToString().TrimEnd();
    }
}

public sealed record DesignReleaseExecutionResult(
    bool Succeeded,
    string Message,
    DesignReleaseReadinessResult Readiness,
    DesignReleaseRecord? ReleaseRecord = null,
    string? ReleaseDirectory = null,
    string? WordReportPath = null,
    string? ApdlScriptPath = null,
    string? ManifestPath = null,
    AutoCad2DExportResult? Cad2DResult = null)
{
    [System.Text.Json.Serialization.JsonPropertyName("engineering_release")]
    public bool EngineeringRelease => false;
}

public sealed record DesignRelease2DSupplementResult(
    bool Succeeded,
    bool IsEnvironmentDegraded,
    string Message,
    DesignReleaseRecord? ReleaseRecord = null,
    string? ReleaseDirectory = null,
    string? BinderPdfPath = null,
    AutoCad2DExportResult? Cad2DResult = null)
{
    [System.Text.Json.Serialization.JsonPropertyName("engineering_release")]
    public bool EngineeringRelease => false;
}

public delegate Task<AutoCad2DExportResult> Cad2DExportRunnerDelegate(
    DesignReleaseRecord release,
    FiveDomainStateRecord state,
    string outputDirectory,
    AutoCad2DExportOptions options,
    Action<string>? onProgress,
    CancellationToken ct);

/// <summary>
/// Phase 1: Exploration-Silence -> Freeze/Release Gate Service.
/// Ensures Word Calculation Books &amp; Release Packages are only emitted when the user explicitly
/// freezes the final design AND current 8-domain geometry/materials match the latest ANSYS verification.
/// </summary>
public static class DesignReleaseGateService
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true
    };

    public static bool IsReleaseCommand(string? userInput, out bool forceReleaseDespiteWarnings)
    {
        forceReleaseDespiteWarnings = false;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (text.Contains("?", StringComparison.Ordinal) || text.Contains("？", StringComparison.Ordinal) ||
            text.Contains("怎么", StringComparison.Ordinal) || text.Contains("如何", StringComparison.Ordinal) ||
            text.Contains("为什么", StringComparison.Ordinal) || text.Contains("不要", StringComparison.Ordinal) ||
            text.Contains("取消", StringComparison.Ordinal))
        {
            return false;
        }

        forceReleaseDespiteWarnings = text.Contains("强制", StringComparison.Ordinal) ||
                                      text.Contains("忽略提醒", StringComparison.Ordinal);

        return text.Contains("归档研究交付包", StringComparison.Ordinal) ||
               text.Contains("定型发布", StringComparison.Ordinal) ||
               text.Contains("确认定型", StringComparison.Ordinal) ||
               text.Contains("最终定型", StringComparison.Ordinal) ||
               text.Contains("发布交付包", StringComparison.Ordinal) ||
               text.Contains("生成交付包", StringComparison.Ordinal) ||
               text.Contains("定型并生成说明书", StringComparison.Ordinal) ||
               text.Contains("定型生成计算书", StringComparison.Ordinal) ||
               (text.Contains("定型", StringComparison.Ordinal) &&
                (text.Contains("计算书", StringComparison.Ordinal) || text.Contains("说明书", StringComparison.Ordinal) || text.Contains("发布", StringComparison.Ordinal)));
    }

    public static bool TryResolveExplicit2DToggleInCommand(string? userInput, out bool explicitExport2D)
    {
        explicitExport2D = true;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (text.Contains("不出2D", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("跳过2D", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("暂不出2D", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("不出CAD", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("不含2D", StringComparison.OrdinalIgnoreCase))
        {
            explicitExport2D = false;
            return true;
        }

        if (text.Contains("同出2D", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("并出2D", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("含2D生产图", StringComparison.OrdinalIgnoreCase))
        {
            explicitExport2D = true;
            return true;
        }

        return false;
    }

    public static bool IsSupplement2DDrawingsCommand(string? userInput, out string? targetReleaseTag)
    {
        targetReleaseTag = null;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (text.Contains('?') || text.Contains('？') ||
            text.Contains("怎么", StringComparison.Ordinal) ||
            text.Contains("如何", StringComparison.Ordinal) ||
            text.Contains("为什么", StringComparison.Ordinal) ||
            text.Contains("不要", StringComparison.Ordinal) ||
            text.Contains("取消", StringComparison.Ordinal))
        {
            return false;
        }

        var matchTag = System.Text.RegularExpressions.Regex.Match(text, @"\b(R\d+)\b", System.Text.RegularExpressions.RegexOptions.IgnoreCase);
        if (matchTag.Success)
        {
            targetReleaseTag = matchTag.Groups[1].Value.ToUpperInvariant();
        }

        return text.Contains("补打2D", StringComparison.OrdinalIgnoreCase) ||
               text.Contains("补打 2D", StringComparison.OrdinalIgnoreCase) ||
               text.Contains("补出2D", StringComparison.OrdinalIgnoreCase) ||
               text.Contains("重出2D", StringComparison.OrdinalIgnoreCase) ||
               text.Contains("重新生成2D", StringComparison.OrdinalIgnoreCase) ||
               text.Contains("补打CAD", StringComparison.OrdinalIgnoreCase) ||
               text.Contains("补打生产图", StringComparison.Ordinal) ||
               text.Contains("独立补打 14 张 2D 生产图", StringComparison.Ordinal);
    }

    public static DesignReleaseReadinessResult EvaluateReadiness(DesignProjectRecord project)
    {
        ArgumentNullException.ThrowIfNull(project);

        var checks = new List<ReleaseGateCheckItem>();
        var state = project.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var latestSim = project.FiveDomainSimulations?
            .LastOrDefault(s => s.Succeeded);

        // Gate 1: Material & Engineering Guardrail Integrity
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            state.TrussMaterialCode,
            state.PortalMaterialCode,
            state.GuardrailMaterialCode,
            state.EffectivePlateMaterialCode);
        checks.Add(new ReleaseGateCheckItem(
            GateName: "闸门 1 · 分部位材料合规与防错配核验",
            Passed: matVal.IsValid,
            IsHardBlock: true,
            Detail: matVal.IsValid
                ? $"材料配置合法：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(state)}（JT/T 1430 悬臂活载限值 {matVal.CantileverLiveDeflectionLimitMm:0.00} mm）。"
                : string.Join("；", matVal.Errors)));

        // Gate 2: CAD/CAE Parameter & Material 100% Parity
        var mismatches = new List<string>();
        if (latestSim is null)
        {
            checks.Add(new ReleaseGateCheckItem(
                GateName: "闸门 2 · 三维模型与本机 ANSYS 实算同源一致性",
                Passed: false,
                IsHardBlock: true,
                Detail: "本项目尚未执行针对当前方案的本机 ANSYS 实算复核，请先运行一次「四维全套实算」后再归档研究资料。"));
        }
        else
        {
            var resolvedTpl = ResolveEffectiveTemplateSha256(latestSim.TemplateSha256, latestSim.CaseDirectory, out var verifiedFromCaseFile);
            mismatches = CompareParameters(
                state,
                latestSim.Parameters,
                latestSim.TemplateSha256,
                latestSim.CaseDirectory,
                latestSim.FatigueWorkClass);
            var parityOk = mismatches.Count == 0;
            var tplVerifyTag = verifiedFromCaseFile && !string.IsNullOrWhiteSpace(resolvedTpl)
                ? "（已通过原算例输入文件核验模板版本）"
                : string.Empty;
            checks.Add(new ReleaseGateCheckItem(
                GateName: "闸门 2 · 三维模型与本机 ANSYS 实算同源一致性",
                Passed: parityOk,
                IsHardBlock: true,
                Detail: parityOk
                    ? $"当前模型参数、载荷工况、疲劳级别与材料（{project.VersionTag}）和最近一次 ANSYS 实算（{latestSim.ExecutedAt:MM-dd HH:mm}，{latestSim.SchemeLabel}）100% 同源一致{tplVerifyTag}。"
                    : $"检测到改模、换材、变更载荷/腐蚀/疲劳工况或模板来源待核验（不一致项：{string.Join("、", mismatches)}），禁止将旧仿真结果写入新版送审计算书。"));
        }

        // Gate 3: 4D Compliance Audit (Static + 5-Zone LC7 Walkway Shell + Whole-Vehicle Overturning/Buckling + Modal + Fatigue)
        if (latestSim is not null)
        {
            var plateFallbackAllow = VehicleMaterialCatalogService.GetMaterial(
                state.EffectivePlateMaterialCode,
                state.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B").AllowableComboAMpa;
            var lc7Audit = FiveDomainApdlVerificationService.EvaluateShellLc7(latestSim, plateFallbackAllow, requireShellModel: true);
            var shellOk = latestSim.ShellLc7Passed && lc7Audit.DataComplete && lc7Audit.Passed;
            var safetyOk = latestSim.WholeVehicleSafetyPassed;
            var staticOk = latestSim.CompliancePassed && shellOk && safetyOk;
            var extraDetail = new List<string>
            {
                $"LC7 五区壳板：{lc7Audit.VerdictSummary}"
            };
            if (latestSim.OverturningKCase2 > 0.01)
            {
                extraDetail.Add($"抗倾覆 K₂={latestSim.OverturningKCase2:0.00}/轻载轨 R_min={latestSim.LightRailReactionKn:0.0} kN");
            }
            var extraText = extraDetail.Count > 0 ? "；" + string.Join("；", extraDetail) : string.Empty;
            checks.Add(new ReleaseGateCheckItem(
                GateName: "闸门 3 · 静力强度、刚度、走道踩踏与抗倾覆稳定校核",
                Passed: staticOk,
                IsHardBlock: true,
                Detail: staticOk
                    ? $"通过（LC1 {latestSim.Lc1StressMpa:0.0} MPa / {latestSim.Lc1DeflectionMm:0.00} mm，LC2 {latestSim.Lc2StressMpa:0.0} MPa / {latestSim.Lc2DeflectionMm:0.00} mm，LC5 {latestSim.Lc5LiveDeflectionMm:0.00} mm{extraText}）。"
                    : $"未通过：{latestSim.ComplianceVerdict}{extraText}，请先修正超限或补齐缺失数据。"));

            var modalAudit = FatigueAndModalEvaluationService.EvaluateModalResonance(latestSim.ModalFrequenciesHz, latestSim.ModalPrestressed);
            var hasModal = modalAudit.HasModalData;
            var modalResonanceOk = !hasModal || modalAudit.ResonancePassed;
            var hasFatigue = latestSim.FatigueMinSafetyFactorK3 > 0;
            var reqFatClass = FatigueAndModalEvaluationService.NormalizeWorkClass(state.FatigueWorkClass);
            var simFatClass = FatigueAndModalEvaluationService.NormalizeWorkClass(latestSim.FatigueWorkClass);
            var fatigueClassMatch = !hasFatigue || string.Equals(reqFatClass, simFatClass, StringComparison.OrdinalIgnoreCase);
            var fatigueOk = !hasFatigue || (latestSim.FatiguePassedK3 && fatigueClassMatch);
            var gate4HardBlock = (hasModal && !modalAudit.ResonancePassed) || (hasFatigue && !fatigueOk);
            string gate4Detail;
            if (hasModal && !modalAudit.ResonancePassed)
            {
                gate4Detail = $"模态避频校核未通过：一阶基频 f1={modalAudit.FundamentalFrequencyHz:0.000} Hz < {modalAudit.MinSafeFrequencyHz:0.00} Hz（接近脉动风主频带 0.05~0.35 Hz，存在低频风振共振风险），禁止直接定型。";
            }
            else if (hasFatigue && !fatigueClassMatch)
            {
                gate4Detail = $"疲劳工作级别不一致：当前方案要求 {reqFatClass} 级，但实算疲劳结果为 {simFatClass} 级，须按 {reqFatClass} 级重新执行疲劳后处理后方可定型。";
            }
            else if (!fatigueOk)
            {
                gate4Detail = $"疲劳 K3 安全系数不足（{simFatClass} 级 nf={latestSim.FatigueMinSafetyFactorK3:0.00} < 1.0），禁止直接定型。";
            }
            else if (hasModal && hasFatigue)
            {
                gate4Detail = $"四维全项齐全且通过（前 {latestSim.ModalFrequenciesHz.Length} 阶模态基频 f1={modalAudit.FundamentalFrequencyHz:0.000} Hz ≥ {modalAudit.MinSafeFrequencyHz:0.00} Hz 避频合格；{simFatClass} 级疲劳 K3 nf={latestSim.FatigueMinSafetyFactorK3:0.00} / K4 nf={latestSim.FatigueMinSafetyFactorK4:0.00}）。";
            }
            else
            {
                gate4Detail = "当前仅有静力或疲劳数据，缺少完整的预应力模态结果。可归档研究资料，须补充四维实算后再复核。";
            }
            checks.Add(new ReleaseGateCheckItem(
                GateName: "闸门 4 · 模态动力学与双国标疲劳完备性",
                Passed: hasModal && modalAudit.ResonancePassed && hasFatigue && fatigueOk,
                IsHardBlock: gate4HardBlock,
                Detail: gate4Detail));
        }

        // Gate 5 (Advisory / Non-blocking): SolidWorks 3D Material & Mass Parity Status
        var swSync = project.LastSolidWorksMaterialSync;
        var swSyncedAndMatched = swSync is not null && swSync.MatchesState(state) && swSync.UpdatedPartCount > 0;
        checks.Add(new ReleaseGateCheckItem(
            GateName: "闸门 5 · SolidWorks 三维模型材质与总重同源核对",
            Passed: swSyncedAndMatched,
            IsHardBlock: false,
            Detail: swSyncedAndMatched
                ? $"已同源回写（{swSync!.SyncedAt:MM-dd HH:mm}，{swSync.UpdatedPartCount}/{swSync.TotalUniqueParts} 零件 / {swSync.TotalActiveInstances} 实例，实测总装质量 {swSync.AssemblyMassKg:0.0} kg，质心 {swSync.CenterOfMassText}）。"
                : swSync is not null
                    ? $"提醒：SolidWorks 三维模型仍停留在旧材质组合（{swSync.TrussMaterialCode}/{swSync.PortalMaterialCode}/{swSync.PlateMaterialCode}），建议点击「同步 SolidWorks 三维材质与总重」使三维模型、BOM 与计算书同源（不阻塞本次发布）。"
                    : "提醒：尚未向 SolidWorks 三维零件写入当前材料库与 BOM 属性，建议定型前执行一次「同步 SolidWorks 三维材质与总重」（不阻塞本次发布）。"));

        var hardBlocked = checks.Any(c => !c.Passed && c.IsHardBlock);
        var hasWarnings = checks.Any(c => !c.Passed && !c.IsHardBlock);
        return new DesignReleaseReadinessResult(
            CanRelease: !hardBlocked,
            HasWarnings: hasWarnings,
            Checks: checks,
            MatchedSimulation: latestSim,
            ParameterMismatches: mismatches);
    }

    public static DesignReleaseExecutionResult ExecuteFreezeAndRelease(
        DesignProjectRecord project,
        IReadOnlyList<(DesignConversationSummary Summary, DesignConversationRecord? Record)> conversations,
        string reportsRootDirectory,
        string? companyNameOverride = null,
        string? bridgeProjectNameOverride = null,
        string? docPrefixOverride = null,
        string? releaseNotes = null)
    {
        var readiness = EvaluateReadiness(project);
        if (!readiness.CanRelease)
        {
            return new DesignReleaseExecutionResult(
                Succeeded: false,
                Message: readiness.ToMarkdownSummary(project),
                Readiness: readiness);
        }

        if (!string.IsNullOrWhiteSpace(companyNameOverride))
            project.ReleaseCompanyName = companyNameOverride.Trim();
        if (!string.IsNullOrWhiteSpace(bridgeProjectNameOverride))
            project.ReleaseBridgeProjectName = bridgeProjectNameOverride.Trim();
        if (!string.IsNullOrWhiteSpace(docPrefixOverride))
            project.ReleaseDocPrefix = docPrefixOverride.Trim();

        var releaseSeq = (project.ReleaseHistory?.Count ?? 0) + 1;
        var releaseTag = $"R{releaseSeq}";
        var now = DateTime.Now;
        var safeProj = string.Concat(ResearchScope.NeutralText(project.Name).Select(ch => Path.GetInvalidFileNameChars().Contains(ch) ? '_' : ch));
        var folderName = $"Release_{safeProj}_{project.VersionTag}_{releaseTag}_{now:yyyyMMdd_HHmm}";
        var releaseDir = AppPaths.RequireWorkPath(Path.GetFullPath(Path.Combine(reportsRootDirectory, folderName)));
        Directory.CreateDirectory(releaseDir);

        // Stamp frozen milestone metadata BEFORE generating the formal .docx so cover page & headers reflect "研究归档版 · V*-R*"
        var prevStage = project.DesignStage;
        var prevFrozenTag = project.FrozenVersionTag;
        var prevFrozenAt = project.FrozenAt;
        project.DesignStage = "Frozen";
        project.FrozenVersionTag = $"{project.VersionTag}-{releaseTag}";
        project.FrozenAt = now;

        string docxPath;
        string apdlPath;
        var sim = readiness.MatchedSimulation!;
        var hasModal = sim.ModalFrequenciesHz is { Length: > 0 };
        try
        {
            // 1. Export Formal Multi-Material Enterprise Calculation Book (.docx) explicitly bound to readiness.MatchedSimulation
            docxPath = DesignReportWordExporter.Export(project, conversations, releaseDir, boundSimulation: sim);

            // 2. Export Matching Versioned Standalone Runnable APDL Script (.mac)
            (apdlPath, _) = CadCaeApdlSyncService.ExportStandaloneRunnableApdl(
                project,
                releaseDir,
                includeModal: hasModal,
                renderContours: true);
        }
        catch
        {
            project.DesignStage = prevStage;
            project.FrozenVersionTag = prevFrozenTag;
            project.FrozenAt = prevFrozenAt;
            throw;
        }

        var docPrefix = string.IsNullOrWhiteSpace(project.ReleaseDocPrefix) ? "JC-GD-NG" : ResearchScope.NeutralText(project.ReleaseDocPrefix);
        var drawingDocPrefix = string.IsNullOrWhiteSpace(project.ReleaseDrawingDocPrefix) ? "JC4.2" : ResearchScope.NeutralText(project.ReleaseDrawingDocPrefix.Trim());
        var docNumber = $"{docPrefix}-JS-{now:yyyyMM}-{project.VersionTag}-{releaseTag}";
        var state = (project.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline()).Clone();
        var record = new DesignReleaseRecord
        {
            ReleaseTag = releaseTag,
            VersionTag = project.VersionTag,
            ReleasedAt = now,
            OwnerName = ResearchScope.NeutralText(project.ReleaseOwnerName),
            CompanyName = ResearchScope.NeutralText(project.ReleaseCompanyName),
            BridgeProjectName = ResearchScope.NeutralText(project.ReleaseBridgeProjectName),
            DocNumber = docNumber,
            DrawingDocPrefix = drawingDocPrefix,
            ReleaseFolderName = folderName,
            WordReportFileName = Path.GetFileName(docxPath),
            ApdlScriptFileName = Path.GetFileName(apdlPath),
            MaterialProfileSummary = VehicleMaterialCatalogService.FormatMaterialProfileCompact(state),
            ParameterSummary = state.CompactSummary,
            MassTotalKg = sim.MassTotalKg,
            AllFourDimensionsVerified = hasModal && sim.FatigueMinSafetyFactorK3 > 0 && sim.CompliancePassed && sim.FatiguePassedK3,
            ReleaseNotes = ResearchScope.NeutralText(releaseNotes ?? (readiness.HasWarnings ? "研究归档，保留提醒" : "四维校核完成，研究归档")),
            Cad2DStatus = "NotRequested",
            Cad2DStatusNote = "同步定型接口：已生成数字化交付清单供 2D 出图引擎读取或后续一键补打"
        };

        // 3. Write machine-readable release_manifest.json (Task 3 AutoCAD 2D DWG/PDF & downstream DXF/BOM consume this!)
        var manifestPath = Path.Combine(releaseDir, "release_manifest.json");
        WriteReleaseManifestFile(manifestPath, project, record, state, sim, drawingDocPrefix);

        // 4. Append milestone to ReleaseHistory
        project.ReleaseHistory ??= [];
        project.ReleaseHistory.Add(record);
        project.UpdatedAt = now;

        var msg = BuildReleaseReceiptMarkdown(project, record, state, sim, folderName, cad2DResult: null);

        return new DesignReleaseExecutionResult(
            Succeeded: true,
            Message: msg,
            Readiness: readiness,
            ReleaseRecord: record,
            ReleaseDirectory: releaseDir,
            WordReportPath: docxPath,
            ApdlScriptPath: apdlPath,
            ManifestPath: manifestPath);
    }

    /// <summary>
    /// Task 4: Asynchronous Freeze &amp; Release Pipeline with default-enabled 2D Production Drawings
    /// (AutoCAD 2024 DWG + 14-sheet A3 vector PDF binder), user opt-out toggle, and zero-error graceful degradation
    /// when AutoCAD / master templates are absent.
    /// </summary>
    public static async Task<DesignReleaseExecutionResult> ExecuteFreezeAndReleaseAsync(
        DesignProjectRecord project,
        IReadOnlyList<(DesignConversationSummary Summary, DesignConversationRecord? Record)> conversations,
        string reportsRootDirectory,
        bool? export2DDrawingsOverride = null,
        string? companyNameOverride = null,
        string? bridgeProjectNameOverride = null,
        string? docPrefixOverride = null,
        string? drawingDocPrefixOverride = null,
        string? releaseNotes = null,
        AutoCad2DExportOptions? cad2DOptionsOverride = null,
        Cad2DExportRunnerDelegate? cad2DRunnerOverride = null,
        Action<string>? onProgress = null,
        CancellationToken ct = default)
    {
        var readiness = EvaluateReadiness(project);
        if (!readiness.CanRelease)
        {
            return new DesignReleaseExecutionResult(
                Succeeded: false,
                Message: readiness.ToMarkdownSummary(project),
                Readiness: readiness);
        }

        if (!string.IsNullOrWhiteSpace(companyNameOverride))
            project.ReleaseCompanyName = companyNameOverride.Trim();
        if (!string.IsNullOrWhiteSpace(bridgeProjectNameOverride))
            project.ReleaseBridgeProjectName = bridgeProjectNameOverride.Trim();
        if (!string.IsNullOrWhiteSpace(docPrefixOverride))
            project.ReleaseDocPrefix = docPrefixOverride.Trim();
        if (!string.IsNullOrWhiteSpace(drawingDocPrefixOverride))
            project.ReleaseDrawingDocPrefix = drawingDocPrefixOverride.Trim();

        var shouldExport2D = export2DDrawingsOverride ?? project.AutoExport2DDrawingsOnRelease;
        var releaseSeq = (project.ReleaseHistory?.Count ?? 0) + 1;
        var releaseTag = $"R{releaseSeq}";
        var now = DateTime.Now;
        var safeProj = string.Concat(ResearchScope.NeutralText(project.Name).Select(ch => Path.GetInvalidFileNameChars().Contains(ch) ? '_' : ch));
        var folderName = $"Release_{safeProj}_{project.VersionTag}_{releaseTag}_{now:yyyyMMdd_HHmm}";
        var releaseDir = AppPaths.RequireWorkPath(Path.GetFullPath(Path.Combine(reportsRootDirectory, folderName)));
        Directory.CreateDirectory(releaseDir);

        var prevStage = project.DesignStage;
        var prevFrozenTag = project.FrozenVersionTag;
        var prevFrozenAt = project.FrozenAt;
        project.DesignStage = "Frozen";
        project.FrozenVersionTag = $"{project.VersionTag}-{releaseTag}";
        project.FrozenAt = now;

        string docxPath = string.Empty;
        string apdlPath = string.Empty;
        var sim = readiness.MatchedSimulation!;
        var hasModal = sim.ModalFrequenciesHz is { Length: > 0 };
        try
        {
            onProgress?.Invoke($"[Progress] 正在生成研究归档版《结构设计计算说明书》(.docx) 与同源 APDL 命令流（{project.FrozenVersionTag}）...");
            await Task.Run(() =>
            {
                ct.ThrowIfCancellationRequested();
                docxPath = DesignReportWordExporter.Export(project, conversations, releaseDir, boundSimulation: sim);
                (apdlPath, _) = CadCaeApdlSyncService.ExportStandaloneRunnableApdl(
                    project,
                    releaseDir,
                    includeModal: hasModal,
                    renderContours: true);
            }, ct);
        }
        catch
        {
            project.DesignStage = prevStage;
            project.FrozenVersionTag = prevFrozenTag;
            project.FrozenAt = prevFrozenAt;
            throw;
        }

        var docPrefix = string.IsNullOrWhiteSpace(project.ReleaseDocPrefix) ? "JC-GD-NG" : ResearchScope.NeutralText(project.ReleaseDocPrefix);
        var drawingDocPrefix = string.IsNullOrWhiteSpace(project.ReleaseDrawingDocPrefix) ? "JC4.2" : ResearchScope.NeutralText(project.ReleaseDrawingDocPrefix.Trim());
        var docNumber = $"{docPrefix}-JS-{now:yyyyMM}-{project.VersionTag}-{releaseTag}";
        var state = (project.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline()).Clone();
        var record = new DesignReleaseRecord
        {
            ReleaseTag = releaseTag,
            VersionTag = project.VersionTag,
            ReleasedAt = now,
            OwnerName = ResearchScope.NeutralText(project.ReleaseOwnerName),
            CompanyName = ResearchScope.NeutralText(project.ReleaseCompanyName),
            BridgeProjectName = ResearchScope.NeutralText(project.ReleaseBridgeProjectName),
            DocNumber = docNumber,
            DrawingDocPrefix = drawingDocPrefix,
            ReleaseFolderName = folderName,
            WordReportFileName = Path.GetFileName(docxPath),
            ApdlScriptFileName = Path.GetFileName(apdlPath),
            MaterialProfileSummary = VehicleMaterialCatalogService.FormatMaterialProfileCompact(state),
            ParameterSummary = state.CompactSummary,
            MassTotalKg = sim.MassTotalKg,
            AllFourDimensionsVerified = hasModal && sim.FatigueMinSafetyFactorK3 > 0 && sim.CompliancePassed && sim.FatiguePassedK3,
            ReleaseNotes = releaseNotes ?? (readiness.HasWarnings ? "研究归档，保留提醒" : "四维校核完成，研究归档")
        };

        var manifestPath = Path.Combine(releaseDir, "release_manifest.json");
        WriteReleaseManifestFile(manifestPath, project, record, state, sim, drawingDocPrefix);

        AutoCad2DExportResult? cad2DResult = null;
        if (!shouldExport2D)
        {
            record.Cad2DStatus = "SkippedByUser";
            record.Cad2DStatusNote = "定型时未勾选同出 2D 生产图纸（可随时在定型交付面板一键独立补打）";
            WriteReleaseManifestFile(manifestPath, project, record, state, sim, drawingDocPrefix);
        }
        else
        {
            cad2DResult = await RunAndRecordCad2DForReleaseAsync(
                record,
                state,
                releaseDir,
                drawingDocPrefix,
                cad2DOptionsOverride,
                cad2DRunnerOverride,
                onProgress,
                ct);
            WriteReleaseManifestFile(manifestPath, project, record, state, sim, drawingDocPrefix, cad2DResult);
        }

        project.ReleaseHistory ??= [];
        project.ReleaseHistory.Add(record);
        project.UpdatedAt = DateTime.Now;

        var message = BuildReleaseReceiptMarkdown(project, record, state, sim, folderName, cad2DResult);
        return new DesignReleaseExecutionResult(
            Succeeded: true,
            Message: message,
            Readiness: readiness,
            ReleaseRecord: record,
            ReleaseDirectory: releaseDir,
            WordReportPath: docxPath,
            ApdlScriptPath: apdlPath,
            ManifestPath: manifestPath,
            Cad2DResult: cad2DResult);
    }

    /// <summary>
    /// Task 4: Standalone 2D Production Drawings supplement / re-export for an already-frozen release package.
    /// Reads the frozen vehicleState snapshot directly from that release's release_manifest.json so subsequent
    /// draft edits in the active project never contaminate a historical frozen milestone.
    /// </summary>
    public static async Task<DesignRelease2DSupplementResult> Supplement2DDrawingsForReleaseAsync(
        DesignProjectRecord project,
        string reportsRootDirectory,
        string? targetReleaseTag = null,
        string? companyNameOverride = null,
        string? bridgeProjectNameOverride = null,
        string? drawingDocPrefixOverride = null,
        AutoCad2DExportOptions? cad2DOptionsOverride = null,
        Cad2DExportRunnerDelegate? cad2DRunnerOverride = null,
        Action<string>? onProgress = null,
        CancellationToken ct = default)
    {
        ArgumentNullException.ThrowIfNull(project);

        var history = project.ReleaseHistory ?? [];
        if (history.Count == 0)
        {
            return new DesignRelease2DSupplementResult(
                Succeeded: false,
                IsEnvironmentDegraded: false,
                Message: $"### ℹ️ 尚未找到可补打的已归档研究交付包\n\n项目《{project.Name}》当前尚无研究归档版本。请先通过四维实算并点击「归档研究交付包」。");
        }

        var record = !string.IsNullOrWhiteSpace(targetReleaseTag)
            ? history.LastOrDefault(r => string.Equals(r.ReleaseTag, targetReleaseTag.Trim(), StringComparison.OrdinalIgnoreCase))
            : history[^1];

        if (record is null)
        {
            return new DesignRelease2DSupplementResult(
                Succeeded: false,
                IsEnvironmentDegraded: false,
                Message: $"### ⚠️ 未找到定型里程碑 `{targetReleaseTag}`\n\n当前项目共有 {history.Count} 个定型记录（最新为 `{history[^1].ReleaseTag}`）。");
        }

        var releaseDir = AppPaths.RequireWorkPath(Path.GetFullPath(Path.Combine(reportsRootDirectory, record.ReleaseFolderName)));
        Directory.CreateDirectory(releaseDir);
        var manifestPath = Path.Combine(releaseDir, "release_manifest.json");

        FiveDomainStateRecord frozenState;
        AutoCad2DExportOptions? manifestOpts = null;
        JsonElement? existingSimJson = null;
        JsonElement? existingSwJson = null;

        if (File.Exists(manifestPath))
        {
            var rawJson = await File.ReadAllTextAsync(manifestPath, Encoding.UTF8, ct);
            using (var doc = JsonDocument.Parse(rawJson))
            {
                if (doc.RootElement.TryGetProperty("simulationSummary", out var simEl))
                    existingSimJson = simEl.Clone();
                if (doc.RootElement.TryGetProperty("solidWorksMassSummary", out var swEl))
                    existingSwJson = swEl.Clone();
            }
            var loadedManifest = AutoCad2DDrawingExportService.LoadReleaseManifest(manifestPath);
            frozenState = loadedManifest.VehicleState ?? (project.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline()).Clone();
            manifestOpts = loadedManifest.Drawing2DOptions;
        }
        else
        {
            frozenState = (project.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline()).Clone();
        }

        if (!string.IsNullOrWhiteSpace(companyNameOverride))
            record.CompanyName = companyNameOverride.Trim();
        else if (string.IsNullOrWhiteSpace(record.CompanyName) && !string.IsNullOrWhiteSpace(project.ReleaseCompanyName))
            record.CompanyName = project.ReleaseCompanyName.Trim();

        if (!string.IsNullOrWhiteSpace(bridgeProjectNameOverride))
            record.BridgeProjectName = bridgeProjectNameOverride.Trim();
        else if (string.IsNullOrWhiteSpace(record.BridgeProjectName) && !string.IsNullOrWhiteSpace(project.ReleaseBridgeProjectName))
            record.BridgeProjectName = project.ReleaseBridgeProjectName.Trim();

        var effectivePrefix = !string.IsNullOrWhiteSpace(drawingDocPrefixOverride)
            ? drawingDocPrefixOverride.Trim()
            : !string.IsNullOrWhiteSpace(record.DrawingDocPrefix)
                ? record.DrawingDocPrefix.Trim()
                : !string.IsNullOrWhiteSpace(manifestOpts?.DrawingDocPrefix)
                    ? manifestOpts!.DrawingDocPrefix.Trim()
                    : !string.IsNullOrWhiteSpace(project.ReleaseDrawingDocPrefix)
                        ? project.ReleaseDrawingDocPrefix.Trim()
                        : "JC4.2";
        record.DrawingDocPrefix = effectivePrefix;

        var mergedOpts = cad2DOptionsOverride?.Clone() ?? manifestOpts?.Clone() ?? new AutoCad2DExportOptions();
        mergedOpts.DrawingDocPrefix = effectivePrefix;

        var cad2DResult = await RunAndRecordCad2DForReleaseAsync(
            record,
            frozenState,
            releaseDir,
            effectivePrefix,
            mergedOpts,
            cad2DRunnerOverride,
            onProgress,
            ct);

        UpdateExistingManifestWithCad2D(manifestPath, record, frozenState, effectivePrefix, existingSimJson, existingSwJson, cad2DResult);
        project.UpdatedAt = DateTime.Now;

        var binderAbsPath = !string.IsNullOrWhiteSpace(record.Cad2DBinderPdfRelativePath)
            ? Path.Combine(releaseDir, record.Cad2DBinderPdfRelativePath.Replace('/', Path.DirectorySeparatorChar))
            : cad2DResult.MergedBinderPdfPath;

        var sb = new StringBuilder();
        if (cad2DResult.Succeeded)
        {
            sb.AppendLine($"### 🖨️ 已完成研究版 2D 图纸补打 · **{project.Name}**（`{record.VersionTag}-{record.ReleaseTag}`）");
            sb.AppendLine();
            sb.AppendLine($"- **目标交付包**：`reports/{record.ReleaseFolderName}`");
            sb.AppendLine($"- **同源锁定规格**：`{record.ParameterSummary}` · {record.MaterialProfileSummary}");
            sb.AppendLine($"- **研究图纸编号前缀**：`{record.DrawingDocPrefix}`（整车 2D 物理重算自重 **{record.Cad2DVehicleSelfWeightKg} kg**）");
            sb.AppendLine($"- **已生成研究版图纸**：");
            sb.AppendLine($"  1. **全套 {record.Cad2DSheetPdfCount} 页 A3 矢量带书签合订本**：`{record.Cad2DBinderPdfRelativePath}`");
            sb.AppendLine($"  2. **克隆同步生产 DWG（2 份）**：`{record.Cad2DTrussDwgRelativePath}`、`{record.Cad2DPortalDwgRelativePath}`");
            sb.AppendLine($"  3. **2D 审计与质量报表**：`{record.Cad2DSubfolder}/drawing_2d_audit_report.md`（原母版 SHA-256 100% 未修改）");
        }
        else if (cad2DResult.IsDegradedSkip)
        {
            sb.AppendLine($"### ℹ️ 当前环境暂未安装或未连接 AutoCAD 无头引擎（`{record.VersionTag}-{record.ReleaseTag}`）");
            sb.AppendLine();
            sb.AppendLine($"- **环境检测结果**：{record.Cad2DStatusNote}");
            sb.AppendLine($"- **已自动降级完成的工作**：已根据 `{record.VersionTag}-{record.ReleaseTag}` 定型快照预生成纯 AutoLISP 批处理脚本（`.lsp` / `.scr`）与 14 张图物理明细质量表（整车自重 **{record.Cad2DVehicleSelfWeightKg} kg**），保存在 `reports/{record.ReleaseFolderName}/{record.Cad2DSubfolder}`。");
            sb.Append("- **后续操作**：本提示不代表方案异常；在配备 AutoCAD 2024 及只读母版图纸的工作站打开本项目后，再次点击「补打 2D 图纸」即可一键出齐 14 张矢量 PDF 与合订本。");
        }
        else
        {
            sb.AppendLine($"### ⚠️ 2D 生产图补打未完成 · `{record.VersionTag}-{record.ReleaseTag}`");
            sb.AppendLine();
            sb.AppendLine($"- **原因说明**：{cad2DResult.Message}");
            sb.Append($"- **原有交付包不受影响**：`{record.WordReportFileName}` 与 `{record.ApdlScriptFileName}` 保持完好，排查后可随时点击重试。");
        }

        return new DesignRelease2DSupplementResult(
            Succeeded: cad2DResult.Succeeded,
            IsEnvironmentDegraded: cad2DResult.IsDegradedSkip,
            Message: sb.ToString().TrimEnd(),
            ReleaseRecord: record,
            ReleaseDirectory: releaseDir,
            BinderPdfPath: cad2DResult.Succeeded ? binderAbsPath : null,
            Cad2DResult: cad2DResult);
    }

    private static async Task<AutoCad2DExportResult> RunAndRecordCad2DForReleaseAsync(
        DesignReleaseRecord record,
        FiveDomainStateRecord state,
        string releaseDir,
        string drawingDocPrefix,
        AutoCad2DExportOptions? optionsOverride,
        Cad2DExportRunnerDelegate? runnerOverride,
        Action<string>? onProgress,
        CancellationToken ct)
    {
        var opts = (optionsOverride ?? new AutoCad2DExportOptions()).Clone();
        opts.DrawingDocPrefix = string.IsNullOrWhiteSpace(drawingDocPrefix) ? "JC4.2" : drawingDocPrefix.Trim();
        var subFolder = string.IsNullOrWhiteSpace(record.Cad2DSubfolder) ? "2D生产图纸" : record.Cad2DSubfolder;
        record.Cad2DSubfolder = subFolder;
        var cad2DOutDir = Path.Combine(releaseDir, subFolder);

        AutoCad2DExportResult cad2DResult;
        try
        {
            if (runnerOverride is not null)
            {
                cad2DResult = await runnerOverride(record, state, cad2DOutDir, opts, onProgress, ct);
            }
            else
            {
                var env = AutoCad2DDrawingExportService.ProbeEnvironment(opts);
                if (!env.IsReady)
                {
                    onProgress?.Invoke($"[Progress] 未检测到本机 AutoCAD 实机环境（{env.SummaryMessage}），正在自动降级预生成离线脚本与质量审计表...");
                    cad2DResult = await Task.Run(
                        () => AutoCad2DDrawingExportService.EmitOfflineDegradedBundle(record, state, cad2DOutDir, opts, env.SummaryMessage),
                        ct);
                }
                else
                {
                    opts.AcCoreConsolePath = env.AcCoreConsolePath;
                    opts.SourceDwgDirectory = env.SourceDwgDirectory;
                    cad2DResult = await AutoCad2DDrawingExportService.ExportFromStateAsync(
                        record,
                        state,
                        cad2DOutDir,
                        opts,
                        ct,
                        onProgress);
                }
            }
        }
        catch (OperationCanceledException)
        {
            record.Cad2DStatus = "ExportFailed";
            record.Cad2DStatusNote = "用户在后台出图阶段中止了 2D 图纸生成（可随时一键补打）";
            return new AutoCad2DExportResult
            {
                Succeeded = false,
                Message = record.Cad2DStatusNote,
                OutputDirectory = cad2DOutDir,
                Errors = [record.Cad2DStatusNote]
            };
        }
        catch (Exception ex)
        {
            record.Cad2DStatus = "ExportFailed";
            record.Cad2DStatusNote = $"2D 出图阶段捕获异常并已隔离保护主交付包：{ex.Message}";
            return new AutoCad2DExportResult
            {
                Succeeded = false,
                Message = record.Cad2DStatusNote,
                OutputDirectory = cad2DOutDir,
                Errors = [ex.Message]
            };
        }

        record.Cad2DVehicleSelfWeightKg = cad2DResult.Plan?.VehicleSelfWeightRoundedKg ?? record.Cad2DVehicleSelfWeightKg;

        if (cad2DResult.Succeeded)
        {
            record.Cad2DStatus = "Exported";
            record.Cad2DSheetPdfCount = cad2DResult.GeneratedSheetPdfPaths.Count;
            record.Cad2DExportedAt = DateTime.Now;
            var primaryPdf = !string.IsNullOrWhiteSpace(cad2DResult.MergedBinderPdfPath)
                ? cad2DResult.MergedBinderPdfPath!
                : (cad2DResult.GeneratedSheetPdfPaths.FirstOrDefault() ?? string.Empty);
            record.Cad2DBinderPdfRelativePath = ToUnixRelativePath(releaseDir, primaryPdf);
            record.Cad2DTrussDwgRelativePath = ToUnixRelativePath(releaseDir, cad2DResult.ClonedTrussDwgPath);
            record.Cad2DPortalDwgRelativePath = ToUnixRelativePath(releaseDir, cad2DResult.ClonedPortalDwgPath);
            record.Cad2DStatusNote = cad2DResult.Message;
        }
        else if (cad2DResult.IsDegradedSkip)
        {
            record.Cad2DStatus = "DegradedNoAutoCad";
            record.Cad2DSheetPdfCount = 0;
            record.Cad2DBinderPdfRelativePath = string.Empty;
            record.Cad2DStatusNote = cad2DResult.Message;
        }
        else
        {
            record.Cad2DStatus = "ExportFailed";
            record.Cad2DSheetPdfCount = 0;
            record.Cad2DBinderPdfRelativePath = string.Empty;
            record.Cad2DStatusNote = cad2DResult.Message;
        }

        return cad2DResult;
    }

    private static string ToUnixRelativePath(string baseDir, string? fullPath)
    {
        if (string.IsNullOrWhiteSpace(fullPath))
        {
            return string.Empty;
        }

        try
        {
            return Path.GetRelativePath(baseDir, fullPath).Replace('\\', '/');
        }
        catch
        {
            return Path.GetFileName(fullPath);
        }
    }

    private static object BuildDeliverablesPayload(DesignReleaseRecord record, AutoCad2DExportResult? cad2DResult) =>
        new
        {
            wordCalculationBook = record.WordReportFileName,
            runnableApdlScript = record.ApdlScriptFileName,
            cad2DStatus = record.Cad2DStatus,
            cad2DStatusNote = record.Cad2DStatusNote,
            cad2DSubfolder = record.Cad2DSubfolder,
            cad2DSheetPdfCount = record.Cad2DSheetPdfCount,
            cad2DBinderPdf = record.Cad2DBinderPdfRelativePath,
            cad2DTrussDwg = record.Cad2DTrussDwgRelativePath,
            cad2DPortalDwg = record.Cad2DPortalDwgRelativePath,
            cad2DVehicleSelfWeightKg = record.Cad2DVehicleSelfWeightKg,
            cad2DAuditReport = cad2DResult is not null && !string.IsNullOrWhiteSpace(cad2DResult.AuditReportJsonPath)
                ? ToUnixRelativePath(
                    Path.GetDirectoryName(cad2DResult.OutputDirectory.TrimEnd(Path.DirectorySeparatorChar)) ?? string.Empty,
                    cad2DResult.AuditReportJsonPath)
                : string.Empty
        };

    private static void WriteReleaseManifestFile(
        string manifestPath,
        DesignProjectRecord project,
        DesignReleaseRecord record,
        FiveDomainStateRecord state,
        FiveDomainSimulationRecord sim,
        string drawingDocPrefix,
        AutoCad2DExportResult? cad2DResult = null)
    {
        var manifestPayload = new
        {
            schemaVersion = 2,
            engineering_release = false,
            release = record,
            vehicleState = state,
            drawing2DOptions = new
            {
                drawingDocPrefix = string.IsNullOrWhiteSpace(drawingDocPrefix) ? "JC4.2" : drawingDocPrefix.Trim(),
                fixLegacyTyposAndCodes = true,
                recalculateBomMassFromPhysics = true,
                syncParametricDimensionOverrides = true,
                estimatedElectroMechanicalMassKg = 1590.0,
                exportAll14Sheets = true
            },
            simulationSummary = new
            {
                sim.SchemeLabel,
                sim.ExecutedAt,
                sim.MassTotalKg,
                sim.MassVehicleKg,
                sim.Lc1StressMpa,
                sim.Lc1DeflectionMm,
                sim.Lc2StressMpa,
                sim.Lc2DeflectionMm,
                sim.Lc2WindSwayMm,
                sim.Lc4StressMpa,
                sim.Lc5LiveDeflectionMm,
                sim.ModalFrequenciesHz,
                sim.FatigueWorkClass,
                sim.FatigueMinSafetyFactorK3,
                sim.FatigueMinSafetyFactorK4,
                sim.FatigueControllingDomain
            },
            deliverables = BuildDeliverablesPayload(record, cad2DResult),
            solidWorksMassSummary = project.LastSolidWorksMaterialSync is { } swMass && swMass.MatchesState(state)
                ? new
                {
                    synced = true,
                    swMass.SyncedAt,
                    swMass.MaterialSignature,
                    swMass.TotalUniqueParts,
                    swMass.UpdatedPartCount,
                    swMass.TotalActiveInstances,
                    swMass.AssemblyMassKg,
                    swMass.AssemblyVolumeM3,
                    swMass.AssemblySurfaceAreaM2,
                    centerOfMassMm = new[] { swMass.CenterOfMassXMm, swMass.CenterOfMassYMm, swMass.CenterOfMassZMm },
                    zoneBreakdown = swMass.ZoneBreakdown
                }
                : (object)new
                {
                    synced = false,
                    note = "尚未执行 SolidWorks 三维零件材质回写"
                }
        };
        File.WriteAllText(manifestPath, JsonSerializer.Serialize(manifestPayload, JsonOptions), Encoding.UTF8);
    }

    private static void UpdateExistingManifestWithCad2D(
        string manifestPath,
        DesignReleaseRecord record,
        FiveDomainStateRecord state,
        string drawingDocPrefix,
        JsonElement? existingSimJson,
        JsonElement? existingSwJson,
        AutoCad2DExportResult cad2DResult)
    {
        var manifestPayload = new
        {
            schemaVersion = 2,
            engineering_release = false,
            release = record,
            vehicleState = state,
            drawing2DOptions = new
            {
                drawingDocPrefix = string.IsNullOrWhiteSpace(drawingDocPrefix) ? "JC4.2" : drawingDocPrefix.Trim(),
                fixLegacyTyposAndCodes = true,
                recalculateBomMassFromPhysics = true,
                syncParametricDimensionOverrides = true,
                estimatedElectroMechanicalMassKg = 1590.0,
                exportAll14Sheets = true
            },
            simulationSummary = existingSimJson,
            deliverables = BuildDeliverablesPayload(record, cad2DResult),
            solidWorksMassSummary = existingSwJson
        };
        File.WriteAllText(manifestPath, JsonSerializer.Serialize(manifestPayload, JsonOptions), Encoding.UTF8);
    }

    private static string BuildReleaseReceiptMarkdown(
        DesignProjectRecord project,
        DesignReleaseRecord record,
        FiveDomainStateRecord state,
        FiveDomainSimulationRecord sim,
        string folderName,
        AutoCad2DExportResult? cad2DResult)
    {
        var sb = new StringBuilder();
        sb.AppendLine(ResearchScope.Notice);
        sb.AppendLine($"### 🔒 研究方案已归档 · **{project.Name}**（`{project.FrozenVersionTag}`）");
        sb.AppendLine();
        sb.AppendLine($"- **归档文件编号**：`{record.DocNumber}`");
        sb.AppendLine($"- **定型材料配置**：{record.MaterialProfileSummary}");
        sb.AppendLine($"- **定型整车规格**：`{state.CompactSummary}`（实算悬挂总重 **{sim.MassTotalKg:0.0} kg**）");
        sb.AppendLine($"- **已生成交付包目录**：`reports/{folderName}`");
        sb.AppendLine($"  1. **研究版《结构设计计算说明书》**：`{record.WordReportFileName}`");
        sb.AppendLine($"  2. **同源可执行 APDL 命令流**：`{record.ApdlScriptFileName}`");
        sb.AppendLine($"  3. **数字化交付清单（同源快照）**：`release_manifest.json`");

        if (record.IsCad2DExported)
        {
            sb.AppendLine($"  4. **全套 {record.Cad2DSheetPdfCount} 张研究版 2D 图纸与矢量合订本（`{record.DrawingDocPrefix}`）**：`{record.Cad2DBinderPdfRelativePath}` + 2 份生产 DWG（2D 物理重算整车自重 **{record.Cad2DVehicleSelfWeightKg} kg**，母版 SHA-256 零修改）");
        }
        else if (string.Equals(record.Cad2DStatus, "SkippedByUser", StringComparison.OrdinalIgnoreCase))
        {
            sb.AppendLine("  4. **研究版 2D 图纸**：本次定型已按勾选设置跳过同出（后续可随时在右侧「研究归档与 2D 交付台」或点击下方按钮一键独立补打）");
        }
        else if (string.Equals(record.Cad2DStatus, "DegradedNoAutoCad", StringComparison.OrdinalIgnoreCase))
        {
            sb.AppendLine($"  4. **研究版 2D 图纸（无 AutoCAD 环境自动降级）**：未阻塞研究资料归档，已预生成纯 AutoLISP 脚本与物理明细重表至 `{record.Cad2DSubfolder}/`（整车自重 **{record.Cad2DVehicleSelfWeightKg} kg**；环境就绪后可一键补打）");
        }
        else if (cad2DResult is not null && !cad2DResult.Succeeded)
        {
            sb.AppendLine($"  4. **研究版 2D 图纸（待重试补打）**：主交付包已安全生成；2D 出图提示：{record.Cad2DStatusNote}");
        }

        sb.AppendLine();
        sb.Append("本项目的研究设计版本已锁定归档；后续若继续调整尺寸或切换材料，系统会自动回到「探索优化中」草稿态，已发布的定型里程碑包永久留档不被覆盖。");
        return sb.ToString();
    }

    public static string ResolveEffectiveTemplateSha256(
        string? recordedTemplateSha256,
        string? caseDirectory,
        out bool verifiedFromCaseInput)
    {
        verifiedFromCaseInput = false;
        if (!string.IsNullOrWhiteSpace(recordedTemplateSha256))
        {
            return recordedTemplateSha256.Trim();
        }

        if (FiveDomainApdlVerificationService.TryVerifyCaseDirectoryMatchesReviewedTemplate(caseDirectory, out var recovered) &&
            !string.IsNullOrWhiteSpace(recovered))
        {
            verifiedFromCaseInput = true;
            return recovered.Trim();
        }

        return string.Empty;
    }

    public static List<string> CompareParameters(
        FiveDomainStateRecord current,
        FiveDomainStateRecord simulated,
        string? simulatedTemplateSha256 = null,
        string? simulatedCaseDirectory = null,
        string? simulatedFatigueWorkClass = null)
    {
        var diffs = new List<string>();
        static bool Diff(decimal a, decimal b) => Math.Abs(a - b) > 0.01m;

        if (Diff(current.UpperB, simulated.UpperB) || Diff(current.UpperH, simulated.UpperH) || Diff(current.UpperT, simulated.UpperT))
            diffs.Add($"上弦杆({current.UpperB:0.#}×{current.UpperH:0.#}×{current.UpperT:0.#}≠{simulated.UpperB:0.#}×{simulated.UpperH:0.#}×{simulated.UpperT:0.#})");
        if (Diff(current.LowerB, simulated.LowerB) || Diff(current.LowerH, simulated.LowerH) || Diff(current.LowerT, simulated.LowerT))
            diffs.Add($"下弦杆({current.LowerB:0.#}×{current.LowerH:0.#}×{current.LowerT:0.#}≠{simulated.LowerB:0.#}×{simulated.LowerH:0.#}×{simulated.LowerT:0.#})");
        if (Diff(current.Col70T, simulated.Col70T)) diffs.Add($"端柱壁厚({current.Col70T:0.#}≠{simulated.Col70T:0.#})");
        if (Diff(current.WebT, simulated.WebT)) diffs.Add($"腹杆壁厚({current.WebT:0.#}≠{simulated.WebT:0.#})");
        if (Diff(current.TowerT, simulated.TowerT)) diffs.Add($"端塔壁厚({current.TowerT:0.#}≠{simulated.TowerT:0.#})");
        if (Diff(current.PlateMidT, simulated.PlateMidT) || Diff(current.PlateIncT, simulated.PlateIncT) || Diff(current.EffectivePlateKickT, simulated.EffectivePlateKickT))
            diffs.Add($"走道板厚({current.PlateMidT:0.#}/{current.PlateIncT:0.#}/{current.EffectivePlateKickT:0.#}≠{simulated.PlateMidT:0.#}/{simulated.PlateIncT:0.#}/{simulated.EffectivePlateKickT:0.#})");
        if (Diff(current.PortalTf, simulated.PortalTf) || Diff(current.PortalTw, simulated.PortalTw))
            diffs.Add($"门架H150({current.PortalTf:0.#}/{current.PortalTw:0.#}≠{simulated.PortalTf:0.#}/{simulated.PortalTw:0.#})");
        if (Diff(current.GuardrailB > 0m ? current.GuardrailB : 30m, simulated.GuardrailB > 0m ? simulated.GuardrailB : 30m) || Diff(current.GuardrailT, simulated.GuardrailT))
            diffs.Add($"护栏({current.GuardrailB:0.#}×{current.GuardrailT:0.#}≠{simulated.GuardrailB:0.#}×{simulated.GuardrailT:0.#})");
        if (Diff(current.FlangeT, simulated.FlangeT)) diffs.Add($"法兰板厚({current.FlangeT:0.#}≠{simulated.FlangeT:0.#})");
        if (Math.Abs(current.RatedLiveLoadKg - simulated.RatedLiveLoadKg) > 1.0)
            diffs.Add($"额定活载({current.RatedLiveLoadKg:0}≠{simulated.RatedLiveLoadKg:0} kg)");

        // Working wind pressure (Pa), local standing footpad load (N), corrosion environment, fatigue work class,
        // and APDL template version aligned with canonical engineering provenance rules!
        var curWind = current.WindPressurePa <= 0.0 ? 125.0 : current.WindPressurePa;
        var simWind = simulated.WindPressurePa <= 0.0 ? 125.0 : simulated.WindPressurePa;
        if (Math.Abs(curWind - simWind) > 0.5)
            diffs.Add($"工作风压({curWind:0}≠{simWind:0} Pa)");

        var curStand = current.StandingLoadN <= 100.0 ? 3500.0 : current.StandingLoadN;
        var simStand = simulated.StandingLoadN <= 100.0 ? 3500.0 : simulated.StandingLoadN;
        if (Math.Abs(curStand - simStand) > 10.0)
            diffs.Add($"局部踩踏荷载({curStand / 1000.0:0.#}≠{simStand / 1000.0:0.#} kN)");

        var curCorr = current.CorrosionLevelEnum;
        var simCorr = simulated.CorrosionLevelEnum;
        if (curCorr != simCorr)
            diffs.Add($"腐蚀等级({curCorr}≠{simCorr})");

        var curFat = FatigueAndModalEvaluationService.NormalizeWorkClass(current.FatigueWorkClass);
        var simFat = FatigueAndModalEvaluationService.NormalizeWorkClass(
            !string.IsNullOrWhiteSpace(simulatedFatigueWorkClass) ? simulatedFatigueWorkClass : simulated.FatigueWorkClass);
        if (!string.Equals(curFat, simFat, StringComparison.OrdinalIgnoreCase))
            diffs.Add($"疲劳工作级别({curFat}≠{simFat})");

        if (!string.Equals(
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(current.TrussMaterialCode),
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(simulated.TrussMaterialCode),
                StringComparison.OrdinalIgnoreCase))
            diffs.Add($"主桁架材料({current.TrussMaterialCode}≠{simulated.TrussMaterialCode})");
        if (!string.Equals(
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(current.PortalMaterialCode),
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(simulated.PortalMaterialCode),
                StringComparison.OrdinalIgnoreCase))
            diffs.Add($"门架材料({current.PortalMaterialCode}≠{simulated.PortalMaterialCode})");
        if (!string.Equals(
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(current.GuardrailMaterialCode),
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(simulated.GuardrailMaterialCode),
                StringComparison.OrdinalIgnoreCase))
            diffs.Add($"护栏材料({current.GuardrailMaterialCode}≠{simulated.GuardrailMaterialCode})");
        if (!string.Equals(
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(current.EffectivePlateMaterialCode),
                VehicleMaterialCatalogService.NormalizeMaterialCodeAlias(simulated.EffectivePlateMaterialCode),
                StringComparison.OrdinalIgnoreCase) ||
            Math.Abs(current.PlateMatRatio - simulated.PlateMatRatio) > 0.05)
            diffs.Add($"走道板材料({current.EffectivePlateMaterialCode}≠{simulated.EffectivePlateMaterialCode})");

        var currentTpl = FiveDomainApdlVerificationService.ReviewedTemplateSha256;
        var simTpl = ResolveEffectiveTemplateSha256(simulatedTemplateSha256, simulatedCaseDirectory, out _);
        if (string.IsNullOrWhiteSpace(simTpl))
        {
            diffs.Add("APDL模板版本(历史记录缺少模板哈希，来源待核验)");
        }
        else if (!string.Equals(simTpl, currentTpl, StringComparison.OrdinalIgnoreCase))
        {
            diffs.Add($"APDL模板版本({simTpl[..Math.Min(8, simTpl.Length)]}≠{currentTpl[..Math.Min(8, currentTpl.Length)]})");
        }

        // Fail-closed fingerprint cross-check so no canonical condition drift can ever slip through
        if (diffs.Count == 0)
        {
            var fpCur = EngineeringDatabaseService.ComputeParameterFingerprint(current.ToParameterTarget(), curCorr, currentTpl);
            var fpSim = EngineeringDatabaseService.ComputeParameterFingerprint(simulated.ToParameterTarget(), simCorr, simTpl);
            if (!string.Equals(fpCur, fpSim, StringComparison.OrdinalIgnoreCase))
            {
                diffs.Add($"参数指纹不一致({fpCur[..8]}≠{fpSim[..8]})");
            }
        }

        return diffs;
    }
}
