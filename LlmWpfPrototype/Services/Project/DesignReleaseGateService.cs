using System.IO;
using System.Text;
using System.Text.Json;
using LlmWpfPrototype.Models;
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
    public string ToMarkdownSummary(DesignProjectRecord project)
    {
        var sb = new StringBuilder();
        var icon = CanRelease ? (HasWarnings ? "⚠️" : "✅") : "🛑";
        sb.AppendLine($"### {icon} 定型发布前一致性与合规闸门检查 · {project.Name}（{project.VersionTag}）");
        sb.AppendLine();
        foreach (var c in Checks)
        {
            var mark = c.Passed ? "✅" : (c.IsHardBlock ? "❌ [硬拦截]" : "⚠️ [提醒]");
            sb.AppendLine($"- **{c.GateName}**：{mark} {c.Detail}");
        }

        if (!CanRelease)
        {
            sb.AppendLine();
            sb.Append("由于存在上述硬拦截项，系统已暂缓生成正式送审计算说明书与交付包，防止把旧仿真结果误配到新改模参数上。请先点击下方按钮补跑一次四维全套实算或修正红线后再定型发布。");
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
    string? ManifestPath = null);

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

        return text.Contains("定型发布", StringComparison.Ordinal) ||
               text.Contains("确认定型", StringComparison.Ordinal) ||
               text.Contains("最终定型", StringComparison.Ordinal) ||
               text.Contains("发布交付包", StringComparison.Ordinal) ||
               text.Contains("生成交付包", StringComparison.Ordinal) ||
               text.Contains("定型并生成说明书", StringComparison.Ordinal) ||
               text.Contains("定型生成计算书", StringComparison.Ordinal) ||
               (text.Contains("定型", StringComparison.Ordinal) &&
                (text.Contains("计算书", StringComparison.Ordinal) || text.Contains("说明书", StringComparison.Ordinal) || text.Contains("发布", StringComparison.Ordinal)));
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
                Detail: "本项目尚未执行针对当前方案的本机 ANSYS 实算复核，请先运行一次「四维全套实算」后再定型发布。"));
        }
        else
        {
            mismatches = CompareParameters(state, latestSim.Parameters);
            var parityOk = mismatches.Count == 0;
            checks.Add(new ReleaseGateCheckItem(
                GateName: "闸门 2 · 三维模型与本机 ANSYS 实算同源一致性",
                Passed: parityOk,
                IsHardBlock: true,
                Detail: parityOk
                    ? $"当前模型参数与材料（{project.VersionTag}）和最近一次 ANSYS 实算（{latestSim.ExecutedAt:MM-dd HH:mm}，{latestSim.SchemeLabel}）100% 同源一致。"
                    : $"检测到改模或换材后尚未重跑 ANSYS（不一致项：{string.Join("、", mismatches)}），禁止将旧仿真结果写入新版送审计算书。"));
        }

        // Gate 3: 4D Compliance Audit (Static + Modal + Fatigue)
        if (latestSim is not null)
        {
            var staticOk = latestSim.CompliancePassed;
            checks.Add(new ReleaseGateCheckItem(
                GateName: "闸门 3 · 静力强度、刚度与规范红线校核",
                Passed: staticOk,
                IsHardBlock: true,
                Detail: staticOk
                    ? $"通过（LC1 {latestSim.Lc1StressMpa:0.0} MPa / {latestSim.Lc1DeflectionMm:0.00} mm，LC2 {latestSim.Lc2StressMpa:0.0} MPa / {latestSim.Lc2DeflectionMm:0.00} mm，LC5 {latestSim.Lc5LiveDeflectionMm:0.00} mm）。"
                    : $"未通过：{latestSim.ComplianceVerdict}，请先修正超限项。"));

            var hasModal = latestSim.ModalFrequenciesHz is { Length: > 0 };
            var hasFatigue = latestSim.FatigueMinSafetyFactorK3 > 0;
            var fatigueOk = !hasFatigue || latestSim.FatiguePassedK3;
            checks.Add(new ReleaseGateCheckItem(
                GateName: "闸门 4 · 模态动力学与双国标疲劳完备性",
                Passed: hasModal && hasFatigue && fatigueOk,
                IsHardBlock: hasFatigue && !fatigueOk,
                Detail: !fatigueOk
                    ? $"疲劳 K3 安全系数不足（nf={latestSim.FatigueMinSafetyFactorK3:0.00} < 1.0），禁止直接定型。"
                    : (hasModal && hasFatigue)
                        ? $"四维全项齐全（前 {latestSim.ModalFrequenciesHz.Length} 阶模态基频 f1={latestSim.ModalFrequenciesHz[0]:0.000} Hz；{latestSim.FatigueWorkClass} 级疲劳 K3 nf={latestSim.FatigueMinSafetyFactorK3:0.00} / K4 nf={latestSim.FatigueMinSafetyFactorK4:0.00}）。"
                        : "当前仅完成静力/疲劳或缺少 12 阶预应力模态数据；建议补跑一次「四维全套实算」让计算书 4.3/4.4 章节及 6 张云图全满配（当前仍可放行发布）。"));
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
        var safeProj = string.Concat(project.Name.Select(ch => Path.GetInvalidFileNameChars().Contains(ch) ? '_' : ch));
        var folderName = $"Release_{safeProj}_{project.VersionTag}_{releaseTag}_{now:yyyyMMdd_HHmm}";
        var releaseDir = Path.Combine(reportsRootDirectory, folderName);
        Directory.CreateDirectory(releaseDir);

        // Stamp frozen milestone metadata BEFORE generating the formal .docx so cover page & headers reflect "正式定型受控版 · V*-R*"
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
            // 1. Export Formal Multi-Material Enterprise Calculation Book (.docx)
            docxPath = DesignReportWordExporter.Export(project, conversations, releaseDir);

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

        var docPrefix = string.IsNullOrWhiteSpace(project.ReleaseDocPrefix) ? "JC-GD-NG" : project.ReleaseDocPrefix;
        var docNumber = $"{docPrefix}-JS-{now:yyyyMM}-{project.VersionTag}-{releaseTag}";
        var state = project.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var record = new DesignReleaseRecord
        {
            ReleaseTag = releaseTag,
            VersionTag = project.VersionTag,
            ReleasedAt = now,
            CompanyName = project.ReleaseCompanyName,
            BridgeProjectName = project.ReleaseBridgeProjectName,
            DocNumber = docNumber,
            ReleaseFolderName = folderName,
            WordReportFileName = Path.GetFileName(docxPath),
            ApdlScriptFileName = Path.GetFileName(apdlPath),
            MaterialProfileSummary = VehicleMaterialCatalogService.FormatMaterialProfileCompact(state),
            ParameterSummary = state.CompactSummary,
            MassTotalKg = sim.MassTotalKg,
            AllFourDimensionsVerified = hasModal && sim.FatigueMinSafetyFactorK3 > 0 && sim.CompliancePassed && sim.FatiguePassedK3,
            ReleaseNotes = releaseNotes ?? (readiness.HasWarnings ? "带非阻塞提醒定型发布" : "四维校核全项达标定型发布")
        };

        // 3. Write machine-readable release_manifest.json (Phase 2 AutoCAD 2D DWG/PDF & Phase 3 DXF/BOM consume this!)
        var manifestPath = Path.Combine(releaseDir, "release_manifest.json");
        var manifestPayload = new
        {
            schemaVersion = 1,
            release = record,
            vehicleState = state,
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
            deliverables = new
            {
                wordCalculationBook = Path.GetFileName(docxPath),
                runnableApdlScript = Path.GetFileName(apdlPath),
                cad2DStatus = "Phase 2 预留接口：将自动读取本清单驱动母版 DWG 导出 10 张生产图与 PDF"
            },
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

        // 4. Append milestone to ReleaseHistory
        project.ReleaseHistory ??= [];
        project.ReleaseHistory.Add(record);
        project.UpdatedAt = now;

        var sb = new StringBuilder();
        sb.AppendLine($"### 🔒 方案已正式定型发布 · **{project.Name}**（`{project.FrozenVersionTag}`）");
        sb.AppendLine();
        sb.AppendLine($"- **发布文件编号**：`{docNumber}`");
        sb.AppendLine($"- **定型材料配置**：{record.MaterialProfileSummary}");
        sb.AppendLine($"- **定型整车规格**：`{state.CompactSummary}`（实算悬挂总重 **{sim.MassTotalKg:0.0} kg**）");
        sb.AppendLine($"- **已生成交付包目录**：`reports/{folderName}`");
        sb.AppendLine($"  1. **企业送审版《结构设计计算说明书》**：`{record.WordReportFileName}`");
        sb.AppendLine($"  2. **同源可执行 APDL 命令流**：`{record.ApdlScriptFileName}`");
        sb.AppendLine($"  3. **数字化交付清单（供后续 2D 图纸/下料引擎直读）**：`release_manifest.json`");
        sb.AppendLine();
        sb.Append("本项目当前已锁定为 **已定型发布** 状态；后续若继续调整尺寸或切换材料，系统会自动回到「探索优化中」草稿态，已发布的定型里程碑包永久留档不被覆盖。");

        return new DesignReleaseExecutionResult(
            Succeeded: true,
            Message: sb.ToString(),
            Readiness: readiness,
            ReleaseRecord: record,
            ReleaseDirectory: releaseDir,
            WordReportPath: docxPath,
            ApdlScriptPath: apdlPath,
            ManifestPath: manifestPath);
    }

    public static List<string> CompareParameters(FiveDomainStateRecord current, FiveDomainStateRecord simulated)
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
        if (Diff(current.PlateMidT, simulated.PlateMidT) || Diff(current.PlateIncT, simulated.PlateIncT))
            diffs.Add($"走道板厚({current.PlateMidT:0.#}≠{simulated.PlateMidT:0.#})");
        if (Diff(current.PortalTf, simulated.PortalTf) || Diff(current.PortalTw, simulated.PortalTw))
            diffs.Add($"门架H150({current.PortalTf:0.#}/{current.PortalTw:0.#}≠{simulated.PortalTf:0.#}/{simulated.PortalTw:0.#})");
        if (Diff(current.GuardrailT, simulated.GuardrailT)) diffs.Add($"护栏壁厚({current.GuardrailT:0.#}≠{simulated.GuardrailT:0.#})");
        if (Diff(current.FlangeT, simulated.FlangeT)) diffs.Add($"法兰板厚({current.FlangeT:0.#}≠{simulated.FlangeT:0.#})");
        if (Math.Abs(current.RatedLiveLoadKg - simulated.RatedLiveLoadKg) > 1.0)
            diffs.Add($"额定活载({current.RatedLiveLoadKg:0}≠{simulated.RatedLiveLoadKg:0} kg)");
        if (!string.Equals(current.TrussMaterialCode, simulated.TrussMaterialCode, StringComparison.OrdinalIgnoreCase))
            diffs.Add($"主桁架材料({current.TrussMaterialCode}≠{simulated.TrussMaterialCode})");
        if (!string.Equals(current.PortalMaterialCode, simulated.PortalMaterialCode, StringComparison.OrdinalIgnoreCase))
            diffs.Add($"门架材料({current.PortalMaterialCode}≠{simulated.PortalMaterialCode})");
        if (!string.Equals(current.GuardrailMaterialCode, simulated.GuardrailMaterialCode, StringComparison.OrdinalIgnoreCase))
            diffs.Add($"护栏材料({current.GuardrailMaterialCode}≠{simulated.GuardrailMaterialCode})");
        if (!string.Equals(current.EffectivePlateMaterialCode, simulated.EffectivePlateMaterialCode, StringComparison.OrdinalIgnoreCase) ||
            Math.Abs(current.PlateMatRatio - simulated.PlateMatRatio) > 0.05)
            diffs.Add($"走道板材料({current.EffectivePlateMaterialCode}≠{simulated.EffectivePlateMaterialCode})");

        return diffs;
    }
}
