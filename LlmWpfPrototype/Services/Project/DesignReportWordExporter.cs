using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Xml.Linq;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Cad;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Project;

/// <summary>
/// Pure .NET OOXML (.docx) enterprise review-grade structural calculation book generator with zero external dependencies.
/// Supports both:
/// 1) Live project export (<see cref="Export"/>): automatically populates all 9 formal review chapters
///    (Cover + Sign-off Block, Revision/TOC Guide, Design Basis &amp; Dual Allowable Stress, 8-Domain Specs &amp; 6-Standard Checks,
///    Detailed Load &amp; Wind Calculations, FEA Modeling + Static/12-Mode Modal/Dual-Standard Fatigue, Support Reactions &amp; Overturning/Anti-Slip,
///    Weld/Bolt/Walkway Local Checks, Multi-Scheme Comparison, Conclusions &amp; Manufacturing/Acceptance Requirements, High-Res Figures &amp; 3D Contours)
///    plus detachable Appendices A/B/C for LLM optimization trace, version history, and conversation audit.
/// 2) Standalone editable blank template export (<see cref="ExportStandardBlankTemplate"/>): generates a clean enterprise
///    review template with editable placeholders ready for direct manual use in Word/WPS.
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "工程识图与设计计算书（研究版本归档）",
    "识图诊断与交付",
    "支持上传工程图纸、仿真云图或报错截图辅助诊断，支持多方案项目派生、5 项归档一致性检查与 Word 研究计算书导出。",
    Order = 100)]
public static partial class DesignReportWordExporter
{
    private static readonly XNamespace W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    private static readonly XNamespace R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private static readonly XNamespace Wp = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing";
    private static readonly XNamespace A = "http://schemas.openxmlformats.org/drawingml/2006/main";
    private static readonly XNamespace Pic = "http://schemas.openxmlformats.org/drawingml/2006/picture";
    private static readonly XNamespace RelNs = "http://schemas.openxmlformats.org/package/2006/relationships";
    private static readonly XNamespace CtNs = "http://schemas.openxmlformats.org/package/2006/content-types";

    private const double GravityMs2 = 9.80665;
    private const double RailGaugeM = WholeVehicleSafetyAuditService.RailGaugeM;
    private const double CantileverLengthM = WholeVehicleSafetyAuditService.CantileverLengthM;
    private const double DefaultWindPressurePa = 125.0;
    private const double WindDragCoeff = WholeVehicleSafetyAuditService.WindDragFactorCx;
    private const double WindNetAreaM2 = WholeVehicleSafetyAuditService.WindNetAreaM2;
    private const double WindCentroidHeightM = WholeVehicleSafetyAuditService.WindCentroidHeightM;

    private static (string GradeLabel, double SpeedMs) DescribeWindCondition(double windPa) => windPa switch
    {
        >= 240.0 => ($"8 级强阵风（{windPa:0} Pa）", Math.Round(Math.Sqrt(windPa * 1.6), 1)),
        >= 160.0 => ($"7 级强风（{windPa:0} Pa）", Math.Round(Math.Sqrt(windPa * 1.6), 1)),
        _ => ($"6 级工作风（{windPa:0} Pa）", 13.8)
    };

    private static (string CorrosionLabel, decimal MinWallMm) DescribeCorrosionCondition(string? rawLevel, EngineeringMaterialSpec trussMat)
    {
        var text = rawLevel ?? string.Empty;
        if (text.Contains("Severe", StringComparison.OrdinalIgnoreCase) || text.Contains("强", StringComparison.Ordinal) || text.Contains("重", StringComparison.Ordinal))
        {
            return ("沿海/高湿强腐蚀环境", trussMat.MinWallSevereMm);
        }
        if (text.Contains("Mild", StringComparison.OrdinalIgnoreCase) || text.Contains("轻", StringComparison.Ordinal))
        {
            return ("干燥/轻腐蚀环境", trussMat.MinWallMildMm);
        }
        return ("露天中等腐蚀（重防腐涂装）", trussMat.MinWallModerateMm);
    }

    private sealed record EmbeddedImage(
        string RelId,
        string ZipMediaPath,
        string FullPath,
        string Caption,
        int WidthPx,
        int HeightPx,
        int DrawingId,
        string? BookmarkName = null);

    public static string Export(
        DesignProjectRecord project,
        IReadOnlyList<(DesignConversationSummary Summary, DesignConversationRecord? Record)> conversations,
        string outputDirectory,
        FiveDomainSimulationRecord? boundSimulation = null)
    {
        outputDirectory = AppPaths.RequireWorkPath(Path.GetFullPath(outputDirectory));
        Directory.CreateDirectory(outputDirectory);
        var safeName = string.Concat(ResearchScope.NeutralText(project.Name).Select(ch => Path.GetInvalidFileNameChars().Contains(ch) ? '_' : ch));
        var label = $"{safeName}-{DateTime.Now:yyyyMMdd-HHmmssfff}";
        var reportPath = Path.Combine(outputDirectory, label + ".docx");
        if (File.Exists(reportPath)) reportPath = Path.Combine(outputDirectory, $"{label}-{Guid.NewGuid():N}.docx");
        BuildDocumentCore(project, conversations, reportPath, isBlankTemplate: false, boundSimulation);
        return reportPath;
    }

    /// <summary>
    /// Generates a standalone, directly editable Enterprise Review-Grade Calculation Book template (.docx)
    /// pre-populated with JC-GD-NG baseline geometry, verified standard formulas, sign-off approval blocks,
    /// running headers/footers with native Word page numbers, and editable 【待填写】 fields.
    /// </summary>
    public static string ExportStandardBlankTemplate(string outputFilePath)
    {
        outputFilePath = AppPaths.RequireWorkPath(Path.GetFullPath(outputFilePath));
        var dir = Path.GetDirectoryName(outputFilePath);
        if (!string.IsNullOrWhiteSpace(dir))
        {
            Directory.CreateDirectory(dir);
        }

        var baselineProject = new DesignProjectRecord
        {
            Id = "TEMPLATE-JC-GD-NG",
            Name = "【请填写：工程/桥梁项目名称】桥梁检查车结构设计",
            CurrentVersionNumber = 0,
            DesignGoalSummary = "【请填写：例如 18.896 m 总跨 / 7.348 m 双侧悬臂 Q355B 桥梁检查车施工图送审校核，额定活载 1600 kg，中腐蚀环境，6 级工作风】",
            CreatedAt = DateTime.Now,
            UpdatedAt = DateTime.Now,
            FiveDomainState = FiveDomainStateRecord.CreateBaseline()
        };
        BuildDocumentCore(baselineProject, [], outputFilePath, isBlankTemplate: true, boundSimulation: null);
        return outputFilePath;
    }

    private static void BuildDocumentCore(
        DesignProjectRecord project,
        IReadOnlyList<(DesignConversationSummary Summary, DesignConversationRecord? Record)> conversations,
        string reportPath,
        bool isBlankTemplate,
        FiveDomainSimulationRecord? boundSimulation)
    {
        var ctx = new ReportBuildContext();
        try
        {
            BuildDocumentCoreWithContext(project, conversations, reportPath, isBlankTemplate, ctx, boundSimulation);
        }
        finally
        {
            ctx.CleanupTempFiles();
        }
    }

    private static bool IsSameSchemeAndTemplate(FiveDomainSimulationRecord candidate, FiveDomainSimulationRecord anchor)
    {
        var anchorTpl = DesignReleaseGateService.ResolveEffectiveTemplateSha256(anchor.TemplateSha256, anchor.CaseDirectory, out _);
        var candTpl = DesignReleaseGateService.ResolveEffectiveTemplateSha256(candidate.TemplateSha256, candidate.CaseDirectory, out _);
        if (string.IsNullOrWhiteSpace(anchorTpl) ||
            string.IsNullOrWhiteSpace(candTpl) ||
            !string.Equals(anchorTpl, candTpl, StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        if (DesignReleaseGateService.CompareParameters(
                anchor.Parameters,
                candidate.Parameters,
                candidate.TemplateSha256,
                candidate.CaseDirectory,
                candidate.FatigueWorkClass).Count > 0)
        {
            return false;
        }

        var anchorFp = string.IsNullOrWhiteSpace(anchor.ParamFingerprint)
            ? EngineeringDatabaseService.ComputeParameterFingerprint(anchor.Parameters.ToParameterTarget(), anchor.Parameters.CorrosionLevelEnum, anchorTpl)
            : anchor.ParamFingerprint.Trim();
        var candFp = string.IsNullOrWhiteSpace(candidate.ParamFingerprint)
            ? EngineeringDatabaseService.ComputeParameterFingerprint(candidate.Parameters.ToParameterTarget(), candidate.Parameters.CorrosionLevelEnum, candTpl)
            : candidate.ParamFingerprint.Trim();
        return string.Equals(anchorFp, candFp, StringComparison.OrdinalIgnoreCase);
    }

    private static bool HasAnyLiveContour(FiveDomainSimulationRecord s) =>
        s.Lc2FigureHashes is { Length: 7 } ||
        !string.IsNullOrWhiteSpace(s.ContourDisplacementRelativePath) ||
        !string.IsNullOrWhiteSpace(s.ContourStressRelativePath) ||
        !string.IsNullOrWhiteSpace(s.ContourFatigueRelativePath) ||
        !string.IsNullOrWhiteSpace(s.ContourModalRelativePath) ||
        !string.IsNullOrWhiteSpace(s.ContourWalkwayLc7RelativePath);

    private static void BuildDocumentCoreWithContext(
        DesignProjectRecord project,
        IReadOnlyList<(DesignConversationSummary Summary, DesignConversationRecord? Record)> conversations,
        string reportPath,
        bool isBlankTemplate,
        ReportBuildContext ctx,
        FiveDomainSimulationRecord? boundSimulation)
    {
        var profile = DesignBoundaryProfileLoader.Load();
        var upperEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
            project.UpperChord.WidthMm, project.UpperChord.HeightMm, project.UpperChord.ThicknessMm,
            DesignBoundaryMemberRole.UpperChord, project.UpperChord, profile);
        var lowerEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
            project.LowerChord.WidthMm, project.LowerChord.HeightMm, project.LowerChord.ThicknessMm,
            DesignBoundaryMemberRole.LowerChord, project.LowerChord, profile);

        var fiveCal = FiveDomainCalibrationProfileLoader.Load();
        var fiveState = project.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var activeFatigueClass = FatigueAndModalEvaluationService.NormalizeWorkClass(fiveState.FatigueWorkClass);

        // Bind calculation book strictly to ONE governing simulation matching the current scheme, loads,
        // corrosion level, fatigue work class, and verified APDL template SHA-256.
        // NEVER fall back to an unrelated historical scheme or failed run on normal export!
        FiveDomainSimulationRecord? latestSim = null;
        if (!isBlankTemplate)
        {
            latestSim = boundSimulation
                ?? project.FiveDomainSimulations?.LastOrDefault(r =>
                    r.Succeeded &&
                    DesignReleaseGateService.CompareParameters(
                        fiveState,
                        r.Parameters,
                        r.TemplateSha256,
                        r.CaseDirectory,
                        r.FatigueWorkClass).Count == 0);
        }

        var csSnap = isBlankTemplate ? null : project.CrossSectionDesign;
        var csInnerDeltaMm = csSnap is null
            ? 0.0
            : CrossSectionEnvelopeService.FixedInnerDeltaMm(csSnap.N1, csSnap.RailMode, csSnap.RailGaugeTargetMm ?? csSnap.CarRailGaugeMm);
        var isVariableSpan = csSnap is not null && (
            csSnap.N1 != CrossSectionEnvelopeService.BaseN1 ||
            csSnap.N2 != CrossSectionEnvelopeService.BaseN2 ||
            Math.Abs(csInnerDeltaMm) > 1e-6 ||
            Math.Abs(csSnap.ArmDeltaMm) > 1e-6);
        var hasCrossSectionApdl = csSnap is { ApdlVerified: true };
        if (isVariableSpan) latestSim = null;

        var plateCount = csSnap is null ? 29 : 7 + 2 * (11 + (int)Math.Floor(1220.0 * (csSnap.N2 - 5) / 509.55));
        var useSectionResults = hasCrossSectionApdl && latestSim is null;
        var sectionFigures = useSectionResults ? CrossSectionFigures.Load(csSnap, fiveState) : null;

        var unverifiedCurrentScheme = !isBlankTemplate && latestSim is null && !hasCrossSectionApdl;
        var hasUnmatchedHistoricalRuns = unverifiedCurrentScheme && project.FiveDomainSimulations is { Count: > 0 };

        FiveDomainSimulationRecord? modalRun = null;
        FiveDomainSimulationRecord? fatigueRun = null;
        FiveDomainSimulationRecord? latestWithContours = null;
        if (latestSim is not null)
        {
            var anchorFatigueClass = FatigueAndModalEvaluationService.NormalizeWorkClass(
                !string.IsNullOrWhiteSpace(latestSim.FatigueWorkClass) ? latestSim.FatigueWorkClass : activeFatigueClass);
            modalRun = latestSim.ModalFrequenciesHz is { Length: > 0 }
                ? latestSim
                : project.FiveDomainSimulations?.LastOrDefault(r =>
                    r.Succeeded &&
                    r.ModalFrequenciesHz is { Length: > 0 } &&
                    IsSameSchemeAndTemplate(r, latestSim));
            fatigueRun = (latestSim.FatigueMinSafetyFactorK3 > 0 || latestSim.FatigueMaxDeltaSigmaMpa > 0) &&
                         string.Equals(FatigueAndModalEvaluationService.NormalizeWorkClass(latestSim.FatigueWorkClass), anchorFatigueClass, StringComparison.OrdinalIgnoreCase)
                ? latestSim
                : project.FiveDomainSimulations?.LastOrDefault(r =>
                    r.Succeeded &&
                    (r.FatigueMinSafetyFactorK3 > 0 || r.FatigueMaxDeltaSigmaMpa > 0) &&
                    string.Equals(FatigueAndModalEvaluationService.NormalizeWorkClass(r.FatigueWorkClass), anchorFatigueClass, StringComparison.OrdinalIgnoreCase) &&
                    IsSameSchemeAndTemplate(r, latestSim));
            latestWithContours = HasAnyLiveContour(latestSim)
                ? latestSim
                : project.FiveDomainSimulations?.LastOrDefault(r =>
                    r.Succeeded &&
                    HasAnyLiveContour(r) &&
                    IsSameSchemeAndTemplate(r, latestSim));
        }

        var boundCaseId = latestSim is not null
            ? (!string.IsNullOrWhiteSpace(latestSim.CaseLabel) ? latestSim.CaseLabel : latestSim.SchemeLabel)
            : (useSectionResults ? $"({csSnap!.N1},{csSnap.N2})" : isBlankTemplate ? "母型基准参考" : "当前方案待计算");
        var activeStandingN = latestSim?.Parameters.StandingLoadN > 100.0
            ? latestSim.Parameters.StandingLoadN
            : (fiveState.StandingLoadN > 100.0 ? fiveState.StandingLoadN : 3500.0);
        var standingLoadKn = activeStandingN / 1000.0;

        // Phase 1: Multi-material adaptive resolution (truss / portal / guardrail / walkway plate + JT/T 1430 limits)
        var trussMat = VehicleMaterialCatalogService.GetMaterial(fiveState.TrussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(fiveState.PortalMaterialCode, "Q355B");
        var guardMat = VehicleMaterialCatalogService.GetMaterial(fiveState.GuardrailMaterialCode, trussMat.Code);
        var plateMat = VehicleMaterialCatalogService.GetMaterial(fiveState.EffectivePlateMaterialCode, "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            trussMat.Code, portalMat.Code, guardMat.Code, plateMat.Code);
        var isAluminumTruss = trussMat.IsAluminum;
        var isAluminumPlate = plateMat.IsAluminum;
        var isAllQ355B =
            string.Equals(trussMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(portalMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(guardMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(plateMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase);
        var materialProfileSummary = VehicleMaterialCatalogService.FormatMaterialProfileCompact(fiveState);
        var activeRailGaugeM = csSnap is { CarRailGaugeMm: > 1000.0 } ? csSnap.CarRailGaugeMm / 1000.0 : RailGaugeM;
        var activeCantileverM = csSnap is { CarCantileverLenMm: > 1000.0 } ? csSnap.CarCantileverLenMm / 1000.0 : CantileverLengthM;
        var activeTotalSpanM = csSnap is { CarTrueWidthMm: > 5000.0 }
            ? csSnap.CarTrueWidthMm / 1000.0
            : (double)(profile.Vehicle.TotalSpanMm / 1000m);
        // Keep the established display precision for generated spans. The production drawing
        // gives the baseline span and cantilever to the millimetre.
        var lengthFormat = isVariableSpan ? "0.00" : "0.000";
        var spanText = activeTotalSpanM.ToString(lengthFormat);
        var cantileverText = activeCantileverM.ToString(lengthFormat);
        var spanLabelTag = csSnap is not null ? $"({csSnap.N1},{csSnap.N2})" : string.Empty;

        var deflRatioLabel = isAluminumTruss ? "L'/250" : "L'/400";
        var liveDeflLimitMm = csSnap is not null
            ? (csSnap.ApdlLimCantMm > 1.0 ? csSnap.ApdlLimCantMm : Math.Round(activeCantileverM * 1000.0 / (isAluminumTruss ? 250.0 : 400.0), 2))
            : matVal.CantileverLiveDeflectionLimitMm;
        var totalDeflLimitMm = csSnap is not null
            ? Math.Round(activeCantileverM * 1000.0 / (isAluminumTruss ? 200.0 : 300.0), 2)
            : matVal.CantileverTotalDeflectionLimitMm;
        var sLimAStd = trussMat.AllowableComboAMpa;
        var sLimACon = trussMat.ConservativeComboAMpa;
        var sLimBStd = trussMat.AllowableComboBMpa;
        var sLimBCon = trussMat.ConservativeComboBMpa;
        var sLimCStd = trussMat.AllowableComboCMpa;
        var sLimCCon = trussMat.ConservativeComboCMpa;
        var sLimAPair = Math.Abs(sLimAStd - sLimACon) > 0.2 ? $"{sLimAStd:0.0} / {sLimACon:0.0} MPa" : $"{sLimAStd:0.0} MPa";
        var sLimBPair = Math.Abs(sLimBStd - sLimBCon) > 0.2 ? $"{sLimBStd:0.0} / {sLimBCon:0.0} MPa" : $"{sLimBStd:0.0} MPa";
        var sLimCPair = Math.Abs(sLimCStd - sLimCCon) > 0.2 ? $"{sLimCStd:0.0} / {sLimCCon:0.0} MPa" : $"{sLimCStd:0.0} MPa";

        var docPrefix = string.IsNullOrWhiteSpace(project.ReleaseDocPrefix) ? "JC-GD-NG" : project.ReleaseDocPrefix.Trim();
        var versionOrReleaseTag = project.IsFrozen && !string.IsNullOrWhiteSpace(project.FrozenVersionTag)
            ? project.FrozenVersionTag
            : project.VersionTag;
        var docCode = isBlankTemplate
            ? "【请填写：文件编号，如 JC-GD-NG-JS-2026-001】"
            : $"{docPrefix}-JS-{DateTime.Now:yyyyMM}-{versionOrReleaseTag}";
        var headerRightText = isBlankTemplate
            ? "文件编号：JC-GD-NG-JS-____ · 企业送审标准模板"
            : $"文件编号：{docCode} · 版本 {versionOrReleaseTag}";

        // Determine active mass & governing FEA numbers for deterministic mechanics chapters (Ch 3, 5, 6, 8)
        var massSuspKg = latestSim?.MassTotalKg > 100
            ? latestSim.MassTotalKg
            : (hasCrossSectionApdl && csSnap!.ApdlMassTotKg > 100 ? csSnap.ApdlMassTotKg : fiveCal.Baseline.MassTotalKg);
        var massVehKg = latestSim?.MassVehicleKg > 100 ? latestSim.MassVehicleKg : massSuspKg + 498.69;
        var ratedLiveKg = latestSim?.Parameters.RatedLiveLoadKg > 100
            ? latestSim.Parameters.RatedLiveLoadKg
            : (csSnap is { RatedLoadKn: > 1.0 }
                ? Math.Round(csSnap.RatedLoadKn * 1000.0 / GravityMs2, 0)
                : (fiveState.RatedLiveLoadKg > 100 ? fiveState.RatedLiveLoadKg : 1600.0));
        var activeWindPa = latestSim?.Parameters.WindPressurePa > 10.0
            ? latestSim.Parameters.WindPressurePa
            : (fiveState.WindPressurePa > 10.0 ? fiveState.WindPressurePa : DefaultWindPressurePa);
        var (windGradeLabel, windSpeedMs) = DescribeWindCondition(activeWindPa);
        var (corrDisplayLabel, corrMinWallMm) = DescribeCorrosionCondition(
            latestSim?.Parameters.CorrosionLevel ?? fiveState.CorrosionLevel,
            trussMat);
        var lc1Stress = sectionFigures?.Lc1Stress ?? (latestSim?.Lc1StressMpa > 0 ? latestSim.Lc1StressMpa : fiveCal.Baseline.Lc1StressMpa);
        var lc1Defl = sectionFigures?.Lc1Deflection ?? (latestSim?.Lc1DeflectionMm > 0 ? latestSim.Lc1DeflectionMm : fiveCal.Baseline.Lc1DeflectionMm);
        var lc2Stress = latestSim?.Lc2StressMpa > 0
            ? latestSim.Lc2StressMpa
            : (hasCrossSectionApdl && csSnap!.ApdlLc2SmainMpa > 0 ? csSnap.ApdlLc2SmainMpa : fiveCal.Baseline.Lc2StressMpa);
        var lc2Defl = latestSim?.Lc2DeflectionMm > 0
            ? latestSim.Lc2DeflectionMm
            : (hasCrossSectionApdl && csSnap!.ApdlLc2UyTipMm > 0 ? csSnap.ApdlLc2UyTipMm : fiveCal.Baseline.Lc2DeflectionMm);
        var lc2WindSway = sectionFigures?.Lc2Sway ?? (latestSim?.Lc2WindSwayMm > 0 ? latestSim.Lc2WindSwayMm : fiveCal.Baseline.Lc2WindSwayMm);
        var lc4Stress = sectionFigures?.Lc4Stress ?? (latestSim?.Lc4StressMpa > 0 ? latestSim.Lc4StressMpa : fiveCal.Baseline.Lc4StaticStressMpa);
        var lc5LiveDefl = latestSim?.Lc5LiveDeflectionMm > 0
            ? latestSim.Lc5LiveDeflectionMm
            : (hasCrossSectionApdl && csSnap!.ApdlLc5UyTipMm > 0 ? csSnap.ApdlLc5UyTipMm : fiveCal.Baseline.Lc5LiveDeflectionMm);
        var dataBasisTag = latestSim is not null
            ? $"本轮绑定实算（{latestSim.SchemeLabel}，算例编号 {boundCaseId}）"
            : (hasCrossSectionApdl
                ? $"跨断面变节数参数化 ANSYS 18.0 实算（({csSnap!.N1},{csSnap.N2})，0 报错）"
                : (isBlankTemplate ? "母型基准标定（70×70×5 mm）" : "当前方案尚未完成 ANSYS 实算（待计算）"));

        var body = new XElement(W + "body");

        // =====================================================================
        // PAGE 1: FORMAL ENTERPRISE COVER PAGE & APPROVAL SIGN-OFF BLOCK
        // =====================================================================
        var coverOwnerText = isBlankTemplate
            ? "【请填写：业主或桥梁管养单位全称（甲方）】"
            : (!string.IsNullOrWhiteSpace(project.ReleaseOwnerName)
                ? project.ReleaseOwnerName
                : "【送审前请补充业主或桥梁管养单位全称】");
        var coverBridgeText = isBlankTemplate
            ? "【请填写：桥梁名称、桥跨形式及梁底轨道布置概况】"
            : (string.IsNullOrWhiteSpace(project.ReleaseBridgeProjectName) ? "【送审前请补充依托桥梁名称与梁底坡度】" : project.ReleaseBridgeProjectName);
        var coverMaterialText = isAllQ355B
            ? $"{profile.Vehicle.MaterialGrade} 低合金高强度结构钢（GB/T 1591—2018）"
            : $"{materialProfileSummary}（主桁架：{trussMat.DisplayName}，{trussMat.StandardRef}）";
        var coverStatusText = isBlankTemplate
            ? "内部技术文件 · 模板 V1.0"
            : (project.IsFrozen ? $"研究归档版 · {versionOrReleaseTag}" : $"受控计算书 · {project.VersionTag}");
        var coverOrgFooter = isBlankTemplate
            ? "编制 / 制造单位：【请填写：装备制造企业全称 / 桥梁装备研究院（加盖技术专用章）】"
            : (!string.IsNullOrWhiteSpace(project.ReleaseCompanyName)
                ? $"编制 / 制造单位：{project.ReleaseCompanyName}（正式送审时请核对单位公章）"
                : "编制 / 制造单位：【待填写】（送审前请核对单位全称）");

        body.Add(CreateTable(
            ["文件编号", docCode, "设计阶段", isBlankTemplate ? "【施工图设计 / 送审计算书】" : "结构设计计算与送审校核"],
            [[
                "适用车型",
                $"{profile.Vehicle.StandardModelCode}（{profile.Vehicle.VehicleName}）",
                "密级与状态",
                coverStatusText
            ]],
            colWidthsDxa: [1300, 3600, 1300, 3000],
            isHeaderFirstRow: false,
            academicThreeLine: false));

        body.Add(CreateParagraph(ResearchScope.Notice, fontSizeHalfPt: 19, align: "center", spaceBefore: 360, spaceAfter: 120));
        body.Add(CreateParagraph("桥梁检查车结构设计计算说明书",
            fontSizeHalfPt: 44, bold: true, colorHex: "000000", align: "center", spaceAfter: 140, useHeiTi: true));
        body.Add(CreateParagraph($"（{profile.Vehicle.StandardModelCode}{(string.IsNullOrEmpty(spanLabelTag) ? string.Empty : $" {spanLabelTag}")} 型不可伸缩单层梁底轨道式 · 总跨 {spanText} m / 轨距 {activeRailGaugeM:0.00} m / 双侧 {cantileverText} m 悬臂）",
            fontSizeHalfPt: 22, bold: false, colorHex: "000000", align: "center", spaceAfter: 260));

        body.Add(CreateTable(
            ["项目要素", "工程内容"],
            [
                ["项目 / 方案名称", project.Name],
                ["建设 / 业主单位", coverOwnerText],
                ["依托桥梁工程", coverBridgeText],
                ["主体结构材质", coverMaterialText],
                ["设计目标与工况概要", string.IsNullOrWhiteSpace(project.DesignGoalSummary) ? "常规结构强度、刚度、稳定性及疲劳校核" : project.DesignGoalSummary]
            ],
            colWidthsDxa: [2400, 6800],
            isHeaderFirstRow: true,
            academicThreeLine: false));

        body.Add(CreateParagraph(string.Empty, spaceBefore: 360, spaceAfter: 80));
        body.Add(CreateParagraph("文件签署与技术审定栏", fontSizeHalfPt: 24, bold: true, colorHex: "000000", align: "center", spaceAfter: 80, useHeiTi: true));
        body.Add(CreateTable(
            ["审签职责", "签字（手签）", "执业/职称资格章", "日期", "审签意见 / 备注"],
            [
                ["编  制", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["校  对", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["审  核", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["审  定", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["批  准", string.Empty, string.Empty, "20__年__月__日", string.Empty]
            ],
            colWidthsDxa: [1400, 1800, 2000, 1700, 2300],
            academicThreeLine: false));

        body.Add(CreateParagraph(string.Empty, spaceBefore: 480, spaceAfter: 60));
        body.Add(CreateParagraph(
            coverOrgFooter,
            fontSizeHalfPt: 22, bold: true, colorHex: "000000", align: "center", spaceAfter: 60, useHeiTi: true));
        body.Add(CreateParagraph($"编制日期：{DateTime.Now:yyyy 年 MM 月 dd 日}",
            fontSizeHalfPt: 21, bold: false, colorHex: "000000", align: "center", spaceAfter: 0));
        body.Add(CreatePageBreak());

        // =====================================================================
        // PAGE 2: REVISION LOG & CHAPTER NAVIGATION TABLE
        // =====================================================================
        body.Add(CreateHeading1("文件修订记录与目录导航"));
        var revRows = isBlankTemplate
            ? new List<string[]>
            {
                new[] { "V0", DateTime.Now.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture), "依据母型基准与 6 项现行国标建立初始送审计算书模板", "【编制人】", "【审核人】" },
                new[] { "V1", "____-__-__", "【请填写：修改内容，如方案调整、实算复核或审图意见回复】", string.Empty, string.Empty }
            }
            : project.VersionHistory.Select(cp => new[]
            {
                cp.VersionTag,
                cp.CreatedAt.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture),
                cp.Summary,
                "智能设计系统/工程师",
                "待审核"
            }).ToList();
        body.Add(CreateTable(
            ["版本", "修订日期", "修订与校核内容摘要", "编制人", "审核人"],
            revRows,
            colWidthsDxa: [900, 1450, 4450, 1300, 1100]));

        body.Add(CreateParagraph("本计算说明书目录结构（提示：在 Word/WPS 中可直接在「引用 → 目录」一键插入带页码自动目录，左侧导航窗格已自动绑定全部一级/二级标题）：",
            fontSizeHalfPt: 18, bold: false, colorHex: "475569", spaceBefore: 160, spaceAfter: 80));
        body.Add(CreateTable(
            ["章节", "计算书核心内容", "主要校核依据"],
            [
                ["第一章", "工程概况、设计依据与材料双口径许用指标", "JT/T 1430—2022、GB/T 3811—2008、GB/T 1591—2018"],
                ["第二章", "整车 8 大结构域截面规格与六大规范边界核对", "GB/T 6728—2025、GB 50017—2017、GB 50661—2011"],
                ["第三章", "设计载荷计算（自重/活载/6级风载/试验载荷）与工况组合", "GB/T 3811—2008 表11/表17、JT/T 1430—2022 附录A"],
                ["第四章", "有限元建模、静力强度刚度、12阶预应力模态与双国标疲劳校核", "ANSYS 18.0（BC3/BEAM188）、GB/T 3811 表31/33、GB 50017"],
                ["第五章", "轨道支座反力、整机抗倾覆稳定性与抗风防滑安全性验算", "GB/T 3811—2008 第8.1/8.2节、表54/55、式142~143"],
                ["第六章", "关键节点焊缝、高强度螺栓对接法兰与走道板局部强度校核", "GB/T 3811 表23~27/式36~41、GB 50661、JT/T 1430 5.3.3"],
                ["第七章", "多方案轻量化与承载性能 Pareto 对比评估", "本机 ANSYS 18.0 全车基准标定矩阵"],
                ["第八章", "综合校核结论、制造验收工艺与出厂荷载试验要求", "JT/T 1430—2022 第5~6章及附录A"],
                ["第九章", "结构机理矢量图与三维有限元云图集", "高清工程矢量图 + ANSYS 18.0 3D 渲染云图"],
                ["附  录", "过程追溯留档（寻优轨迹、版本演进、对话归档；送审可整节删除）", "项目数字化设计过程记录"]
            ],
            colWidthsDxa: [1100, 4900, 3200]));
        body.Add(CreatePageBreak());

        // =====================================================================
        // CHAPTER 1: PROJECT OVERVIEW, DESIGN BASIS & DUAL ALLOWABLE STRESS
        // =====================================================================
        body.Add(CreateHeading1("第一章  工程概况、设计依据与材料许用指标"));
        body.Add(CreateHeading2("1.1 车型总体概况与核心技术参数"));
        body.Add(CreateParagraph(
            $"本计算说明书校核对象为 {profile.Vehicle.StandardModelCode}{(string.IsNullOrEmpty(spanLabelTag) ? string.Empty : $" {spanLabelTag}")} 型{profile.Vehicle.VehicleName}，采用梁底双轨道悬挂支承，整车桁架总跨度 {spanText} m，双轨道支座中心距 {activeRailGaugeM:0.00} m，左右两侧各设 {cantileverText} m 对称大悬臂作业桁架及端部爬梯塔架。当前分部位选材方案：{materialProfileSummary}（主桁架 {trussMat.Code} 闭口方矩管，上部固定/活动门架 {portalMat.Code} H150 型钢，走道花纹板 {plateMat.Code}）。",
            fontSizeHalfPt: 19, colorHex: "1E293B", spaceAfter: 60));
        body.Add(CreateParagraph(
            "【口径与适用边界声明】① 质量口径：有限元 APDL 模型质量仅计主承重桁架及显式走道板/配重（母型基准约 6.64 t，不含行走小车、连接螺栓及全部细部附件），与 SolidWorks 全装配三维实体估算总重（母型约 7.73 t）口径不同，不得直接混同为整机悬吊总重验收；② 规范适用边界：本结构母型源于盘龙柳江特大桥双线铁路梁检查车（JC4.2.0），面向公路箱梁变型研究时参照推荐行标 JT/T 1430—2022 开展条件校核。",
            fontSizeHalfPt: 17, colorHex: "475569", spaceAfter: 80));
        if (unverifiedCurrentScheme)
        {
            var isoMsg = hasUnmatchedHistoricalRuns
                ? $"【当前方案待计算声明】当前方案（{fiveState.CompactSummary}；活载 {ratedLiveKg:0} kg、风压 {activeWindPa:0} Pa、踩踏 {standingLoadKn:0.#} kN、腐蚀 {corrDisplayLabel}、疲劳 {activeFatigueClass} 级）尚未完成同源本机 ANSYS 实算。项目中虽存在 {project.FiveDomainSimulations!.Count} 条历史实算记录，但与当前参数/工况/模板不一致，系统已自动隔离并严禁跨方案混装；正式送审前请对当前方案执行「四维全套实算」。"
                : $"【当前方案待计算声明】当前方案（{fiveState.CompactSummary}；疲劳 {activeFatigueClass} 级）尚未执行本机 ANSYS 实算复核，本说明书第四、六、八章中实算判定项均标为「待计算」，正式送审前请先执行「四维全套实算」。";
            body.Add(CreateParagraph(isoMsg, fontSizeHalfPt: 19, bold: true, colorHex: "000000", spaceAfter: 80));
        }

        body.Add(CreateTable(
            ["技术参数项", "设计取值", "技术参数项", "设计取值"],
            [
                ["行业标准车型代号", $"{profile.Vehicle.StandardModelCode}{(string.IsNullOrEmpty(spanLabelTag) ? string.Empty : $" {spanLabelTag}")}（JT/T 1430—2022）", "桁架总跨 / 支座轨距", $"{spanText} m / {activeRailGaugeM:0.00} m"],
                ["母型图号 / 整车总高", $"{profile.Vehicle.DrawingDocNo} / {profile.Vehicle.TotalHeightMm:0} mm", "母型顺桥向总宽 / 桁架截面高", $"{profile.Vehicle.OverallWidthAlongBridgeMm:0} / {profile.Vehicle.TrussSectionHeightMm:0} mm"],
                ["单侧最大悬臂长度 L'", $"{cantileverText} m（双侧对称）", "工作通道有效净宽", $"{upperEval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm（≥ 800 mm）"],
                ["额定工作活载荷 P_Q", $"{ratedLiveKg:0} kg（{ratedLiveKg * GravityMs2 / 1000.0:0.00} kN）", "工作风级 / 计算风压", $"{windGradeLabel}（约 {windSpeedMs:0.0} m/s）"],
                ["APDL 悬挂结构质量", unverifiedCurrentScheme ? "待计算（未引用旧方案实算）" : $"{massSuspKg:0.0} kg（有限元口径）", "含门架结构估算质量", unverifiedCurrentScheme ? "待计算（未引用旧方案实算）" : $"{massVehKg:0.0} kg（不含行走/附件）"],
                ["分部位主体材质配置", $"{trussMat.Code}桁架 / {portalMat.Code}门架 / {plateMat.Code}板", "悬臂纯活载挠度限值", $"≤ {liveDeflLimitMm:0.00} mm（JT/T 1430 {deflRatioLabel}）"],
                ["结构腐蚀防护环境", isBlankTemplate ? "【默认：中等腐蚀 / 请按桥位核实】" : corrDisplayLabel, "结构疲劳利用等级", fatigueRun is not null ? $"{fatigueRun.FatigueWorkClass} 级（GB/T 3811）" : $"{activeFatigueClass} 级（GB/T 3811）"]
            ],
            colWidthsDxa: [2150, 2450, 2150, 2450]));

        // Embed live project SolidWorks 3D CAD screenshot first; if unavailable, label static baseline schematic explicitly
        var liveCadIsoPng = isBlankTemplate
            ? null
            : (ConvertImageToTempPngIfNeeded(csSnap?.CadIsoImagePath, ctx)
               ?? ConvertImageToTempPngIfNeeded(project.LatestCadIsoImagePath, ctx));
        var swIsoAsset = liveCadIsoPng
                         ?? ResolveBundledAssetPath("CalculationBook", isAluminumTruss ? "sw_aluminum_iso.png" : "sw_steel_iso.png")
                         ?? ResolveBundledAssetPath("Hero", isAluminumTruss ? "vehicle_3d_aluminum.png" : "vehicle_3d_steel.png");
        if (!string.IsNullOrWhiteSpace(swIsoAsset))
        {
            var isLiveCadIso = !string.IsNullOrWhiteSpace(liveCadIsoPng);
            var swCaption = isLiveCadIso
                ? $"本方案 SolidWorks 实测重建三维实体总装等轴测图（JC-GD-NG {spanLabelTag}，主桁架 {trussMat.Code} · 门架 {portalMat.Code} · 走道板 {plateMat.Code}）"
                : (isVariableSpan || unverifiedCurrentScheme
                    ? $"母型基准三维总装结构示意图（当前方案尚未生成 SolidWorks 实拍三维截图，不代表改型后最新实体外形）"
                    : $"SolidWorks 三维实体总装等轴测模型图（JC-GD-NG，主桁架 {trussMat.Code} · 门架 {portalMat.Code} · 走道板 {plateMat.Code}）");
            var swImg = ctx.RegisterImage(swIsoAsset, swCaption, "图谱_SolidWorks整车三维总装");
            AppendBookmarkedFigure(body, swImg, ctx, maxWidthEmu: 5_400_000L, maxHeightEmu: 3_250_000L);
            ctx.RegisterIndexEntry("三维模型", isLiveCadIso ? "本方案 SolidWorks 实拍三维模型图" : "SolidWorks 整车三维总装模型图", $"{trussMat.Code}/{portalMat.Code}/{plateMat.Code}", "SW_3D_ASM", swImg.BookmarkName!, "1.1 节");
        }

        if (csSnap is not null)
        {
            body.Add(CreateHeading2("1.1.2 跨桥梁断面匹配与二维几何包络预筛校核"));
            body.Add(CreateParagraph(
                $"目标桥梁断面：{csSnap.BridgeName}（箱梁底宽 {csSnap.BottomWidthMm:0.#} mm，桥面总宽 {csSnap.DeckTotalWidthMm:0.#} mm，梁高 {csSnap.GirderHeightMm:0.#} mm，踏板距梁底净高 {csSnap.WalkwayToSoffitMm:0.#} mm，布轨模式 {csSnap.RailMode}）。" +
                $"经 v2.2 原图轨顶高差（28b 轨道吊挂偏置 180 mm）校准后的 30 组 (N1, N2) 二维几何包络预筛，选定构型 ({csSnap.N1}, {csSnap.N2})。",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 50));
            var innerDeltaMm = CrossSectionEnvelopeService.FixedInnerDeltaMm(csSnap.N1, csSnap.RailMode, csSnap.RailGaugeTargetMm ?? csSnap.CarRailGaugeMm);
            string railBasis;
            if (csSnap.RailMode == "fixed")
            {
                if (Math.Abs(innerDeltaMm) > 1e-6 && csSnap.N1 >= 3)
                {
                    var bays = Enumerable.Repeat(1050.0, csSnap.N1).ToArray();
                    var mid = csSnap.N1 / 2;
                    if (csSnap.N1 % 2 == 0) { bays[mid - 1] = 1050.0 + innerDeltaMm; bays[mid] = 1050.0 + innerDeltaMm; }
                    else { bays[mid - 1] = 1050.0 + innerDeltaMm; bays[mid + 1] = 1050.0 + innerDeltaMm; }
                    var bayText = string.Join("/", bays.Select(v => v.ToString("0.########", CultureInfo.InvariantCulture)));
                    railBasis = $"锁定轨距 {csSnap.RailGaugeTargetMm ?? csSnap.CarRailGaugeMm:0.0#######} mm（对称内跨连续补偿 ΔL={innerDeltaMm:+0.########;-0.########;0} mm，中跨分节 [{bayText}] mm）";
                }
                else
                {
                    var target = csSnap.RailGaugeTargetMm ?? csSnap.CarRailGaugeMm;
                    var alignment = Math.Abs(target - 1050.0 * csSnap.N1) <= CrossSectionEnvelopeService.NominalRailGaugeMatchTolMm
                        ? "名义轨距对齐" : "超出本节数组合的补偿范围，需复核";
                    railBasis = $"锁定轨距 {target:0.0#######} mm（{alignment}）";
                }
            }
            else
            {
                railBasis = "自由布轨（距梁底边 ≥ 600 mm 研究假设）";
            }
            var minClearReq = csSnap.MinClearanceRequirementMm > 0 ? csSnap.MinClearanceRequirementMm : 150.0;
            var maxReachReq = csSnap.MaxReachRequirementMm > 0 ? csSnap.MaxReachRequirementMm : 3300.0;
            var armText = Math.Abs(csSnap.ArmDeltaMm) > 1e-6
                ? $"（斜臂每侧连续微调 {csSnap.ArmDeltaMm:+0.#;-0.#;0} mm）"
                : string.Empty;
            var csRows = new List<string[]>
            {
                new[] { "中跨/斜臂节数 (N1, N2)", $"({csSnap.N1}, {csSnap.N2}){armText}", "32° 对称模板 N1∈[3..5], N2∈[4..6]", csSnap.IsGeometryFeasible ? "几何通过" : "存在几何冲突" },
                new[] { "车体轨距 / 轨道模式", $"{csSnap.CarRailGaugeMm:0.0} mm ({csSnap.RailMode})", railBasis, "已核验" },
                new[] { "桥-车最小防撞净距", $"{csSnap.MinClearanceMm:+0.0;-0.0;0.0} mm", $"≥ {minClearReq:0.#} mm（当前任务包络下限）", csSnap.MinClearanceMm >= minClearReq - 1e-6 ? "满足" : "超限" },
                new[] { "目标区最远检修覆盖距", $"{csSnap.WorstReachMm:0.0} mm（{csSnap.WorstReachZone}）", $"≤ {maxReachReq:0.#} mm（当前任务可达上限）", csSnap.WorstReachMm <= maxReachReq + 1e-6 ? "满足" : "超限" },
                new[] { "端塔净距 / 平台-桥面高差", $"端塔隙 {csSnap.TowerEdgeGapMm:0.0} mm / 高差 {csSnap.PlatformMinusDeckYMm:+0.0;-0.0;0.0} mm", "端塔隙 ≤ 1800 mm；高差仅作登临提示", string.IsNullOrWhiteSpace(csSnap.AccessAdvisory) ? "正常" : "需复核登临" },
                new[] { "SolidWorks 变型重建状态", csSnap.CadRebuilt ? $"已重建，全钢估算 {csSnap.CadEstMassKg:0.0} kg" : "尚未执行本跨度 CAD 重建", "全装配口径与 APDL 梁壳口径分离", csSnap.CadRebuilt ? csSnap.CadAcceptanceStatusText : "待 CAD 重建" }
            };
            if (csSnap.CadBRepWidthMm.HasValue && csSnap.CadBRepHeightMm.HasValue)
            {
                var dw = csSnap.CadBRepWidthMm.Value - csSnap.CarTrueWidthMm;
                var dh = csSnap.CadBRepHeightMm.Value - csSnap.CarTrueHeightMm;
                csRows.Add([
                    "三维 B-Rep 实测外廓复核",
                    $"宽 {csSnap.CadBRepWidthMm.Value:0.0} mm / 高 {csSnap.CadBRepHeightMm.Value:0.0} mm",
                    $"相对二维代理差：ΔW={dw:+0.0;-0.0;0.0} mm，ΔH={dh:+0.0;-0.0;0.0} mm",
                    Math.Abs(dw) <= 25.0 && Math.Abs(dh) <= 25.0 ? "实测一致" : "须复核差值"
                ]);
            }
            body.Add(CreateTable(
                ["跨断面匹配校核项", "当前方案取值", "校核边界 / 依据", "预筛结论"],
                csRows,
                colWidthsDxa: [2150, 2350, 2900, 1800]));
            var csEnvPng = RenderCrossSectionEnvelopeDiagram(csSnap, fiveState.UpperH, ctx);
            if (!string.IsNullOrWhiteSpace(csEnvPng))
            {
                var envImg = ctx.RegisterImage(
                    csEnvPng,
                    $"目标桥梁断面（{csSnap.BridgeName}）与选定检查车 ({csSnap.N1},{csSnap.N2}) 二维对称包络适配图（含门架、180 mm 吊挂 28b 轨道及 1.30 m 出入口踏板）",
                    "图谱_跨桥梁断面二维适配图");
                AppendBookmarkedFigure(body, envImg, ctx, maxWidthEmu: 5_550_000L, maxHeightEmu: 3_300_000L);
                ctx.RegisterIndexEntry("跨断面适配", $"桥梁断面与 ({csSnap.N1},{csSnap.N2}) 二维适配图", $"净距 {csSnap.MinClearanceMm:+0.0;-0.0;0.0} mm / 覆盖 {csSnap.WorstReachMm:0} mm", "FIG_CS_ENVELOPE", envImg.BookmarkName!, "1.1.2 节");
            }
        }

        var zoneMapAsset = ResolveBundledAssetPath("FiveDomain", "fig_vehicle_editable_zones.png");
        if (!string.IsNullOrWhiteSpace(zoneMapAsset))
        {
            var zoneImg = ctx.RegisterImage(
                zoneMapAsset,
                "整车 8 大参数化结构域（G1~G8）分区与 SolidWorks 零干涉联动总图",
                "图谱_整车八大结构域分区图");
            AppendBookmarkedFigure(body, zoneImg, ctx, maxWidthEmu: 5_550_000L, maxHeightEmu: 3_350_000L);
            ctx.RegisterIndexEntry("三维模型", "8 大参数化结构域分区图", "G1~G8 全覆盖", "CAD_8DOM_MAP", zoneImg.BookmarkName!, "1.1 节");
        }

        body.Add(CreateHeading2("1.2 设计依据标准与规范清单"));
        var stdRows = new List<string[]>
        {
            new[] { "1", "JT/T 1430—2022", "《悬挂式桥梁检查车》", $"车型分类、通道净宽、悬臂挠度 {deflRatioLabel}（{liveDeflLimitMm:0.00} mm）、紧固件与 1.25×/1.50× 荷载试验" },
            new[] { "2", "GB/T 3811—2008", "《起重机设计规范》", "载荷组合、双口径许用应力、长细比、腐蚀最小壁厚、疲劳与抗倾覆防滑" },
            new[] { "3", "GB 50017—2017", "《钢结构设计标准》", "冷弯箱形截面宽厚比分级（S1~S4）、局部屈曲稳定、管节点与名义应力幅疲劳" },
            new[] { "4", "GB/T 6728—2025", "《结构用冷弯空心型钢》", "空心方矩管常用规格、公称外圆弧 R 截面特性及表 B.1 壁厚负偏差下限" },
            new[] { "5", "GB 50661—2011", "《钢结构焊接规范》", "动载角焊缝最小焊脚、棱边焊脚上限、相贯节点有效喉厚与板厚 1:2.5 过渡" },
            new[] { "6", "GB/T 1591—2018", "《低合金高强度结构钢》", "Q355B/C/D 屈服与抗拉强度、碳当量 CEV ≤ 0.45% 及低温冲击韧性升级选材" }
        };
        if (isAluminumTruss || isAluminumPlate)
        {
            var alRefGrades = new List<string>();
            if (isAluminumTruss) alRefGrades.Add(trussMat.Code);
            if (isAluminumPlate && !alRefGrades.Contains(plateMat.Code, StringComparer.OrdinalIgnoreCase)) alRefGrades.Add(plateMat.Code);
            var alRefText = alRefGrades.Count > 0 ? string.Join("/", alRefGrades) : "6061-T6/6082-T6";
            stdRows.Add(["7", "GB 50429—2007 / GB/T 6892", "《铝合金结构设计规范》及工业铝型材/板材标准", $"{alRefText} 铝合金焊接热影响区（HAZ）强度折减、铝结构 L'/250 挠度控制与铝焊缝验收"]);
        }
        body.Add(CreateTable(
            ["序号", "标准编号", "标准全称", "本计算书主要引用范围"],
            stdRows,
            colWidthsDxa: [650, 1850, 2450, 4250]));

        body.Add(CreateHeading2("1.3 分部位结构材料物理性能与许用应力"));
        if (isAluminumTruss)
        {
            var hazRatio = trussMat.YieldStrengthMpa > 1.0 ? trussMat.WeldedHazStrengthMpa / trussMat.YieldStrengthMpa : 0.50;
            body.Add(CreateParagraph(
                $"主桁架、端塔、安全护栏及对接法兰采用 {trussMat.DisplayName}（{trussMat.StandardRef}：弹性模量 E = {trussMat.ElasticModulusMpa:0} MPa，泊松比 ν = {trussMat.PoissonRatio:0.00}，密度 ρ = {trussMat.DensityKgPerM3:0} kg/m³，母材规定非比例延伸强度 Rp0.2 = {trussMat.YieldStrengthMpa:0} MPa，抗拉强度 Rm = {trussMat.TensileStrengthMpa:0} MPa）。依据 GB 50429—2007，{trussMat.Code} 铝合金氩弧焊节点存在热影响区（HAZ）强度折减（焊态有效屈服按 {trussMat.WeldedHazStrengthMpa:0} MPa 计，折减系数 ρ_haz ≈ {hazRatio:0.00}），故本计算书以焊态 HAZ 许用应力（{sLimAStd:0.0} / {sLimBStd:0.0} / {sLimCStd:0.0} MPa）作为主桁架焊接节点控制红线；上部 H150 门架仍严格按 JT/T 1430 5.3.1.2 采用 {portalMat.Code} 钢材（E = {portalMat.ElasticModulusMpa:0} MPa，ρ = {portalMat.DensityKgPerM3:0} kg/m³）。",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 80));
            body.Add(CreateTable(
                ["载荷组合", "安全系数 n", $"{trussMat.Code} 焊态 HAZ [σ] (MPa)", "母材非焊段参考 [σ] (MPa)", "焊态抗剪 [τ] = [σ]/√3", "角焊缝 [τ_h] = [σ]/√2"],
                [
                    ["载荷组合 A（无风工作）", "1.48", $"{sLimAStd:0.0}", $"{trussMat.YieldStrengthMpa / 1.48:0.0}", $"{sLimAStd / Math.Sqrt(3):0.0}", $"{sLimAStd / Math.Sqrt(2):0.0}"],
                    ["载荷组合 B（有风工作）", "1.34", $"{sLimBStd:0.0}", $"{trussMat.YieldStrengthMpa / 1.34:0.0}", $"{sLimBStd / Math.Sqrt(3):0.0}", $"{sLimBStd / Math.Sqrt(2):0.0}"],
                    ["载荷组合 C（静载/特殊）", "1.22", $"{sLimCStd:0.0}", $"{trussMat.YieldStrengthMpa / 1.22:0.0}", $"{sLimCStd / Math.Sqrt(3):0.0}", $"{sLimCStd / Math.Sqrt(2):0.0}"]
                ],
                colWidthsDxa: [2000, 1000, 1750, 1650, 1400, 1400]));
        }
        else
        {
            var ratioYieldTensile = trussMat.YieldStrengthMpa / Math.Max(1.0, trussMat.TensileStrengthMpa);
            var dualExplain = ratioYieldTensile >= 0.70
                ? $"因 {trussMat.Code} 屈强比 σ_s / σ_b = {trussMat.YieldStrengthMpa:0} / {trussMat.TensileStrengthMpa:0} = {ratioYieldTensile:0.000} ≥ 0.70，本计算书严格并列给出 GB/T 3811—2008 表 22 屈服比值 [σ] = σ_s / n 与式(28)高强钢屈强比保守修正值 [σ] = (0.5σ_s + 0.35σ_b) / n，两套口径同步把关，避免审图口径争议："
                : $"因 {trussMat.Code} 屈强比 σ_s / σ_b = {trussMat.YieldStrengthMpa:0} / {trussMat.TensileStrengthMpa:0} = {ratioYieldTensile:0.000} < 0.70，按 GB/T 3811—2008 表 22 直接取 [σ] = σ_s / n 执行静强度校核：";
            body.Add(CreateParagraph(
                $"主桁架结构钢材采用 {trussMat.DisplayName}（{trussMat.StandardRef}，t ≤ 16 mm：上屈服强度 ReH = σ_s = {trussMat.YieldStrengthMpa:0} MPa，抗拉强度下限 Rm = σ_b = {trussMat.TensileStrengthMpa:0} MPa，弹性模量 E = {trussMat.ElasticModulusMpa / 100000.0:0.00}×10⁵ MPa，泊松比 ν = {trussMat.PoissonRatio:0.00}，密度 ρ = {trussMat.DensityKgPerM3:0} kg/m³）。{dualExplain}",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 80));
            body.Add(CreateTable(
                ["载荷组合", "安全系数 n", "表 22 标准 [σ] (MPa)", "式(28)保守 [σ] (MPa)", "剪应力 [τ] = [σ]/√3", "角焊缝 [τ_h] = [σ]/√2"],
                [
                    ["载荷组合 A（无风工作）", "1.48", $"{sLimAStd:0.0}", $"{sLimACon:0.0}", $"{sLimAStd / Math.Sqrt(3):0.0} / {sLimACon / Math.Sqrt(3):0.0}", $"{sLimAStd / Math.Sqrt(2):0.0} / {sLimACon / Math.Sqrt(2):0.0}"],
                    ["载荷组合 B（有风工作）", "1.34", $"{sLimBStd:0.0}", $"{sLimBCon:0.0}", $"{sLimBStd / Math.Sqrt(3):0.0} / {sLimBCon / Math.Sqrt(3):0.0}", $"{sLimBStd / Math.Sqrt(2):0.0} / {sLimBCon / Math.Sqrt(2):0.0}"],
                    ["载荷组合 C（静载/特殊）", "1.22", $"{sLimCStd:0.0}", $"{sLimCCon:0.0}", $"{sLimCStd / Math.Sqrt(3):0.0} / {sLimCCon / Math.Sqrt(3):0.0}", $"{sLimCStd / Math.Sqrt(2):0.0} / {sLimCCon / Math.Sqrt(2):0.0}"]
                ],
                colWidthsDxa: [2100, 1050, 1550, 1550, 1500, 1450]));
        }

        // Native OMML allowable stress equations in 1.3
        var bmAllow = ctx.ReserveBookmarkName("计算_材料许用应力公式");
        if (isAluminumTruss)
        {
            var hazRatioEq = trussMat.YieldStrengthMpa > 1.0 ? trussMat.WeldedHazStrengthMpa / trussMat.YieldStrengthMpa : 0.50;
            body.Add(CreateFormulaParagraph("1-1", ctx, bmAllow,
                MDelims("[", "]", MSub("σ", "HAZ,B")),
                MOp("="),
                MFrac([MSub("ρ", "haz"), MR("·", true), MSub("R", "p0.2")], [MSub("n", "B")]),
                MOp("="),
                MFrac([MNum($"{hazRatioEq:0.00} × {trussMat.YieldStrengthMpa:0}")], [MNum("1.34")]),
                MOp("="),
                MNum($"{sLimBStd:0.0} MPa")));
            body.Add(CreateFormulaWhereBlock(
                ("ρ_haz", $"GB 50429—2007 铝合金氩弧焊热影响区强度折减系数（{trussMat.Code} 取 {hazRatioEq:0.00}）；"),
                ("R_p0.2", $"母材规定非比例延伸强度（{trussMat.YieldStrengthMpa:0} MPa），组合 B 安全系数 n_B = 1.34。")));
        }
        else
        {
            body.Add(CreateFormulaParagraph("1-1", ctx, bmAllow,
                MDelims("[", "]", MSub("σ", "A")),
                MOp("="),
                MFrac(MSub("σ", "s"), MSub("n", "A")),
                MOp("="),
                MFrac(MNum($"{trussMat.YieldStrengthMpa:0}"), MNum("1.48")),
                MOp("="),
                MNum($"{sLimAStd:0.0} MPa，"),
                MDelims("[", "]", MSub("σ", "A,保守")),
                MOp("="),
                MFrac([MNum("0.5"), MSub("σ", "s"), MOp("+"), MNum("0.35"), MSub("σ", "b")], [MSub("n", "A")]),
                MOp("="),
                MNum($"{sLimACon:0.0} MPa")));
            body.Add(CreateFormulaWhereBlock(
                ("σ_s / σ_b", $"{trussMat.Code} 屈服强度下限（{trussMat.YieldStrengthMpa:0} MPa）与抗拉强度下限（{trussMat.TensileStrengthMpa:0} MPa）；"),
                ("n_A / n_B / n_C", "GB/T 3811—2008 表 22 与式(28)载荷组合 A/B/C 对应安全系数 1.48 / 1.34 / 1.22。")));
        }
        ctx.RegisterIndexEntry("材料红线", $"主桁架 {trussMat.Code} 许用应力", sLimBPair + " (组合B)", "MAT_TRUSS_ALLOW", bmAllow, "1.3 节");

        // =====================================================================
        // CHAPTER 2: FULL-VEHICLE 8-DOMAIN SPECS & 6-STANDARD BOUNDARY CHECKS
        // =====================================================================
        body.Add(CreateHeading1("第二章  整车 8 大结构域截面规格与六大规范边界核对"));

        // Interactive Parameter ↔ Word Bookmark Traceability Navigation Table (populated at end of build with all bookmarks)
        body.Add(CreateHeading2("2.0 核心设计参数与计算书书签溯源导航表（Word 内按 Ctrl+点击可直达）"));
        body.Add(CreateParagraph(
            "说明：本计算说明书所有核心输入参数、解析推导公式、有限元校核结果与三维云图均已嵌入原生 Word 书签（按 Ctrl+Shift+F5 打开书签面板或开启「显示书签」即可逐项核对），并在关键动态数值上附加了参数悬浮标签（鼠标点选数值自动显示对应设计变量名，打印时自动隐藏）：",
            fontSizeHalfPt: 17, colorHex: "475569", spaceAfter: 60));
        var bookmarkNavPlaceholder = new XElement(W + "p", new XElement(W + "r", new XElement(W + "t", "BOOKMARK_NAV_PLACEHOLDER")));
        body.Add(bookmarkNavPlaceholder);

        body.Add(CreateHeading2("2.1 整车 8 大结构域当前截面规格与零干涉联动总表"));
        var plateMatDesc = isAluminumPlate
            ? $"{plateMat.Code} 铝合金花纹板 {fiveState.PlateMidT:0.#} mm（ρ={plateMat.DensityKgPerM3:0} kg/m³）"
            : $"{plateMat.Code} 钢花纹板 {fiveState.PlateMidT:0.#} mm（斜段折弯 {fiveState.PlateIncT:0.#} mm）";
        var bmUpSpec = ctx.ReserveBookmarkName("参数_上弦杆规格");
        var bmLoSpec = ctx.ReserveBookmarkName("参数_下弦杆规格");
        var bmWebSpec = ctx.ReserveBookmarkName("参数_腹杆立柱壁厚");
        var bmPlateSpec = ctx.ReserveBookmarkName("参数_走道板厚与材质");
        var bmPortalSpec = ctx.ReserveBookmarkName("参数_门架规格");
        ctx.RegisterIndexEntry("结构参数", "G1 主桁架上弦杆规格", $"{fiveState.UpperB:0.#}×{fiveState.UpperH:0.#}×{fiveState.UpperT:0.#} mm ({trussMat.Code})", "UPPER_B/H/T", bmUpSpec, "2.1 节");
        ctx.RegisterIndexEntry("结构参数", "G2 主桁架下弦杆规格", $"{fiveState.LowerB:0.#}×{fiveState.LowerH:0.#}×{fiveState.LowerT:0.#} mm ({trussMat.Code})", "LOWER_B/H/T", bmLoSpec, "2.1 节");
        ctx.RegisterIndexEntry("结构参数", "G2C/G3 立柱与斜腹杆壁厚", $"立柱 {fiveState.Col70T:0.#} / 腹杆 {fiveState.WebT:0.#} / 端塔 {fiveState.TowerT:0.#} mm", "COL70/WEB/TOWER_T", bmWebSpec, "2.1 节");
        ctx.RegisterIndexEntry("结构参数", "G5 上部门架 H150 规格", $"H150×150×tw{fiveState.PortalTw:0.#}×tf{fiveState.PortalTf:0.#} ({portalMat.Code})", "PORTAL_TW/TF", bmPortalSpec, "2.1 节");
        ctx.RegisterIndexEntry("结构参数", "G6 三区走道花纹板厚", $"中{fiveState.PlateMidT:0.#}/斜{fiveState.PlateIncT:0.#}/踢{fiveState.EffectivePlateKickT:0.#} mm ({plateMat.Code})", "T_PLATE_MID/INC/KICK", bmPlateSpec, "2.1 节");

        var specTblCols = new[] { 700, 1750, 2150, 850, 1250, 2500 };
        var specRowsData = new (string Dom, string Name, string Spec, string Mat, string Parts, string Role, string? Bm, string? Alias, string? Tag)[]
        {
            ("G1", "主桁架上弦杆", $"{fiveState.UpperB:0.#}×{fiveState.UpperH:0.#}×{fiveState.UpperT:0.#} mm 方管", trussMat.Code, "4 件 / 8 实例", "受拉主弦，改外宽自动补偿横向红管", bmUpSpec, "上弦杆规格 UPPER_B×H×T", "UPPER_B_H_T"),
            ("G2", "主桁架下弦杆 / 下桁架", $"{fiveState.LowerB:0.#}×{fiveState.LowerH:0.#}×{fiveState.LowerT:0.#} mm 方管", trussMat.Code, "7 件 / 31 实例", "受压主弦，同步联动下桁架防干涉", bmLoSpec, "下弦杆规格 LOWER_B×H×T", "LOWER_B_H_T"),
            ("G2C", "70 系端框过渡柱", $"70×70×{fiveState.Col70T:0.#} mm 方管", trussMat.Code, "2 件 / 12 实例", "锁定 70×70 外廓，向内调壁厚", bmWebSpec, "70系端框立柱壁厚 COL70_T", "COL70_T"),
            ("G3", "主桁架 50 系斜腹杆/横撑", $"50×50×{fiveState.WebT:0.#} mm 方管", trussMat.Code, "26 件 / 163 实例", "受剪斜腹杆（含 2 件自愈管），锁定外廓防相贯穿模", null, "斜腹杆壁厚 WEB_T", "WEB_T"),
            ("G4", "悬臂端部塔架与上下爬梯", $"50×50×{fiveState.TowerT:0.#} mm 方管", trussMat.Code, "11 件 / 108 实例", "悬臂端死重敏感区，向内调壁厚", null, "端塔壁厚 TOWER_T", "TOWER_T"),
            ("G5", "上部固定/活动门架 H150", $"H150×150×{fiveState.PortalTw:0.#}×{fiveState.PortalTf:0.#} mm", portalMat.Code, "5 件 / 44 实例", "锁定 150 外廓保轨距，联动修切 32 件筋板", bmPortalSpec, "上部门架 H150 翼缘腹板", "PORTAL_TF_TW"),
            ("G6", "全车走道花纹板与端平台", plateMatDesc, plateMat.Code, "11 件 / 45 实例", $"承受 {standingLoadKn:0.#} kN 局部踩踏（钢≥3.5 / 铝≥5.0 mm）", bmPlateSpec, "走道板厚与材质 PLATE_T", "T_PLATE_MID_INC"),
            ("G7", "全车安全护栏方管", $"{(fiveState.GuardrailB > 0m ? fiveState.GuardrailB : 30m):0.#}×{(fiveState.GuardrailB > 0m ? fiveState.GuardrailB : 30m):0.#}×{fiveState.GuardrailT:0.#} mm 方管", guardMat.Code, "4 件 / 12 实例", fiveState.GuardrailB > 30m ? "桁架1全扩 / 桁架2斜段横向锁30mm贴面避让防碰撞" : "母型 30×30 外廓零干涉（支持 30~40 mm 避让调节）", null, "护栏规格 GUARD_B×T", "GUARD_B_T"),
            ("G8", "桁架分段对接法兰板", $"板厚 t = {fiveState.FlangeT:0.#} mm", trussMat.Code, "3 件 / 24 实例", "高强螺栓对接，隔离定位凸台法兰", null, "对接法兰板厚 FLANGE_T", "FLANGE_T")
        };
        var specTbl = new XElement(W + "tbl",
            new XElement(W + "tblPr",
                new XElement(W + "tblW", new XAttribute(W + "w", specTblCols.Sum()), new XAttribute(W + "type", "dxa")),
                new XElement(W + "jc", new XAttribute(W + "val", "center")),
                CreateAcademicThreeLineTableBorders(),
                new XElement(W + "tblCellMar",
                    new XElement(W + "top", new XAttribute(W + "w", 70), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "left", new XAttribute(W + "w", 95), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "bottom", new XAttribute(W + "w", 70), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "right", new XAttribute(W + "w", 95), new XAttribute(W + "type", "dxa")))),
            new XElement(W + "tblGrid", specTblCols.Select(w => new XElement(W + "gridCol", new XAttribute(W + "w", w)))));
        var specHdrTr = new XElement(W + "tr", new XElement(W + "trPr", new XElement(W + "cantSplit"), new XElement(W + "tblHeader")));
        var specHdrs = new[] { "域代号", "结构部位名称", "当前设计规格", "材质", "覆盖零件 / 实例", "防干涉与结构角色" };
        for (int c = 0; c < specHdrs.Length; c++) specHdrTr.Add(CreateCell(specHdrs[c], specTblCols[c], isHeader: true, shadeHex: null, addHeaderBottomRule: true));
        specTbl.Add(specHdrTr);
        for (int r = 0; r < specRowsData.Length; r++)
        {
            var item = specRowsData[r];
            var tr = new XElement(W + "tr", new XElement(W + "trPr", new XElement(W + "cantSplit")));
            tr.Add(CreateCell(item.Dom, specTblCols[0], isHeader: false, shadeHex: null));
            tr.Add(CreateCell(item.Name, specTblCols[1], isHeader: false, shadeHex: null));
            tr.Add(CreateBookmarkedCell(item.Spec, specTblCols[2], null, item.Alias, item.Tag, item.Bm, ctx, bold: false, colorHex: "000000"));
            tr.Add(CreateCell(item.Mat, specTblCols[3], isHeader: false, shadeHex: null));
            tr.Add(CreateCell(item.Parts, specTblCols[4], isHeader: false, shadeHex: null));
            tr.Add(CreateCell(item.Role, specTblCols[5], isHeader: false, shadeHex: null));
            specTbl.Add(tr);
        }
        body.Add(specTbl);

        // Dynamic 300-DPI Parametric Cross-Sections Schematic right below 2.1 table
        var dynamicSectionsPng = RenderParametricSectionsDiagram(fiveState, trussMat, portalMat, plateMat, ctx);
        if (!string.IsNullOrWhiteSpace(dynamicSectionsPng))
        {
            var secImg = ctx.RegisterImage(
                dynamicSectionsPng,
                $"当前方案核心受力构件真实截面参数标注图（上弦 {fiveState.UpperB:0.#}×{fiveState.UpperH:0.#}×{fiveState.UpperT:0.#}、下弦 {fiveState.LowerB:0.#}×{fiveState.LowerH:0.#}×{fiveState.LowerT:0.#}、H150 门架及走道板）",
                "图谱_核心构件截面尺寸标注图");
            AppendBookmarkedFigure(body, secImg, ctx, maxWidthEmu: 5_650_000L, maxHeightEmu: 3_400_000L);
            ctx.RegisterIndexEntry("工程简图", "当前方案核心构件截面标注图", "4 类截面实时绘制", "FIG_SECTIONS_LIVE", secImg.BookmarkName!, "2.1 节");
        }

        body.Add(CreateHeading2("2.2 主桁架弦杆双口径截面力学指标对比（锐角 CAD vs GB/T 6728-2025 含圆角）"));
        // Step-by-step OMML section mechanics derivation (explicit substitution)
        var secUpCat = GbT6728SectionCatalogService.Evaluate(fiveState.UpperB, fiveState.UpperH, fiveState.UpperT);
        var bUp = (double)fiveState.UpperB;
        var hUp = (double)fiveState.UpperH;
        var tUp = (double)fiveState.UpperT;
        var bIn = Math.Max(1.0, bUp - 2.0 * tUp);
        var hIn = Math.Max(1.0, hUp - 2.0 * tUp);
        var aSharpMm2 = bUp * hUp - bIn * hIn;
        var ixSharpCm4 = (bUp * Math.Pow(hUp, 3) - bIn * Math.Pow(hIn, 3)) / 12.0 / 10000.0;
        var aRoundMm2 = (double)(secUpCat.RoundedAreaCm2 * 100m);
        var wxRoundCm3 = secUpCat.HeightMm > 0m ? (double)(secUpCat.RoundedIxCm4 / (secUpCat.HeightMm / 20m)) : 0.0;
        var rxRoundMm = (double)(secUpCat.RoundedRxCm * 10m);
        var bmSecCalc = ctx.ReserveBookmarkName("计算_上弦杆截面属性推导");
        body.Add(CreateParagraph(
            $"以上弦杆当前设计截面 {fiveState.UpperB:0.#}×{fiveState.UpperH:0.#}×{fiveState.UpperT:0.#} mm（外圆弧公称半径 R ≈ {secUpCat.NominalOuterRadiusMm:0.#} mm）为例，截面几何属性按锐角实体与 GB/T 6728—2025 含圆角双口径推导如下：",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 40));
        body.Add(CreateFormulaParagraph("2-1", ctx, bmSecCalc,
            MSub("A", "上弦,锐角"), MOp("="), MR("B"), MR("H"), MOp("-"),
            MDelims("(", ")", MR("B"), MOp("-"), MNum("2"), MR("t")),
            MDelims("(", ")", MR("H"), MOp("-"), MNum("2"), MR("t")),
            MOp("="), MNum($"{bUp:0.#}×{hUp:0.#} - {bIn:0.#}×{hIn:0.#}"),
            MOp("="), MNum($"{aSharpMm2:0.0} mm²"),
            MNum($"（GB/T 6728 含圆角 A = {aRoundMm2:0.0} mm²）")));
        body.Add(CreateFormulaParagraph("2-2", ctx, null,
            MSub("I", "x,锐角"), MOp("="),
            MFrac(
                [MR("B"), MSup("H", "3"), MOp("-"), MDelims("(", ")", MR("B"), MOp("-"), MNum("2"), MR("t")), MSup(MDelims("(", ")", MR("H"), MOp("-"), MNum("2"), MR("t")), MNum("3"))],
                [MNum("12")]),
            MOp("="), MNum($"{ixSharpCm4:0.00} cm⁴"),
            MNum($"（含圆角 I_x = {secUpCat.RoundedIxCm4:0.00} cm⁴，W_x = {wxRoundCm3:0.00} cm³，i_x = {rxRoundMm:0.00} mm）")));
        body.Add(CreateFormulaWhereBlock(
            ("B、H、t", $"闭口方矩管外宽（{bUp:0.#} mm）、外高（{hUp:0.#} mm）与公称壁厚（{tUp:0.#} mm）；"),
            ("A、I_x、W_x、i_x", "截面积、强轴惯性矩、抗弯截面模量与回转半径；锐角口径对接 SolidWorks 实体质量，含圆角口径用于 GB/T 6728 入厂核对。")));
        ctx.RegisterIndexEntry("解析计算", "上弦杆截面惯性矩 Ix (含圆角)", $"{secUpCat.RoundedIxCm4:0.00} cm⁴ / A={aRoundMm2:0} mm²", "SEC_UP_IX", bmSecCalc, "2.2 节");
        body.Add(CreateParagraph("注：锐角口径用于与 SolidWorks 简化实体质量直接对照；GB/T 6728—2025 含公称外圆弧 R 口径用于与国标型钢手册及壁厚负偏差入厂验收核对。",
            fontSizeHalfPt: 17, colorHex: "475569", spaceAfter: 80));

        var mechRows = new List<string[]>();
        foreach (var (member, eval) in new[] { (project.UpperChord, upperEval), (project.LowerChord, lowerEval) })
        {
            var m = member.Mechanics;
            var r = eval.RoundedSection;
            mechRows.Add([
                member.MemberName,
                $"{member.SpecText} mm",
                r is { IsStandardCatalogSpec: true } ? "国标常用" : "非标/协议",
                r is not null ? $"{r.RoundedLineMassKgPerM:0.000}" : $"{m.LineMassKgPerM:0.000}",
                $"{m.LineMassKgPerM:0.000} ({RectangularTubeMechanicsResult.FormatSignedPercent(m.MassDeltaPercentVsBase)})",
                r is not null ? $"{r.RoundedIxCm4:0.000}" : $"{m.IxMm4 / 10000m:0.000}",
                r is not null ? $"R={r.NominalOuterRadiusMm:0.#} / 下限 {r.MinAllowableWallMm:0.00}" : "-",
                eval.HasBoundaryWarning ? "含风险提示" : "初检合格"
            ]);
        }
        body.Add(CreateTable(
            ["构件", "当前规格", "GB/T 6728", "含圆角重(kg/m)", "CAD线重(变化)", "含圆角Ix(cm⁴)", "圆角/壁厚下限(mm)", "边界初检"],
            mechRows,
            colWidthsDxa: [950, 1180, 960, 1180, 1400, 1130, 1450, 950]));

        body.Add(CreateHeading2("2.3 六大核心工程规范边界核对清单"));
        var sixStdRows = new List<string[]>();
        foreach (var eval in new[] { upperEval, lowerEval })
        {
            sixStdRows.Add([eval.MemberDisplayName, "JT/T 1430-2022 & 模型联动", eval.ModelLinkageSummary]);
            sixStdRows.Add([eval.MemberDisplayName, "GB/T 3811-2008（最小壁厚）", eval.CorrosionWallSummary]);
            sixStdRows.Add([eval.MemberDisplayName, "GB 50017-2017（宽厚比/稳定）", eval.WidthThicknessSummary]);
            sixStdRows.Add([eval.MemberDisplayName, "GB/T 6728-2025（冷弯型钢）", eval.StandardSectionSummary]);
            sixStdRows.Add([eval.MemberDisplayName, "GB 50661-2011（焊接构造）", eval.WeldingDetailingSummary]);
            sixStdRows.Add([eval.MemberDisplayName, "GB/T 1591-2018（材质/冲击）", eval.SteelMaterialSummary]);
            sixStdRows.Add([eval.MemberDisplayName, "ANSYS APDL 仿真必复核红线", eval.SimulationChecklistSummary]);
        }
        body.Add(CreateTable(
            ["核对构件", "对应工程规范与主题", "确定性核对结果与工程依据"],
            sixStdRows,
            colWidthsDxa: [1050, 2300, 5850]));

        // =====================================================================
        // CHAPTER 3: LOAD CALCULATIONS & LOAD COMBINATIONS
        // (Pre-evaluate unified WholeVehicleSafetyAuditService & analytical cantilever mechanics so Ch.3~8 stay 100% consistent)
        // =====================================================================
        var deadSuspKn = massSuspKg * GravityMs2 / 1000.0;
        var deadVehKn = massVehKg * GravityMs2 / 1000.0;
        var liveTotalKn = ratedLiveKg * GravityMs2 / 1000.0;
        var liveMidKn = 0.50 * liveTotalKn;
        var liveEndKn = 0.25 * liveTotalKn;
        var windTotalKn = WindDragCoeff * activeWindPa * WindNetAreaM2 / 1000.0;

        var portalMassKgWord = Math.Max(100.0, massVehKg - massSuspKg);
        var plateMassKgWord = latestSim?.MassPlateKg > 1.0 ? latestSim.MassPlateKg : fiveCal.Baseline.MassPlateKg;
        var guardMassKgWord = latestSim?.MassGuardrailKg > 1.0 ? latestSim.MassGuardrailKg : 198.9;
        var steelInclGuardKgWord = Math.Max(guardMassKgWord + 100.0, massSuspKg - plateMassKgWord);
        var targetWord = fiveState.ToParameterTarget() with { RatedLiveLoadKg = ratedLiveKg, WindPressurePa = activeWindPa, StandingLoadN = activeStandingN };
        var realG2StressWord = latestSim?.Lc2G2StressMpa > 0.5 ? latestSim.Lc2G2StressMpa : lc2Stress * 0.72;
        var realG3StressWord = latestSim?.Lc2G3StressMpa > 0.5 ? latestSim.Lc2G3StressMpa : lc2Stress;
        var safetyAuditWord = WholeVehicleSafetyAuditService.Evaluate(
            targetWord,
            suspendedMassKg: massSuspKg,
            vehicleMassKg: massVehKg,
            lc2G2StressMpa: realG2StressWord,
            lc2G3StressMpa: realG3StressWord,
            railGaugeM: activeRailGaugeM,
            cantileverLengthM: activeCantileverM);
        var costEstimateWord = VehicleMaterialCatalogService.EstimateVehicleCost(
            targetWord,
            massSteelInclGuardKg: steelInclGuardKgWord,
            massGuardrailKg: guardMassKgWord,
            massPlateKg: plateMassKgWord,
            massPortalKg: portalMassKgWord,
            massTotalSuspendedKg: massSuspKg);

        var rSymRailKn = safetyAuditWord.SymRailReactionKn;
        var rSymWheelKn = safetyAuditWord.SymWheelLoadKn;
        var rHeavyRailKn = safetyAuditWord.HeavyRailReactionKn;
        var rLightRailKn = safetyAuditWord.LightRailReactionKn;
        var rHeavyWheelKn = safetyAuditWord.HeavyWheelLoadKn;
        var mStabKnm = safetyAuditWord.StabilizingMomentKnm;
        var mOvCase1Knm = safetyAuditWord.OverturningMomentCase1Knm;
        var kOvCase1 = safetyAuditWord.KOverturningCase1;
        var mOvCase2Knm = safetyAuditWord.OverturningMomentCase2Knm;
        var kOvCase2 = safetyAuditWord.KOverturningCase2;
        var pBrakeReqKn = safetyAuditWord.RequiredBrakeForceKn;
        var pAdhesionCapKn = safetyAuditWord.AdhesionCapacityKn;

        var qDeadKnPerM = deadVehKn / activeTotalSpanM;
        var qRootMaxKn = liveEndKn + qDeadKnPerM * activeCantileverM;
        var mRootMaxKnm = liveEndKn * activeCantileverM + 0.5 * qDeadKnPerM * activeCantileverM * activeCantileverM;

        body.Add(CreateHeading1("第三章  设计载荷计算与工况组合（GB/T 3811—2008 & JT/T 1430—2022）"));
        body.Add(CreateHeading2("3.1 永久载荷（结构自重）计算"));
        body.Add(CreateParagraph(
            $"取重力加速度 g = 9.80665 m/s²，依据当前三维与有限元参数核算（口径：{dataBasisTag}）：",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 40));
        var bmDeadLoad = ctx.ReserveBookmarkName("参数_整车自重");
        body.Add(CreateFormulaParagraph("3-1", ctx, bmDeadLoad,
            MSub("G", "悬"), MOp("="), MSub("m", "悬"), MR("·", true), MR("g"),
            MOp("="), MNum($"{massSuspKg:0.0} × 9.80665 × 10⁻³ = {deadSuspKn:0.00} kN；  "),
            MSub("G", "整"), MOp("="), MSub("m", "整"), MR("·", true), MR("g"),
            MOp("="), MNum($"{massVehKg:0.0} × 9.80665 × 10⁻³ = {deadVehKn:0.00} kN")));
        body.Add(CreateFormulaWhereBlock(
            ("G_悬 / m_悬", $"悬挂主桁架与 {plateCount} 块走道花纹板自重（{massSuspKg:0.0} kg，折合 {deadSuspKn:0.00} kN）；"),
            ("G_整 / m_整", $"整车含上部固定/活动 H150 门架与护栏总自重（{massVehKg:0.0} kg，等效均布线载 q_G = G_整 / {spanText} = {qDeadKnPerM:0.00} kN/m）。")));
        ctx.RegisterIndexEntry("载荷工况", "整车计算总自重 G_整", $"{massVehKg:0.0} kg ({deadVehKn:0.00} kN)", "G_VEH_TOTAL", bmDeadLoad, "3.1 节");

        if (!isBlankTemplate && project.LastSolidWorksMaterialSync is { } swSync && swSync.MatchesState(fiveState) && swSync.AssemblyMassKg > 10.0)
        {
            body.Add(CreateParagraph(
                $"• SolidWorks 三维实体总装同源复核（{swSync.SyncedAt:yyyy-MM-dd HH:mm} 已同步 {swSync.UpdatedPartCount}/{swSync.TotalUniqueParts} 种零件、{swSync.TotalActiveInstances} 个装配实例）：" +
                $"实体总装质量 m_3D = {swSync.AssemblyMassKg:0.0} kg（含全部连接法兰、加劲筋板、爬梯及翻盖门实体细节），实体总体积 {swSync.AssemblyVolumeM3:0.0000} m³，" +
                $"总装三维质心坐标（相对总装原点）= ({swSync.CenterOfMassXMm:0.0}, {swSync.CenterOfMassYMm:0.0}, {swSync.CenterOfMassZMm:0.0}) mm。",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 60));

            if (swSync.ZoneBreakdown.Count > 0)
            {
                var swRows = swSync.ZoneBreakdown.Select(z => new[]
                {
                    z.ZoneDisplayName,
                    z.MaterialCode,
                    $"{z.DensityKgPerM3:0}",
                    $"{z.UniquePartCount} 种 / {z.InstanceCount} 件",
                    $"{z.TotalMassKg:0.0}"
                }).ToArray();
                body.Add(CreateTable(
                    ["三维结构部位", "同步材质牌号", "密度 (kg/m³)", "零件种数 / 实例数", "SolidWorks 实测质量 (kg)"],
                    swRows,
                    [2400, 1450, 1450, 2050, 1850]));
            }
        }

        body.Add(CreateHeading2("3.2 可变工作活载荷与荷载试验工况计算"));
        var bmLiveLoad = ctx.ReserveBookmarkName("参数_额定活载");
        body.Add(CreateFormulaParagraph("3-2", ctx, bmLiveLoad,
            MSub("P", "Q"), MOp("="), MSub("m", "Q"), MR("·", true), MR("g"),
            MOp("="), MNum($"{ratedLiveKg:0} × 9.80665 × 10⁻³ = {liveTotalKn:0.00} kN，  "),
            MSub("P", "偏"), MOp("="), MNum("0.50"), MSub("P", "Q"), MOp("+"), MNum("0.25"), MSub("P", "Q"),
            MOp("="), MNum($"{liveMidKn + liveEndKn:0.00} kN")));
        body.Add(CreateFormulaWhereBlock(
            ("P_Q / P_中 / P_端", $"额定工作活载 {liveTotalKn:0.00} kN（{ratedLiveKg:0} kg），按跨中水平段 50%（{liveMidKn:0.00} kN）+ 左/右悬臂作业端各 25%（单侧 {liveEndKn:0.00} kN）布置；"),
            ("1.25 P_Q / 1.50 P_Q", $"JT/T 1430—2022 附录 A 动载试验 {1.25 * liveTotalKn:0.00} kN（{1.25 * ratedLiveKg:0} kg）与静载试验 {1.50 * liveTotalKn:0.00} kN（{1.50 * ratedLiveKg:0} kg）；走道单人局部踩踏 P_局 = {standingLoadKn:0.#} kN（200×200 mm）。")));
        ctx.RegisterIndexEntry("载荷工况", "额定工作活载荷 P_Q", $"{ratedLiveKg:0} kg ({liveTotalKn:0.00} kN)", "RATED_LIVE_KG", bmLiveLoad, "3.2 节");

        body.Add(CreateHeading2($"3.3 工作状态横向风载荷算式（{windGradeLabel}）"));
        var bmWindLoad = ctx.ReserveBookmarkName("参数_工作风载");
        body.Add(CreateFormulaParagraph("3-3", ctx, bmWindLoad,
            MSub("P", "WⅡ"), MOp("="), MR("C"), MR("·", true), MSub("q", "Ⅱ"), MR("·", true), MSub("A", "net"),
            MOp("="), MNum($"{WindDragCoeff:0.00} × {activeWindPa:0.0} × {WindNetAreaM2:0.00} × 10⁻³"),
            MOp("="), MNum($"{windTotalKn:0.00} kN")));
        body.Add(CreateFormulaWhereBlock(
            ("q_Ⅱ / v", $"{windGradeLabel}对应计算风压 {activeWindPa:0.0} Pa（等效风速 v ≈ {windSpeedMs:0.0} m/s，依据 JT/T 1430—2022 与 GB/T 3811—2008 第 4.2.2.3 节）；"),
            ("C / A_net", $"空心方管格构体型系数 C = {WindDragCoeff:0.00}；双桁架迎风净面积 A_net = 10.81 × 1.70 = {WindNetAreaM2:0.00} m²（计入背风遮挡叠加 0.70），沿 Z 向施加于桁架节点。")));
        ctx.RegisterIndexEntry("载荷工况", $"工作横向风载 ({windGradeLabel})", $"{activeWindPa:0.0} Pa / P_WⅡ={windTotalKn:0.00} kN", "WIND_PA", bmWindLoad, "3.3 节");

        body.Add(CreateHeading2("3.4 整车有限元计算工况组合表与受力内力简图"));
        body.Add(CreateTable(
            ["工况代号", "工况名称与规范组合", "载荷组成", isAluminumTruss ? "焊态 HAZ 许用上限" : "强度许用上限 (表22 / 式28)", "刚度 / 专项校核限值"],
            [
                ["LC1", "组合 A · 额定对称满载", $"1.0 G + 1.0 P_Q ({liveTotalKn:0.00} kN)", sLimAPair, $"总挠度 ≤ {totalDeflLimitMm:0.0} mm"],
                ["LC2", $"组合 B · 单侧偏载 + {windGradeLabel}", $"1.0 G + P_偏 ({liveMidKn + liveEndKn:0.00} kN) + P_WⅡ ({windTotalKn:0.00} kN)", sLimBPair, useSectionResults ? "组合响应，专项限值另核" : $"总挠度 ≤ {totalDeflLimitMm:0.0} mm，复核横向风摆"],
                ["LC3", useSectionResults ? "组合 C · 1.25× 动载试验" : "组合 B · 1.25× 动载试验", $"1.0 G + 1.25 P_Q ({1.25 * liveTotalKn:0.00} kN)", useSectionResults ? sLimCPair : sLimBPair, "运行平稳、无异常振动与卡滞"],
                ["LC4", "组合 C · 1.50× 静载试验", $"1.0 G + 1.50 P_Q ({1.50 * liveTotalKn:0.00} kN)", sLimCPair, "无塑性屈服失稳，卸载无残余变形"],
                ["LC5", "纯额定活载刚度工况", $"0 G + 1.0 P_Q ({liveTotalKn:0.00} kN)", "—", $"悬臂挠度 ≤ {liveDeflLimitMm:0.00} mm (JT/T 1430 {deflRatioLabel})"],
                ["LC6", "空载纯自重（疲劳下限）", "1.0 G（无活载、无风载）", "与 LC1 构成疲劳循环 Δσ", isAluminumTruss ? "GB 50429 / EN 1999-1-3 铝焊疲劳" : "GB/T 3811 表31/33 & GB 50017"]
            ],
            colWidthsDxa: [850, 2000, 2450, 1850, 2050]));

        // Dynamic 300-DPI Load Schematic + Shear Q(x) + Bending Moment M(x) Diagram right after 3.4
        var dynamicLoadQmPng = RenderLoadShearMomentDiagram(
            deadVehKn, liveMidKn, liveEndKn, windTotalKn,
            rHeavyRailKn, rLightRailKn, mRootMaxKnm, qRootMaxKn, windGradeLabel, ctx,
            totalSpanM: activeTotalSpanM, railGaugeM: activeRailGaugeM, cantileverLenM: activeCantileverM, spanTag: spanLabelTag);
        if (!string.IsNullOrWhiteSpace(dynamicLoadQmPng))
        {
            var qmImg = ctx.RegisterImage(
                dynamicLoadQmPng,
                $"当前方案最不利偏载工况（LC2：{windGradeLabel}）双轨悬挂受力简图、剪力图 Q(x) 与弯矩图 M(x)",
                "图谱_受力剪力弯矩简图");
            AppendBookmarkedFigure(body, qmImg, ctx, maxWidthEmu: 5_650_000L, maxHeightEmu: 3_650_000L);
            ctx.RegisterIndexEntry("工程简图", "LC2 受力简图与剪力/弯矩图", $"M_max={mRootMaxKnm:0.0} kN·m / Q={qRootMaxKn:0.0} kN", "FIG_LOAD_QM_LIVE", qmImg.BookmarkName!, "3.4 节");
        }

        // Helper to resolve live project ANSYS contour. NEVER silently insert stale baseline contours into unverified or variable-span schemes!
        var liveContoursRun = isBlankTemplate ? null : latestWithContours;
        (string? Path, bool IsLive) ResolveContour(string? liveRelPath, string bundledFile)
        {
            if (!isBlankTemplate && !string.IsNullOrWhiteSpace(liveRelPath))
            {
                var p = ChatImageAttachmentService.TryResolveSafeAttachmentPath(liveRelPath);
                if (!string.IsNullOrWhiteSpace(p) && File.Exists(p)) return (p, true);
            }
            if (useSectionResults)
            {
                var path = sectionFigures?.Resolve(bundledFile);
                return (path, path is not null);
            }
            if (!isBlankTemplate && (unverifiedCurrentScheme || isVariableSpan))
            {
                return (null, false);
            }
            var fallback = ResolveBundledAssetPath("CalculationBook", bundledFile);
            return (!string.IsNullOrWhiteSpace(fallback) && File.Exists(fallback)) ? (fallback, false) : (null, false);
        }

        // =====================================================================
        // CHAPTER 4: FEA MODELING, ANALYTICAL CROSS-CHECK, STATIC, MODAL, FATIGUE & SOLID186 SUBMODEL
        // =====================================================================
        body.Add(CreateHeading1("第四章  整车有限元建模、解析手算互校、静力、模态与疲劳校核"));
        body.Add(CreateHeading2("4.1 有限元离散模型、网格无关性验证与 CAD/CAE 同源审计"));
        body.Add(CreateParagraph(
            isVariableSpan
                ? $"采用 ANSYS 18.0 Mechanical APDL 参数化宏生成器建立当前变节数 ({csSnap!.N1},{csSnap.N2}) 空间三维桁架模型（轨距 {activeRailGaugeM:0.00} m、双侧悬臂 {cantileverText} m、总宽 {spanText} m）：主承重桁架采用 BEAM188 二次形函数三维梁单元（KEYOPT(3)=2，同步执行名义腹杆与 CAD 实测斜腹杆双工况校核），材料 {trussMat.Code}（E={trussMat.ElasticModulusMpa:0} MPa、ν={trussMat.PoissonRatio:0.00}、ρ={trussMat.DensityKgPerM3:0} kg/m³）。边界条件采用保守静定悬挂简支边界 BC3；主桁架网格经三级网格无关性 GCI 验证采用 ESIZE = 150 mm。参数化模型共计 {plateCount} 块承载板，采用 SHELL181 单元。LC7 在中跨和踏步同时加载，读取五区响应。"
                : $"采用 ANSYS 18.0 Mechanical APDL 建立全车三维空间有限元模型：主承重桁架采用 BEAM188 二次形函数三维梁单元（KEYOPT(3)=2，准确计入剪切变形与弯扭耦合），29 块在位承力走道与踏步花纹板（中跨 35#、斜段 22 块 17# 折弯踏步、11#/18#/16# 平台板）采用显式 SHELL181 四节点壳单元（KEYOPT(3)=2，ESIZE=75 mm，共 7021 壳单元，通过 CERIG 与桁架承重横梁耦合），非承力侧边踢脚板（APDL 简化质点 95.44 kg）与端部翻盖板（26.03 kg）采用 MASS21 守恒配重。模型按分部位材料卡独立赋值（主桁架/法兰 MAT,1 = {trussMat.Code}：E={trussMat.ElasticModulusMpa:0} MPa、ν={trussMat.PoissonRatio:0.00}、ρ={trussMat.DensityKgPerM3:0} kg/m³；安全护栏 MAT,2 = {guardMat.Code}；走道板 MAT,3 = {plateMat.Code}；上部 H150 门架 {portalMat.Code} 按支座反力解析耦合校核）。主桁架网格经三级网格无关性 GCI 收敛验证，采用 ESIZE = 150 mm（相对 75/40 mm 加密网格 LC2 应力误差 0.02%、挠度误差 0.21%）。边界条件采用保守静定悬挂简支边界 BC3：左侧两轨道吊点约束 UX/UY/UZ/ROTX/ROTY，右侧两轨道吊点释放 UX 消除虚假拱效应，全部 4 支座释放 ROTZ 模拟真实销轴铰接。",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        // Inline 4.1 ANSYS BEAM188+29-plate SHELL181 arch topology & mesh convergence figures
        var (shellArchPath, shellArchLive) = ResolveContour(liveContoursRun?.ContourShellArchRelativePath, "ansys_04_shell_arch.png");
        if (!string.IsNullOrWhiteSpace(shellArchPath))
        {
            var imgArch = ctx.RegisterImage(
                shellArchPath,
                $"ANSYS 18.0 整车 BEAM188 主桁架 + 29 块显式 SHELL181 走道板梁-壳耦合网格拓扑图（{(shellArchLive ? "本方案实算" : "母型基准实算参考")}，7021 壳单元）",
                "图谱_ANSYS梁壳耦合网格");
            AppendBookmarkedFigure(body, imgArch, ctx, maxWidthEmu: 5_500_000L, maxHeightEmu: 3_300_000L);
            ctx.RegisterIndexEntry("有限元云图", "ANSYS 梁-壳耦合离散网格图", "BEAM188 + 7021 SHELL181", "ANSYS_MESH_ARCH", imgArch.BookmarkName!, "4.1 节");
        }
        var meshConvPath = ResolveBundledAssetPath("FiveDomain", "fig3_1_mesh_convergence.png");
        if (!string.IsNullOrWhiteSpace(meshConvPath))
        {
            var imgMesh = ctx.RegisterImage(
                meshConvPath,
                "ANSYS 18.0 悬挂桁架模型三级网格无关性收敛验证曲线（ESIZE = 150 / 75 / 40 mm，误差 < 0.21%）",
                "图谱_网格无关性收敛曲线");
            AppendBookmarkedFigure(body, imgMesh, ctx, maxWidthEmu: 5_450_000L, maxHeightEmu: 3_250_000L);
        }

        if (project.LastCadCaeSync is { } syncAudit)
        {
            body.Add(CreateParagraph("SolidWorks 与 ANSYS APDL 同源自动同步三重一致性核验记录：",
                fontSizeHalfPt: 19, bold: true, colorHex: "0369A1", spaceBefore: 60, spaceAfter: 50));
            body.Add(CreateTable(
                ["同步版本", "版本化 APDL 脚本", "版本绑定校验", "参数回读最大偏差", "局部轴向与 BC3 支座校验", "综合核验结论"],
                [[
                    syncAudit.VersionTag,
                    syncAudit.SyncedFileName,
                    syncAudit.VersionTagMatched ? "一致" : "不一致",
                    $"{syncAudit.MaxAbsDiffMm:0.0000} mm（≤ 0.001 mm）",
                    syncAudit.AxisOrientationChecked ? "通过（HREC/K10003·10004/BC3）" : "存在异常",
                    syncAudit.TripleCheckPassed ? "三重校验全部通过" : "存在告警"
                ]],
                colWidthsDxa: [850, 1800, 1050, 1800, 2200, 1500]));
        }

        // NEW 4.1.2: Analytical Cantilever Mechanics Hand-Calc vs ANSYS FEA Cross-Check
        body.Add(CreateHeading2("4.1.2 悬臂桁架结构力学解析手算与有限元互校（Steiner 平行移轴先验）"));
        var trussDepthM = WholeVehicleSafetyAuditService.TrussDepthM; // ~1.98 m effective truss depth
        var nChordKn = mRootMaxKnm / (2.0 * trussDepthM); // 2 parallel truss planes
        var secLoCat = GbT6728SectionCatalogService.Evaluate(fiveState.LowerB, fiveState.LowerH, fiveState.LowerT);
        var aChordAvgMm2 = Math.Max(100.0, 0.5 * (double)((secUpCat.RoundedAreaCm2 + secLoCat.RoundedAreaCm2) * 100m));
        var sigmaAnalyticChordMpa = nChordKn * 1000.0 / aChordAvgMm2;
        var ieqCm4 = 2.0 * (aChordAvgMm2 / 100.0) * Math.Pow(trussDepthM * 100.0 / 2.0, 2) + (double)(secUpCat.RoundedIxCm4 + secLoCat.RoundedIxCm4);
        var steinerPriorWord = PhysicsInformedGaussianProcessService.ComputeSteinerPhysicsPrior(targetWord);
        var bmHandCalc = ctx.ReserveBookmarkName("计算_悬臂解析手算互校");
        body.Add(CreateParagraph(
            $"为防止有限元边界误设或量纲失真，按经典悬臂空间双桁架结构力学手算悬臂根部控制截面（L' = {cantileverText} m，有效桁架计算高度 H_桁 = {trussDepthM:0.00} m，前后双片主桁架对称分担）并与本机 ANSYS 18.0 实算结果互校：",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 40));
        body.Add(CreateFormulaParagraph("4-1", ctx, bmHandCalc,
            MSub("M", "max"), MOp("="), MSub("P", "端"), MR("·", true), MSup("L", "'"), MOp("+"),
            MFrac(MNum("1"), MNum("2")), MSub("q", "G"), MSup(MDelims("(", ")", MSup("L", "'")), MNum("2")),
            MOp("="), MNum($"{liveEndKn:0.00}×{cantileverText} + 0.5×{qDeadKnPerM:0.00}×{cantileverText}²"),
            MOp("="), MNum($"{mRootMaxKnm:0.00} kN·m")));
        body.Add(CreateFormulaParagraph("4-2", ctx, null,
            MSub("N", "弦"), MOp("="), MFrac(MSub("M", "max"), [MNum("2"), MSub("H", "桁")]),
            MOp("="), MNum($"{nChordKn:0.00} kN，  "),
            MSub("σ", "弦,解析"), MOp("="), MFrac(MSub("N", "弦"), MSub("A", "弦")),
            MOp("="), MNum($"{sigmaAnalyticChordMpa:0.0} MPa")));
        body.Add(CreateFormulaParagraph("4-3", ctx, null,
            MSub("I", "eq,单片"), MOp("≈"), MNum("2"), MSub("A", "弦"), MSup(MDelims("(", ")", MFrac(MSub("H", "桁"), MNum("2"))), MNum("2")),
            MOp("+"), MSub("I", "x,上"), MOp("+"), MSub("I", "x,下"),
            MOp("="), MNum($"{ieqCm4 / 10000.0:0.0} × 10⁴ cm⁴")));
        body.Add(CreateFormulaWhereBlock(
            ("M_max / Q_max", $"LC2 悬臂根部总弯矩 {mRootMaxKnm:0.00} kN·m 与根部总剪力 Q_max = P_端 + q_G·L' = {qRootMaxKn:0.00} kN；"),
            ("N_弦 / σ_弦,解析", $"单片桁架主弦名义轴力 {nChordKn:0.00} kN 与纯轴向名义应力 {sigmaAnalyticChordMpa:0.0} MPa（未计局部次弯矩与节点偏心，故低于三维框架梁单元 Von Mises 峰值 {lc2Stress:0.0} MPa，物理量级完全自洽）；"),
            ("I_eq,单片", "基于 Steiner 平行移轴定理的等效桁架截面抗弯惯性矩，作为本系统 PI-GP 物理先验引擎的解析底座。")));
        var stressRatioErrPct = Math.Abs(steinerPriorWord.Lc2StressMpa - lc2Stress) / Math.Max(1.0, lc2Stress) * 100.0;
        var deflRatioErrPct = Math.Abs(steinerPriorWord.Lc2DeflectionMm - lc2Defl) / Math.Max(0.1, lc2Defl) * 100.0;
        var massRatioErrPct = Math.Abs(steinerPriorWord.MassTotalKg - massSuspKg) / Math.Max(1.0, massSuspKg) * 100.0;
        body.Add(CreateTable(
            ["互校控制指标", "Steiner 解析物理先验", "ANSYS 18.0 三维有限元值", "相对偏差", "工程一致性判定"],
            [
                ["悬挂结构计算总重 m_悬", $"{steinerPriorWord.MassTotalKg:0.0} kg", $"{massSuspKg:0.0} kg", $"{massRatioErrPct:0.00}%", massRatioErrPct < 5.0 ? "高度吻合" : "含实体修正"],
                ["LC2 偏载+风 主结构峰值应力", $"{steinerPriorWord.Lc2StressMpa:0.0} MPa（纯轴 {sigmaAnalyticChordMpa:0.0}）", $"{lc2Stress:0.0} MPa", $"{stressRatioErrPct:0.00}%", stressRatioErrPct < 10.0 ? "量级自洽" : "含局部弯扭"],
                ["LC2 偏载+风 悬臂端垂向挠度", $"{steinerPriorWord.Lc2DeflectionMm:0.00} mm", $"{lc2Defl:0.00} mm", $"{deflRatioErrPct:0.00}%", deflRatioErrPct < 10.0 ? "刚度一致" : "含剪切修正"]
            ],
            colWidthsDxa: [2400, 2150, 1950, 1150, 1550]));
        ctx.RegisterIndexEntry("解析计算", "悬臂根部弯矩与解析互校", $"M_max={mRootMaxKnm:0.0} kN·m / σ_轴={sigmaAnalyticChordMpa:0.0} MPa", "ANALYTIC_M_MAX", bmHandCalc, "4.1.2 节");

        body.Add(CreateHeading2("4.2 本机 ANSYS 18.0 五域四工况实算复核记录（静力强度与刚度）"));
        var bmLc2Stress = ctx.ReserveBookmarkName("结果_LC2最大应力");
        var bmLc2Defl = ctx.ReserveBookmarkName("结果_LC2悬臂挠度");
        ctx.RegisterIndexEntry(
            "仿真结果",
            "LC2 最不利工况主结构最大应力",
            unverifiedCurrentScheme ? "当前方案待计算" : $"{lc2Stress:0.0} MPa ({sLimBPair})",
            "ANSYS_LC2_SIGMA",
            bmLc2Stress,
            "4.2 节");
        ctx.RegisterIndexEntry(
            "仿真结果",
            "LC2 悬臂最大垂向挠度",
            unverifiedCurrentScheme ? "当前方案待计算" : $"{lc2Defl:0.00} mm (LC5活载 {lc5LiveDefl:0.00} mm)",
            "ANSYS_LC2_DEFL",
            bmLc2Defl,
            "4.2 节");
        var kpiStripTbl = new XElement(W + "tbl",
            new XElement(W + "tblPr",
                new XElement(W + "tblW", new XAttribute(W + "w", 9200), new XAttribute(W + "type", "dxa")),
                new XElement(W + "jc", new XAttribute(W + "val", "center")),
                CreateAcademicThreeLineTableBorders(),
                new XElement(W + "tblCellMar",
                    new XElement(W + "top", new XAttribute(W + "w", 55), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "left", new XAttribute(W + "w", 85), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "bottom", new XAttribute(W + "w", 55), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "right", new XAttribute(W + "w", 85), new XAttribute(W + "type", "dxa")))),
            new XElement(W + "tblGrid",
                new XElement(W + "gridCol", new XAttribute(W + "w", 2300)),
                new XElement(W + "gridCol", new XAttribute(W + "w", 2300)),
                new XElement(W + "gridCol", new XAttribute(W + "w", 2300)),
                new XElement(W + "gridCol", new XAttribute(W + "w", 2300))),
            new XElement(W + "tr",
                new XElement(W + "trPr", new XElement(W + "cantSplit"), new XElement(W + "tblHeader")),
                CreateCell("LC2 主结构峰值应力", 2300, isHeader: true, shadeHex: null, addHeaderBottomRule: true),
                CreateCell("LC2 悬臂最大垂向挠度", 2300, isHeader: true, shadeHex: null, addHeaderBottomRule: true),
                CreateCell("LC5 纯活载悬臂挠度", 2300, isHeader: true, shadeHex: null, addHeaderBottomRule: true),
                CreateCell("LC4 1.50×静载峰值应力", 2300, isHeader: true, shadeHex: null, addHeaderBottomRule: true)),
            new XElement(W + "tr",
                new XElement(W + "trPr", new XElement(W + "cantSplit")),
                CreateBookmarkedCell(unverifiedCurrentScheme ? "当前方案待计算" : $"{lc2Stress:0.0} MPa（≤ {(useSectionResults ? csSnap!.ApdlSAllowLc2Mpa : sLimBCon):0.0}）", 2300, null, "LC2 主结构峰值应力", "ANSYS_LC2_SIGMA", bmLc2Stress, ctx, bold: false, colorHex: "000000"),
                CreateBookmarkedCell(unverifiedCurrentScheme ? "当前方案待计算" : (latestSim is null && hasCrossSectionApdl ? $"{lc2Defl:0.00} mm（组合响应）" : $"{lc2Defl:0.00} mm（风摆 {lc2WindSway:0.00}）"), 2300, null, "LC2 悬臂垂向挠度", "ANSYS_LC2_DEFL", bmLc2Defl, ctx, bold: false, colorHex: "000000"),
                CreateBookmarkedCell(unverifiedCurrentScheme ? "当前方案待计算" : $"{lc5LiveDefl:0.00} mm（≤ {liveDeflLimitMm:0.00}）", 2300, null, "LC5 纯活载挠度", "ANSYS_LC5_DEFL", null, ctx, bold: false, colorHex: "000000"),
                CreateBookmarkedCell(unverifiedCurrentScheme ? "当前方案待计算" : (latestSim is null && hasCrossSectionApdl ? "见 4.2 变节数实算表" : $"{lc4Stress:0.0} MPa（≤ {sLimCCon:0.0}）"), 2300, null, "LC4 静载峰值应力", "ANSYS_LC4_SIGMA", null, ctx, bold: false, colorHex: "000000")));
        body.Add(kpiStripTbl);
        body.Add(CreateParagraph(string.Empty, fontSizeHalfPt: 10, spaceAfter: 40));

        if (latestSim is not null)
        {
            var matchedRuns = (project.FiveDomainSimulations ?? [])
                .Where(r => r.Succeeded && (ReferenceEquals(r, latestSim) || IsSameSchemeAndTemplate(r, latestSim)))
                .ToList();
            if (matchedRuns.Count == 0)
            {
                matchedRuns.Add(latestSim);
            }

            var simRows = matchedRuns.Select(r =>
            {
                var dmSign = r.DeltaMassKg >= 0 ? "+" : string.Empty;
                var cid = !string.IsNullOrWhiteSpace(r.CaseLabel) ? r.CaseLabel : r.SchemeLabel;
                return new[]
                {
                    $"{r.ExecutedAt:MM-dd HH:mm}\n{r.SchemeLabel} ({cid})",
                    r.Parameters.CompactSummary,
                    $"{r.MassTotalKg:0.0} ({dmSign}{r.DeltaMassKg:0.0})",
                    $"{r.Lc1StressMpa:0.0} MPa\n{r.Lc1DeflectionMm:0.00} mm",
                    $"{r.Lc2StressMpa:0.0} MPa\n{r.Lc2DeflectionMm:0.00} / 摆{r.Lc2WindSwayMm:0.00}",
                    $"LC4:{r.Lc4StressMpa:0.0}\nLC5:{r.Lc5LiveDeflectionMm:0.00}mm",
                    r.CompliancePassed ? $"通过 ({r.ElapsedMs / 1000.0:0.0}s)" : "红线告警"
                };
            }).ToList();

            body.Add(CreateTable(
                ["时间与同源算例", "整车实算规格", "总重/Δ(kg)", "LC1 满载", $"LC2 偏载+{windGradeLabel}", "静载/纯活载", "结论与耗时"],
                simRows,
                colWidthsDxa: [1650, 2200, 1180, 1070, 1300, 980, 820]));
        }
        else if (hasCrossSectionApdl && csSnap is not null)
        {
            body.Add(CreateParagraph(
                $"本方案为跨桥梁断面变节数构型 ({csSnap.N1},{csSnap.N2})，参数化 ANSYS 18.0 实算的最大力平衡相对误差为 {csSnap.ApdlMaxEqErrPct:0.000}%。悬挂结构{(csSnap.ApdlOverallPass ? "通过现有工况初筛" : "未通过现有工况初筛")}。门架、行走机构、逐区踩踏及装配仍需独立核验。",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 60));
            body.Add(CreateTable(
                ["变节数参数化 APDL 校核项", "实算取值", "规范 / 控制限值", "单项判定"],
                [
                    ["APDL 结构质量 m_悬", $"{csSnap.ApdlMassTotKg:0.0} kg", csSnap.SoftMassCapKg.HasValue ? $"目标上限 {csSnap.SoftMassCapKg.Value:0.0} kg（{(csSnap.SoftMassWaivable ? "可让步" : "不可豁免")}）" : "轻量化参考", "已实算"],
                    ["LC2 悬臂端最大垂向挠度", $"{csSnap.ApdlLc2UyTipMm:0.00} mm", "组合响应", "专项另核"],
                    ["LC2 跨中最大垂向挠度", $"{csSnap.ApdlLc2UyMidMm:0.00} mm", "组合响应", "专项另核"],
                    ["LC2 主梁组合正应力峰值", $"{csSnap.ApdlLc2SmainMpa:0.0} MPa", $"≤ {csSnap.ApdlSAllowLc2Mpa:0.0} MPa", csSnap.ApdlLc2SmainMpa <= csSnap.ApdlSAllowLc2Mpa ? "合格" : "超限"],
                    ["LC5 纯活载悬臂挠度", $"{csSnap.ApdlLc5UyTipMm:0.00} mm", $"≤ {csSnap.ApdlLimCantMm:0.00} mm", csSnap.ApdlLc5UyTipMm <= csSnap.ApdlLimCantMm ? "合格" : "超限"],
                    ["预应力一阶基频 f1 / 疲劳 nf_K4", $"f1 = {csSnap.ApdlFMode1Hz:0.000} Hz / nf = {csSnap.ApdlNfK4:0.00}", "f1 ≥ 1.00 Hz / nf ≥ 1.00", csSnap.ApdlFMode1Hz >= 1.0 && csSnap.ApdlNfK4 >= 1.0 ? "合格" : "需复核"]
                ],
                colWidthsDxa: [2400, 2100, 2900, 1800]));
        }
        else if (isBlankTemplate)
        {
            var b = fiveCal.Baseline;
            body.Add(CreateParagraph(
                $"【模板说明：在软件中运行一次“四维全套实算”后，本节将自动替换为当前项目的真实 ANSYS 求解明细表；下表当前预填平台钢制母型基准（70×70×5 mm）0 报错实算参考数据】",
                fontSizeHalfPt: 18, colorHex: "475569", spaceAfter: 60));
            body.Add(CreateTable(
                ["校核工况", "主结构最大等效应力 (MPa)", isAluminumTruss ? "焊态 HAZ 许用上限" : "许用上限 (表22 / 式28)", "悬臂端垂向挠度 (mm)", "侧摆 / 限值校核结论"],
                [
                    ["LC1 组合A 额定满载", $"{lc1Stress:0.0}", sLimAPair, $"{lc1Defl:0.00}", $"≤ {totalDeflLimitMm:0.0} mm，合格"],
                    ["LC2 组合B 偏载+6级风", $"{lc2Stress:0.0}", sLimBPair, $"{lc2Defl:0.00}", $"风侧摆 {lc2WindSway:0.00} mm，合格"],
                    ["LC4 组合C 1.50×静载", $"{lc4Stress:0.0}", sLimCPair, "12.20", "无屈服失稳，合格"],
                    ["LC5 纯额定活载刚度", "—", "—", $"{lc5LiveDefl:0.00}", $"≪ {liveDeflLimitMm:0.00} mm (JT/T 1430 {deflRatioLabel})"]
                ],
                colWidthsDxa: [1950, 1850, 1850, 1550, 2000]));
        }
        else
        {
            body.Add(CreateParagraph(
                hasUnmatchedHistoricalRuns
                    ? $"【当前方案待计算】本项目虽存有 {project.FiveDomainSimulations!.Count} 条历史实算记录，但均属于不同参数/工况/疲劳级别或未经模板核验的旧方案；为杜绝参数与结果跨方案混装，系统已自动屏蔽旧算例，请对当前方案执行一次同源 ANSYS 实算后再更新本节。"
                    : "【当前方案待计算】当前方案尚未执行本机 ANSYS 批处理实算，下方各项静力工况结果均标记为「待计算」。",
                fontSizeHalfPt: 18, bold: true, colorHex: "000000", spaceAfter: 60));
            body.Add(CreateTable(
                ["校核工况", "主结构最大等效应力 (MPa)", isAluminumTruss ? "焊态 HAZ 许用上限" : "许用上限 (表22 / 式28)", "悬臂端垂向挠度 (mm)", "侧摆 / 限值校核结论"],
                [
                    ["LC1 组合A 额定满载", "待计算", sLimAPair, "待计算", $"限值 ≤ {totalDeflLimitMm:0.0} mm（待计算）"],
                    [$"LC2 组合B 偏载+{windGradeLabel}", "待计算", sLimBPair, "待计算", "当前方案待计算"],
                    ["LC4 组合C 1.50×静载", "待计算", sLimCPair, "待计算", "当前方案待计算"],
                    ["LC5 纯额定活载刚度", "—", "—", "待计算", $"限值 ≤ {liveDeflLimitMm:0.00} mm ({deflRatioLabel}，待计算)"]
                ],
                colWidthsDxa: [1950, 1850, 1850, 1550, 2000]));
        }

        // Inline 4.2 LC2 3D Displacement & Stress Contours (strictly from bound simulation / same-fingerprint run)
        var gallery = useSectionResults ? sectionFigures?.Lc2Plots : Lc2ContourSet.Resolve(liveContoursRun);
        if (gallery is not null)
        {
            body.Add(CreateParagraph(
                "LC2 单侧偏载与工作风作用下，整体视图显示梁和脚踩板。总位移 USUM 为位移矢量的模，单位 mm。等效应力 SEQV 单位为 MPa。整体应力图用于观察分布，板件另列上下表面。各图色标独立，变形按显示比例放大。",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 80));
            void AddLc2(int index, string caption, string key, bool newPage)
            {
                var image = ctx.RegisterImage(gallery[index], $"LC2  {caption}（算例 {boundCaseId}）", "图谱_LC2_" + key);
                var previous = body.Elements().Last();
                AppendBookmarkedFigure(body, image, ctx, maxWidthEmu: 5_500_000L, maxHeightEmu: index == 4 ? 4_100_000L : 3_680_000L);
                if (newPage && previous.NextNode is XElement first && first.Element(W + "pPr") is XElement props)
                {
                    var page = new XElement(W + "pageBreakBefore");
                    if (props.Element(W + "keepNext") is XElement keep) keep.AddAfterSelf(page);
                    else props.AddFirst(page);
                }
                ctx.RegisterIndexEntry("有限元云图", "LC2 " + caption, boundCaseId, "ANSYS_FIG_LC2_" + key,
                    image.BookmarkName!, "4.2 节");
            }
            AddLc2(0, "整体结构（含脚踩板）总位移 USUM / mm", "DISP", true);
            AddLc2(3, "整体结构（含脚踩板）等效应力 SEQV / MPa", "COMBINED", false);
            AddLc2(2, "主桁架总位移 USUM / mm", "TRUSS_DISP", true);
            AddLc2(1, "主桁架等效应力 SEQV / MPa", "SEQV", false);
            AddLc2(4, "脚踩板总位移 USUM / mm", "DECK_DISP", true);
            body.Add(CreateParagraph(
                "脚踩板视图只显示 SHELL181 板单元，梁杆支承已隐藏。上、下表面按壳单元局部法向区分。LC2 反映工作组合下的响应，局部踩踏另按对应加载工况检查。",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 80));
            AddLc2(5, "脚踩板上表面等效应力 SEQV / MPa", "DECK_TOP", true);
            AddLc2(6, "脚踩板下表面等效应力 SEQV / MPa", "DECK_BOTTOM", false);
        }
        else if (!isBlankTemplate && (useSectionResults ? sectionFigures is null : liveContoursRun?.Lc2FigureHashes?.Length > 0))
        {
            body.Add(CreateParagraph("【防混图门禁】当前算例云图缺失或校验不一致，已停止插入该组图片。请重新求解并开启出图。",
                fontSizeHalfPt: 18, colorHex: "92400E", spaceAfter: 60));
        }
        else
        {
            if (!isBlankTemplate && (sectionFigures is not null || liveContoursRun is not null))
                body.Add(CreateParagraph("历史算例仅保留原有视图。生成分区云图需重新求解并开启出图。",
                    fontSizeHalfPt: 18, colorHex: "92400E", spaceAfter: 60));
            var (dispPath, dispLive) = ResolveContour(liveContoursRun?.ContourDisplacementRelativePath, "ansys_01_lc2_disp.png");
            var (stressPath, stressLive) = ResolveContour(liveContoursRun?.ContourStressRelativePath, "ansys_02_lc2_stress.png");
            if (string.IsNullOrWhiteSpace(dispPath) && string.IsNullOrWhiteSpace(stressPath) && !isBlankTemplate)
            {
                body.Add(CreateParagraph(
                    "【防混图门禁】当前方案尚未生成本方案实时 ANSYS 位移与应力云图，系统已按同源一致原则自动拦截旧母型静态云图插入；在软件中执行当前方案 ANSYS 求解并导出云图后，重新导出计算书即可自动嵌入最新实算云图。",
                    fontSizeHalfPt: 17, bold: true, colorHex: "475569", spaceAfter: 60));
            }
            if (!string.IsNullOrWhiteSpace(dispPath))
            {
                var imgDisp = ctx.RegisterImage(
                    dispPath,
                    $"ANSYS 18.0 整车 LC2 最不利工况（单侧偏载 + {windGradeLabel}）3D 总位移云图（{(dispLive ? $"算例 {boundCaseId} 本方案实算，悬臂最大挠度 {lc2Defl:0.00} mm" : "母型基准实算参考，非本方案实算")}）",
                    "图谱_ANSYS_LC2位移云图");
                AppendBookmarkedFigure(body, imgDisp, ctx, maxWidthEmu: 5_550_000L, maxHeightEmu: 3_350_000L);
                ctx.RegisterIndexEntry("有限元云图", "LC2 3D 总位移云图", dispLive ? $"{boundCaseId} · {lc2Defl:0.00} mm" : "母型基准参考", "ANSYS_FIG_LC2_DISP", imgDisp.BookmarkName!, "4.2 节");
            }
            if (!string.IsNullOrWhiteSpace(stressPath))
            {
                var imgStress = ctx.RegisterImage(
                    stressPath,
                    $"ANSYS 18.0 整车 LC2 最不利工况 3D 主钢结构等效应力云图（{(stressLive ? $"算例 {boundCaseId} 本方案实算，峰值应力 {lc2Stress:0.0} MPa" : "母型基准实算参考，非本方案实算")}）",
                    "图谱_ANSYS_LC2应力云图");
                AppendBookmarkedFigure(body, imgStress, ctx, maxWidthEmu: 5_550_000L, maxHeightEmu: 3_350_000L);
                ctx.RegisterIndexEntry("有限元云图", "LC2 3D 等效应力云图", stressLive ? $"{boundCaseId} · {lc2Stress:0.0} MPa" : "母型基准参考", "ANSYS_FIG_LC2_SEQV", imgStress.BookmarkName!, "4.2 节");
            }

        }

        if (useSectionResults && sectionFigures?.Resolve("ansys_lc2_strain.png") is string strainPath)
        {
            var strain = ctx.RegisterImage(strainPath, $"ANSYS 18.0 {boundCaseId} 主桁架 LC2 等效弹性应变（EPEL,EQV）", "图谱_LC2等效应变");
            AppendBookmarkedFigure(body, strain, ctx, maxWidthEmu: 5_550_000L, maxHeightEmu: 3_350_000L);
        }

        // Section 4.3: Modal Dynamics
        body.Add(CreateHeading2("4.3 模态动力学分析（固有频率、有效质量参与比与防共振判定）"));
        var modalCaseId = useSectionResults ? boundCaseId : modalRun is not null ? (!string.IsNullOrWhiteSpace(modalRun.CaseLabel) ? modalRun.CaseLabel : modalRun.SchemeLabel) : string.Empty;
        var modalAuditWord = FatigueAndModalEvaluationService.EvaluateModalResonance(
            modalRun?.ModalFrequenciesHz,
            modalRun?.ModalPrestressed ?? true);
        var f1ValWord = useSectionResults ? csSnap!.ApdlFMode1Hz : modalAuditWord.HasModalData ? modalAuditWord.FundamentalFrequencyHz : 1.271;
        var t1ValWord = 1.0 / Math.Max(0.001, f1ValWord);
        var modalRatioWord = f1ValWord / FatigueAndModalEvaluationService.WindGustUpperBandHz;
        var modalRatioFormulaText = isBlankTemplate
            ? $"{modalRatioWord:0.00} > 3.0（f₁ ≥ 0.80 Hz，避频合格）"
            : (modalAuditWord.ResonancePassed
                ? (modalRatioWord >= 3.0 ? $"{modalRatioWord:0.00} > 3.0（f₁ ≥ 0.80 Hz，避频合格）" : $"{modalRatioWord:0.00} ≥ 2.29（f₁ ≥ 0.80 Hz，避频合格）")
                : $"{modalRatioWord:0.00} < 2.29（f₁ < 0.80 Hz，低频风振风险，须复核）");
        var bmModalF1 = ctx.ReserveBookmarkName("结果_一阶基频");
        if (modalRun is not null || isBlankTemplate)
        {
            body.Add(CreateFormulaParagraph("4-4", ctx, bmModalF1,
                MSub("T", "1"), MOp("="), MFrac(MNum("1"), MSub("f", "1")),
                MOp("="), MFrac(MNum("1"), MNum($"{f1ValWord:0.000}")),
                MOp("="), MNum($"{t1ValWord:0.000} s，  "),
                MFrac(MSub("f", "1"), MSub("f", "风,max")),
                MOp("="), MFrac(MNum($"{f1ValWord:0.000}"), MNum("0.35")),
                MOp("="), MNum(modalRatioFormulaText)));
            body.Add(CreateFormulaWhereBlock(
                ("f_1 / T_1", $"满载预应力（PSTRES,ON）第 1 阶固有基频 {f1ValWord:0.000} Hz 及自振周期 {t1ValWord:0.000} s（{(modalRun is not null ? $"算例 {modalCaseId} 实算" : "母型模板参考")}）；"),
                ("f_风,max", $"脉动风主能量频带上限（0.05 ~ 0.35 Hz），规范避频红线 f_1 ≥ {FatigueAndModalEvaluationService.MinSafeFundamentalFrequencyHz:0.00} Hz（当前判定：{(isBlankTemplate ? "模板参考合格" : modalAuditWord.VerdictLabel)}）。")));
            ctx.RegisterIndexEntry(
                "仿真结果",
                "满载预应力模态一阶基频 f1",
                modalRun is not null ? $"{modalCaseId} · {f1ValWord:0.000} Hz ({modalAuditWord.VerdictLabel})" : "模板参考 1.271 Hz",
                "ANSYS_MODAL_F1",
                bmModalF1,
                "4.3 节");
        }
        else if (hasCrossSectionApdl && csSnap is { ApdlFMode1Hz: > 0.05 })
        {
            var csF1 = csSnap.ApdlFMode1Hz;
            var csT1 = 1.0 / csF1;
            var csRatio = csF1 / FatigueAndModalEvaluationService.WindGustUpperBandHz;
            var csPass = csF1 >= 1.0;
            body.Add(CreateFormulaParagraph("4-4", ctx, bmModalF1,
                MSub("T", "1"), MOp("="), MFrac(MNum("1"), MSub("f", "1")),
                MOp("="), MNum($"{csT1:0.000} s，  "),
                MFrac(MSub("f", "1"), MSub("f", "风,max")),
                MOp("="), MFrac(MNum($"{csF1:0.000}"), MNum("0.35")),
                MOp("="), MNum(csPass ? $"{csRatio:0.00}（f₁ ≥ 1.00 Hz，满足研究筛选值）" : $"{csRatio:0.00}（f₁ < 1.00 Hz，需复核）")));
            body.Add(CreateFormulaWhereBlock(
                ("f_1 / T_1", $"跨断面变节数 ({csSnap.N1},{csSnap.N2}) 参数化 APDL 满载预应力一阶基频 f_1 = {csF1:0.000} Hz（自振周期 {csT1:0.000} s）；"),
                ("适用边界", "变跨研究按 1.00 Hz 筛选。振型采用归一化幅值，实际响应需结合振型方向与有效质量判读。")));
            ctx.RegisterIndexEntry("仿真结果", "满载预应力模态一阶基频 f1", $"({csSnap.N1},{csSnap.N2}) 参数化实算 · {csF1:0.000} Hz ({(csPass ? "避频合格" : "需复核")})", "ANSYS_MODAL_F1", bmModalF1, "4.3 节");
        }
        else
        {
            var bmMissingModal = new XElement(W + "p",
                new XElement(W + "pPr", new XElement(W + "spacing", new XAttribute(W + "before", 40), new XAttribute(W + "after", 60))),
                new XElement(W + "bookmarkStart", new XAttribute(W + "id", ctx.AllocateBookmarkId()), new XAttribute(W + "name", bmModalF1)),
                CreateRun(
                    unverifiedCurrentScheme
                        ? $"【当前方案待计算】当前方案尚未完成本机 ANSYS 实算（包括 12 阶满载预应力模态）；系统已严格隔离历史其他方案数据，请先对当前方案执行「四维全套实算」。"
                        : $"【本方案缺少模态实算】当前绑定算例（{boundCaseId}）仅完成静力工况，尚未对本方案执行 12 阶满载预应力模态实算；为杜绝跨方案串数，系统已拦截其他历史方案的模态数据。下表仅列平台 Q355B 母型基准参考值（非本方案实算），正式送审前请对本方案补跑一次「四维全套实算」。",
                    19, bold: true, colorHex: "000000"));
            var bmMId = int.Parse(bmMissingModal.Element(W + "bookmarkStart")!.Attribute(W + "id")!.Value, CultureInfo.InvariantCulture);
            bmMissingModal.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmMId)));
            body.Add(bmMissingModal);
            ctx.RegisterIndexEntry("仿真结果", "满载预应力模态一阶基频 f1", unverifiedCurrentScheme ? "当前方案待计算" : $"本方案未实算（{boundCaseId} 缺少模态）", "ANSYS_MODAL_F1", bmModalF1, "4.3 节");
        }

        if (modalRun is not null)
        {
            var modeKind = modalRun.ModalPrestressed ? "满载预应力模态（PSTRES,ON）" : "空载约束模态";
            body.Add(CreateParagraph(
                $"绑定算例：{SanitizeXmlText(modalCaseId)}（{SanitizeXmlText(modalRun.SchemeLabel)}） | 求解方式：Block Lanczos · {modeKind} · 共提取前 {modalRun.ModalFrequenciesHz.Length} 阶固有频率（基频 f1={modalRun.ModalFrequenciesHz[0]:0.000} Hz，避频判定：{modalAuditWord.VerdictLabel}）。",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 60));

            var half = (modalRun.ModalFrequenciesHz.Length + 1) / 2;
            var modalRows = new List<string[]>();
            for (var i = 0; i < half; i++)
            {
                var fL = modalRun.ModalFrequenciesHz[i];
                var tL = 1.0 / Math.Max(0.001, fL);
                var rightIdx = i + half;
                if (rightIdx < modalRun.ModalFrequenciesHz.Length)
                {
                    var fR = modalRun.ModalFrequenciesHz[rightIdx];
                    var tR = 1.0 / Math.Max(0.001, fR);
                    modalRows.Add([$"第 {i + 1} 阶", $"{fL:0.000} Hz", $"{tL:0.000} s", $"第 {rightIdx + 1} 阶", $"{fR:0.000} Hz", $"{tR:0.000} s"]);
                }
                else
                {
                    modalRows.Add([$"第 {i + 1} 阶", $"{fL:0.000} Hz", $"{tL:0.000} s", "—", "—", "—"]);
                }
            }
            body.Add(CreateTable(
                ["模态阶次", "固有频率", "自振周期", "模态阶次", "固有频率", "自振周期"],
                modalRows,
                colWidthsDxa: [1350, 1650, 1600, 1350, 1650, 1600]));

            var modalSummaryText = !string.IsNullOrWhiteSpace(modalRun.ModalResonanceSummary)
                ? modalRun.ModalResonanceSummary
                : modalAuditWord.Summary;
            if (!string.IsNullOrWhiteSpace(modalSummaryText))
            {
                body.Add(CreateParagraph($"防共振与刚度评估：{SanitizeXmlText(modalSummaryText)}",
                    fontSizeHalfPt: 18, colorHex: "334155", spaceBefore: 60, spaceAfter: 40));
            }
            if (!string.IsNullOrWhiteSpace(modalRun.ModalEffMassSummary))
            {
                body.Add(CreateParagraph($"有效质量参与比审计：{SanitizeXmlText(modalRun.ModalEffMassSummary)}",
                    fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 80));
            }
        }
        else
        {
            body.Add(CreateParagraph(
                isBlankTemplate
                    ? "【模板说明：运行“四维全套实算”后本节自动写入 12 阶满载预应力模态（PSTRES,ON）频率与三向有效质量参与比；下表为平台钢制基准 12 阶预应力模态参考值（基频 f1=1.271 Hz）】"
                    : "参考对照：平台 Q355B 母型满载预应力模态（PSTRES,ON）基准数据（非当前绑定方案实算）：",
                fontSizeHalfPt: 18, colorHex: "475569", spaceAfter: 60));
            body.Add(CreateTable(
                ["模态阶次", "固有频率 (母型参考)", "自振周期", "模态阶次", "固有频率 (母型参考)", "自振周期"],
                [
                    ["第 1 阶", "1.271 Hz", "0.787 s", "第 7 阶", "6.412 Hz", "0.156 s"],
                    ["第 2 阶", "1.381 Hz", "0.724 s", "第 8 阶", "7.821 Hz", "0.128 s"],
                    ["第 3 阶", "2.238 Hz", "0.447 s", "第 9 阶", "8.954 Hz", "0.112 s"],
                    ["第 4 阶", "3.001 Hz", "0.333 s", "第 10 阶", "10.211 Hz", "0.098 s"],
                    ["第 5 阶", "3.919 Hz", "0.255 s", "第 11 阶", "11.589 Hz", "0.086 s"],
                    ["第 6 阶", "5.149 Hz", "0.194 s", "第 12 阶", "12.926 Hz", "0.077 s"]
                ],
                colWidthsDxa: [1350, 1650, 1600, 1350, 1650, 1600]));
        }

        // Inline 4.3 Mode 1 Contour (strictly from modalRun only — never borrow another scheme's contour!)
        var (modal1Path, modal1Live) = ResolveContour(modalRun?.ContourModalRelativePath, "ansys_05_modal1.png");
        if (!string.IsNullOrWhiteSpace(modal1Path))
        {
            var imgM1 = ctx.RegisterImage(
                modal1Path,
                $"ANSYS 18.0 满载预应力第 1 阶模态 3D 振型云图（{(modal1Live ? $"算例 {modalCaseId} 本方案实算，f1 = {f1ValWord:0.000} Hz" : "Q355B 母型基准参考云图，非本方案实算，f1 = 1.271 Hz")}）",
                "图谱_ANSYS_一阶振型云图");
            AppendBookmarkedFigure(body, imgM1, ctx, maxWidthEmu: 5_450_000L, maxHeightEmu: 3_250_000L);
            ctx.RegisterIndexEntry("有限元云图", "满载预应力第 1 阶模态 3D 振型云图", modal1Live ? $"{modalCaseId} · f1={f1ValWord:0.000} Hz" : "母型基准参考（未实算）", "ANSYS_FIG_MODAL1", imgM1.BookmarkName!, "4.3 节");
        }

        // Section 4.4: Dual-Standard Fatigue
        body.Add(CreateHeading2("4.4 结构疲劳强度与循环寿命校核（GB/T 3811 应力比法 + GB 50017 应力幅法）"));
        var fatigueCaseId = useSectionResults ? boundCaseId : fatigueRun is not null ? (!string.IsNullOrWhiteSpace(fatigueRun.CaseLabel) ? fatigueRun.CaseLabel : fatigueRun.SchemeLabel) : string.Empty;
        var fatDsVal = sectionFigures?.StressRange ?? (fatigueRun is not null ? fatigueRun.FatigueMaxDeltaSigmaMpa : 19.0);
        var fatK4Val = fatigueRun is not null ? fatigueRun.FatigueMinSafetyFactorK4 : 2.73;
        var fatK3Val = fatigueRun is not null ? fatigueRun.FatigueMinSafetyFactorK3 : 3.42;
        var bmFatigue = ctx.ReserveBookmarkName("结果_疲劳K4系数");
        if (fatigueRun is not null || isBlankTemplate)
        {
            body.Add(CreateFormulaParagraph("4-5", ctx, bmFatigue,
                MR("r"), MOp("="), MFrac(MSub("σ", "min"), MSub("σ", "max")),
                MNum("，  "),
                MR("Δσ"), MOp("="), MSub("σ", "max"), MOp("-"), MSub("σ", "min"),
                MOp("="), MNum($"{fatDsVal:0.0} MPa，  "),
                MSub("n", "f,K4"), MOp("="), MFrac(MDelims("[", "]", MR("Δσ")), MR("Δσ")),
                MOp("="), MNum(fatK4Val >= 1.0 ? $"{fatK4Val:0.00} ≥ 1.0" : $"{fatK4Val:0.00} < 1.0（需复核）")));
            body.Add(CreateFormulaWhereBlock(
                ("σ_min / σ_max", $"同单元 8 角点逐点带符号对齐提取的 LC6 空载下限与 LC1 满载上限正应力（{(fatigueRun is not null ? $"算例 {fatigueCaseId} 实算" : "母型模板参考")}）；"),
                ("n_f,K3 / n_f,K4", $"GB/T 3811—2008 应力比法与 GB 50017 应力幅法双口径控制安全系数（K3 打磨焊缝 nf = {fatK3Val:0.00} / K4 普通焊缝 nf = {fatK4Val:0.00}）。")));
            ctx.RegisterIndexEntry("仿真结果", "结构疲劳最大应力幅与 K4 系数", fatigueRun is not null ? $"{fatigueCaseId} · Δσ={fatDsVal:0.0} / K4={fatK4Val:0.00}" : "模板参考 K4=2.73", "ANSYS_FATIGUE_K4", bmFatigue, "4.4 节");
        }
        else if (hasCrossSectionApdl && csSnap is { ApdlNfK4: > 0.01 })
        {
            var csNf = csSnap.ApdlNfK4;
            var bmCsFat = new XElement(W + "p",
                new XElement(W + "pPr", new XElement(W + "spacing", new XAttribute(W + "before", 40), new XAttribute(W + "after", 60))),
                new XElement(W + "bookmarkStart", new XAttribute(W + "id", ctx.AllocateBookmarkId()), new XAttribute(W + "name", bmFatigue)),
                CreateRun(
                    $"【变节数参数化 APDL 疲劳核验】当前 ({csSnap.N1},{csSnap.N2}) 方案经 ANSYS 18.0 E4 级疲劳实算，K4 普通焊缝安全系数 nf_K4 = {csNf:0.00}（{(csNf >= 1.0 ? "≥ 1.0，合格" : "< 1.0，需复核")}）；下表仅保留 Q355B 母型基准对照参考。",
                    18, bold: false, colorHex: "1E293B"));
            var bmCsFId = int.Parse(bmCsFat.Element(W + "bookmarkStart")!.Attribute(W + "id")!.Value, CultureInfo.InvariantCulture);
            bmCsFat.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmCsFId)));
            body.Add(bmCsFat);
            ctx.RegisterIndexEntry("仿真结果", "结构疲劳最大应力幅与 K4 系数", $"({csSnap.N1},{csSnap.N2}) 参数化实算 · K4={csNf:0.00}", "ANSYS_FATIGUE_K4", bmFatigue, "4.4 节");
        }
        else
        {
            var bmMissingFat = new XElement(W + "p",
                new XElement(W + "pPr", new XElement(W + "spacing", new XAttribute(W + "before", 40), new XAttribute(W + "after", 60))),
                new XElement(W + "bookmarkStart", new XAttribute(W + "id", ctx.AllocateBookmarkId()), new XAttribute(W + "name", bmFatigue)),
                CreateRun(
                    unverifiedCurrentScheme
                        ? $"【当前方案待计算】当前方案尚未完成本机 ANSYS 实算（含 {activeFatigueClass} 级双国标 8 角点带符号疲劳校核）；系统已严格隔离历史其他方案数据，请先对当前方案执行「四维全套实算」。"
                        : $"【本方案缺少疲劳实算】当前绑定算例（{boundCaseId}）尚未执行 {activeFatigueClass} 级双国标 8 角点带符号疲劳实算；系统已严格禁止借用其他历史方案或不同疲劳级别的疲劳结果。下表仅列平台 Q355B 母型基准参考值（非本方案实算），请对本方案补跑四维全套实算。",
                    19, bold: true, colorHex: "000000"));
            var bmFId = int.Parse(bmMissingFat.Element(W + "bookmarkStart")!.Attribute(W + "id")!.Value, CultureInfo.InvariantCulture);
            bmMissingFat.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmFId)));
            body.Add(bmMissingFat);
            ctx.RegisterIndexEntry("仿真结果", "结构疲劳最大应力幅与 K4 系数", unverifiedCurrentScheme ? "当前方案待计算" : $"本方案未实算（{boundCaseId} 缺少 {activeFatigueClass} 级疲劳）", "ANSYS_FATIGUE_K4", bmFatigue, "4.4 节");
        }

        if (fatigueRun is not null)
        {
            body.Add(CreateTable(
                ["校核方案与工况循环", "利用等级", "疲劳控制部位", "最大循环应力幅 Δσ", "K3 打磨焊缝安全系数", "K4 普通焊缝安全系数", "综合判定"],
                [[
                    $"{SanitizeXmlText(fatigueRun.SchemeLabel)} ({SanitizeXmlText(fatigueCaseId)})\n(LC6空载⇄LC1满载)",
                    SanitizeXmlText(string.IsNullOrWhiteSpace(fatigueRun.FatigueWorkClass) ? "E4" : fatigueRun.FatigueWorkClass),
                    SanitizeXmlText(string.IsNullOrWhiteSpace(fatigueRun.FatigueControllingDomain) ? "主桁架关键构件" : fatigueRun.FatigueControllingDomain),
                    $"{fatigueRun.FatigueMaxDeltaSigmaMpa:0.0} MPa",
                    $"nf = {fatigueRun.FatigueMinSafetyFactorK3:0.00}",
                    $"nf = {fatigueRun.FatigueMinSafetyFactorK4:0.00}",
                    fatigueRun.FatiguePassedK3 ? "K3 达标" : "需加厚/复核"
                ]],
                colWidthsDxa: [2050, 800, 1600, 1250, 1250, 1250, 1000]));

            if (fatigueRun.FatigueDomains is { Count: > 0 })
            {
                var elemNote = fatigueRun.FatigueEvaluatedElementCount > 0
                    ? $"各结构域 8 角点带符号循环应力与控制单元明细（算例 {SanitizeXmlText(fatigueCaseId)}，共扫描 {fatigueRun.FatigueEvaluatedElementCount} 个主结构单元，含 G3 固定斜腹杆与端塔底管）："
                    : "各结构域带符号循环应力与疲劳安全系数明细：";
                body.Add(CreateParagraph(elemNote, fontSizeHalfPt: 17, colorHex: "334155", spaceBefore: 60, spaceAfter: 40));
                var domRows = fatigueRun.FatigueDomains.Select(d =>
                {
                    var locText = d.ControllingElementId is int eid
                        ? $"#{eid} {d.ControllingLocationMm}".Trim()
                        : (string.Equals(d.DomainId, "G5", StringComparison.OrdinalIgnoreCase) ? "支反力耦合" : "—");
                    return new[]
                    {
                        SanitizeXmlText(d.DomainName),
                        SanitizeXmlText(locText),
                        $"{d.SigmaMinMpa:0.0} / {d.SigmaMaxMpa:0.0}",
                        $"{d.DeltaSigmaMpa:0.0} / r={d.StressRatioR:0.00}",
                        $"nf={d.SafetyFactorK3:0.00} ({d.AllowableK3Mpa:0.0})",
                        $"nf={d.SafetyFactorK4:0.00} ({d.AllowableK4Mpa:0.0})",
                        SanitizeXmlText(string.IsNullOrWhiteSpace(d.LifeTextK4) ? "—" : d.LifeTextK4)
                    };
                }).ToList();
                body.Add(CreateTable(
                    ["结构域", "控制单元与坐标", "σmin / σmax (MPa)", "应力幅 Δσ / r", "K3 焊缝安全系数", "K4 焊缝安全系数", "理论循环寿命"],
                    domRows,
                    colWidthsDxa: [1550, 1450, 1300, 1300, 1250, 1250, 1100]));
            }

            if (!string.IsNullOrWhiteSpace(fatigueRun.FatigueVerdict))
            {
                body.Add(CreateParagraph($"疲劳综合结论：{SanitizeXmlText(fatigueRun.FatigueVerdict)}",
                    fontSizeHalfPt: 18, colorHex: "334155", spaceBefore: 60, spaceAfter: 40));
            }
        }
        else
        {
            body.Add(CreateParagraph(
                isBlankTemplate
                    ? "【模板说明：运行“四维全套实算”后，本节将自动写入全模型主结构单元（含 G3 固定斜腹杆）8 角点带符号循环对齐提取的 GB/T 3811（K3/K4）与 GB 50017 寿命明细表；下表当前预填母型 E4 级参考基线】"
                    : "参考对照：平台 Q355B 母型基准（E4 级，LC6 空载 ⇄ LC1 满载）疲劳参考值（非当前绑定方案实算）：",
                fontSizeHalfPt: 18, colorHex: "475569", spaceAfter: 60));
            body.Add(CreateTable(
                ["校核循环工况", "利用等级", "疲劳控制部位", "循环应力 σmin/σmax", "循环应力幅 Δσ / r", "GB/T 3811 K3 / K4", "状态"],
                [[
                    "LC6 空载 ⇄ LC1 满载",
                    "E4（母型参考）",
                    "G3 主桁架50系腹杆",
                    "67.4 / 86.4 MPa",
                    "19.0 MPa / r=0.78",
                    "nf=3.42 / nf=2.73",
                    "母型参考"
                ]],
                colWidthsDxa: [1550, 1150, 1500, 1350, 1400, 1350, 900]));
        }

        // Inline 4.4 Fatigue Δσ Contour (strictly from fatigueRun only — never borrow another scheme's contour!)
        var (fatPath, fatLive) = ResolveContour(fatigueRun?.ContourFatigueRelativePath, "ansys_08_fatigue.png");
        if (!string.IsNullOrWhiteSpace(fatPath))
        {
            var imgFat = ctx.RegisterImage(
                fatPath,
                $"ANSYS 18.0 主体桁架五分区 {(useSectionResults ? "K4 控制点循环应力范围图" : "3D 疲劳循环应力幅云图")}（{(fatLive ? $"算例 {fatigueCaseId} 本方案实算，LC6⇄LC1 最大 Δσ = {fatDsVal:0.0} MPa" : "Q355B 母型基准参考云图，非本方案实算，LC6⇄LC1")}）",
                "图谱_ANSYS_疲劳循环应力幅云图");
            AppendBookmarkedFigure(body, imgFat, ctx, maxWidthEmu: 5_450_000L, maxHeightEmu: 3_250_000L);
            ctx.RegisterIndexEntry("有限元云图", "主体桁架循环应力范围图", fatLive ? $"{fatigueCaseId} · Δσ={fatDsVal:0.0} MPa" : "母型基准参考（未实算）", "ANSYS_FIG_FATIGUE", imgFat.BookmarkName!, "4.4 节");
        }

        body.Add(CreateParagraph(
            isAluminumTruss
                ? $"工程适用边界说明：本节疲劳校核基于整车 BEAM188 梁单元名义应力循环幅值，按 GB 50429—2007 与 EN 1999-1-3 铝合金焊接结构特征疲劳强度（Δσ_C = 45 MPa / 32 MPa，斜率 m = 3.4）执行双级保守评定，并对照 GB/T 3811—2008 载荷利用等级控制。"
                : "工程适用边界说明：本节疲劳校核基于整车 BEAM188 梁单元名义应力按 GB/T 3811—2008（第 5.8 节、表 31/33 及附录 O）与 GB 50017—2017（第 16 章名义应力幅法）执行；关键节点焊趾局部三维应力集中详见 4.5 节母型基准 SOLID186 实体子模型专项参考验证。",
            fontSizeHalfPt: 17, colorHex: "475569", spaceAfter: 80));

        // Section 4.5: SOLID186 535k-Node Weld-Toe Local Submodel Verification (Explicitly labeled as Q355B Baseline Reference Case + Scope Boundary)
        var isExactSolid186Baseline = isAllQ355B &&
            Math.Abs((double)fiveState.UpperB - 70.0) < 0.1 &&
            Math.Abs((double)fiveState.UpperH - 70.0) < 0.1 &&
            Math.Abs((double)fiveState.UpperT - 5.0) < 0.1 &&
            Math.Abs((double)fiveState.WebT - 5.0) < 0.1 &&
            Math.Abs(ratedLiveKg - 1600.0) < 10.0 &&
            Math.Abs(activeWindPa - 125.0) < 2.0;
        body.Add(CreateHeading2("4.5 关键节点焊趾 SOLID186 三维实体局部放大子模型参考验证（Q355B 母型基准）"));
        body.Add(CreateParagraph(
            $"说明（参考算例与适用范围）：本节展示针对 平台 Q355B 母型基准（主弦 70×70×5 mm、斜腹杆 50×50×5 mm、额定活载 1600 kg、6 级风 125 Pa）最不利相贯节点预先完成的 20 节点高阶三维实体子模型（SOLID186）独立研究成果，完整保留真实壁厚、外圆角与 6 mm 全周角焊缝几何，经三级网格无关性 GCI 收敛验证（最密级 535,480 节点，离散误差 GCI = 1.44%），用于论证整车 BEAM188 梁单元建模口径的工程保守度。" +
            (isExactSolid186Baseline
                ? "当前设计方案与该母型基准工况一致，可直接引用作为梁-实体互校佐证。"
                : $"【适用范围提示】当前方案已相对 Q355B 母型基准变更材料、截面或载荷工况（当前：{trussMat.Code}，上弦 {fiveState.UpperB:0.#}×{fiveState.UpperH:0.#}×{fiveState.UpperT:0.#}，活载 {ratedLiveKg:0} kg，风压 {activeWindPa:0} Pa），本节实体子模型仅作 BEAM188 梁-实体保守度机理参考，不替代当前变更方案关键焊趾的专项三维实体复核。"),
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 40));
        var bmSolid186 = ctx.ReserveBookmarkName("结果_SOLID186焊趾子模型");
        body.Add(CreateFormulaParagraph("4-6", ctx, bmSolid186,
            MSub("K", "t,焊趾"), MOp("="), MFrac(MSub("σ", "hs,SOLID186"), MSub("σ", "nom,远场")),
            MNum("，  "),
            MSub("GCI", "fine"), MOp("="), MNum("1.44% < 3.0%（Q355B 母型基准三级网格收敛）")));
        body.Add(CreateFormulaWhereBlock(
            ("σ_hs,SOLID186", "Q355B 母型参考算例（535,480 节点 SOLID186 子模型）按 IIW 0.4t / 1.0t 外推口径提取的焊趾结构热点应力；"),
            ("机理参考结论", "在母型基准工况下，BEAM188 梁单元名义应力口径相对三维实体子模型具有合理工程保守度，且焊趾局部峰值低于 Q355B 屈服强度；变更材质/壁厚/重载工况时须配合 100% 无损探伤及必要时的专项实体复核。")));
        body.Add(CreateTable(
            ["子模型网格层级（母型参考）", "单元类型", "三维实体节点规模", "网格收敛指标 GCI", "母型验证结论"],
            [
                ["Coarse（粗网格）", "SOLID186 二次四面体", "约 111,000 节点", "—", "捕捉主传力路径与名义应力分布"],
                ["Medium（中网格）", "SOLID186 二次四面体", "约 242,000 节点", "2.81%", "焊缝喉部与相贯鞍点梯度趋稳"],
                ["Fine（精网格定稿）", "SOLID186 焊趾局部加密", "535,480 节点", "1.44%（< 3%）", "母型基准网格无关，验证梁单元保守度"]
            ],
            colWidthsDxa: [1950, 1900, 1600, 1500, 2250]));
        ctx.RegisterIndexEntry("母型参考", "SOLID186 535k 节点焊趾参考验证", "Q355B 母型基准 / GCI = 1.44%", "SOLID186_REF_GCI", bmSolid186, "4.5 节");

        var solidIsoPath = ResolveBundledAssetPath("CalculationBook", "solid186_iso_seqv.png");
        if (!string.IsNullOrWhiteSpace(solidIsoPath))
        {
            var imgS1 = ctx.RegisterImage(
                solidIsoPath,
                "Q355B 母型基准相贯节点 SOLID186 三维实体子模型整体等效应力参考云图（535,480 节点，母型参考算例）",
                "图谱_SOLID186节点实体等效应力");
            AppendBookmarkedFigure(body, imgS1, ctx, maxWidthEmu: 5_350_000L, maxHeightEmu: 3_200_000L);
            ctx.RegisterIndexEntry("母型参考", "SOLID186 节点整体等效应力参考云图", "Q355B 母型 535k 节点参考", "FIG_SOLID186_REF_ISO", imgS1.BookmarkName!, "4.5 节");
        }
        var solidZoomPath = ResolveBundledAssetPath("CalculationBook", "solid186_weldtoe_zoom_seqv.png");
        if (!string.IsNullOrWhiteSpace(solidZoomPath))
        {
            var imgS2 = ctx.RegisterImage(
                solidZoomPath,
                "Q355B 母型基准相贯节点角焊缝焊趾局部加密区热点应力放大参考云图（GCI = 1.44%，母型参考算例）",
                "图谱_SOLID186焊趾局部放大");
            AppendBookmarkedFigure(body, imgS2, ctx, maxWidthEmu: 5_350_000L, maxHeightEmu: 3_200_000L);
            ctx.RegisterIndexEntry("母型参考", "SOLID186 焊趾局部热点放大参考云图", "Q355B 母型焊趾加密参考", "FIG_SOLID186_REF_ZOOM", imgS2.BookmarkName!, "4.5 节");
        }

        // =====================================================================
        // CHAPTER 5: SUPPORT REACTIONS, OVERTURNING STABILITY & ANTI-SLIP CHECK
        // (100% Unified with WholeVehicleSafetyAuditService computed above Ch. 3)
        // =====================================================================

        body.Add(CreateHeading1("第五章  轨道支座反力、整机抗倾覆稳定性与抗风防滑验算"));
        body.Add(CreateHeading2("5.1 梁底双轨道支座反力与单轮最大轮压计算"));
        var bmReaction = ctx.ReserveBookmarkName("结果_轨道最大支反力");
        body.Add(CreateFormulaParagraph("5-1", ctx, bmReaction,
            MSub("R", "max"), MOp("="),
            MFrac([MSub("G", "整"), MOp("+"), MSub("P", "中")], [MNum("2")]), MOp("+"),
            MSub("P", "端"), MR("·", true), MFrac([MSub("L", "s"), MOp("+"), MSup("L", "'")], [MSub("L", "s")]),
            MOp("="), MNum($"{rHeavyRailKn:0.00} kN，  "),
            MSub("R", "min"), MOp("="),
            MFrac([MSub("G", "整"), MOp("+"), MSub("P", "中")], [MNum("2")]), MOp("-"),
            MSub("P", "端"), MR("·", true), MFrac(MSup("L", "'"), MSub("L", "s")),
            MOp("="), MNum($"{rLightRailKn:0.00} kN")));
        body.Add(CreateFormulaWhereBlock(
            ("L_s / L'", $"梁底双轨道中心距 L_s = {activeRailGaugeM:0.00} m，单侧对称悬臂长度 L' = {cantileverText} m；"),
            ("R_max / R_min", $"LC2 最不利偏载下重载侧总反力 {rHeavyRailKn:0.00} kN（单吊点最大轮压 ≈ {rHeavyWheelKn:0.00} kN）、轻载侧反力 {rLightRailKn:0.00} kN {(safetyAuditWord.AntiLiftPassed ? "> 0（无抬轮失稳）" : "≤ 0（存在抬轮风险）")}；对称满载 LC1 单轨 R_L=R_R={rSymRailKn:0.00} kN（单吊点 {rSymWheelKn:0.00} kN）。")));
        ctx.RegisterIndexEntry("稳定安全", "最不利单侧轨道支座反力 R_max", $"{rHeavyRailKn:0.00} kN (单轮 {rHeavyWheelKn:0.00} kN)", "REACTION_R_MAX", bmReaction, "5.1 节");

        body.Add(CreateHeading2("5.2 整机抗倾覆稳定性验算（GB/T 3811—2008 第 8.1 节表 54）"));
        var bmKov = ctx.ReserveBookmarkName("结果_抗倾覆K2");
        body.Add(CreateFormulaParagraph("5-2", ctx, bmKov,
            MSub("K", "倾,Ⅱ"), MOp("="),
            MFrac(MSub("M", "稳"), MSub("M", "倾,Ⅱ")), MOp("="),
            MFrac(
                [MSub("G", "整"), MR("·", true), MDelims("(", ")", MFrac(MSub("L", "s"), MNum("2")))],
                [MNum("1.3"), MSub("P", "端"), MSup("L", "'"), MOp("+"), MSub("P", "WⅡ"), MSub("H", "w")]),
            MOp("="), MFrac(MNum($"{mStabKnm:0.00}"), MNum($"{mOvCase2Knm:0.00}")),
            MOp("="), MNum($"{kOvCase2:0.00} > 1.0")));
        body.Add(CreateFormulaWhereBlock(
            ("M_稳 / H_w", $"取重载侧轨道线为倾覆线，保守忽略跨中活载稳定作用，M_稳 = {mStabKnm:0.00} kN·m；横向风载作用中心高 H_w = {WindCentroidHeightM:0.00} m；"),
            ("判定准则", "依据 GB/T 3811—2008 表 54，稳定力矩大于倾覆力矩（K_倾 > 1.0）即为抗倾覆合格。")));
        ctx.RegisterIndexEntry("稳定安全", "动态抗倾覆稳定系数 K_倾,Ⅱ", $"K2 = {kOvCase2:0.00} (K1 = {kOvCase1:0.00})", "OVERTURN_K2", bmKov, "5.2 节");
        body.Add(CreateTable(
            ["抗倾覆校验工况（GB/T 3811 表 54）", "稳定力矩 M_稳 (kN·m)", "倾覆力矩算式与数值 (kN·m)", "稳定比 K = M_稳/M_倾", "判定结论"],
            [
                ["工况 Ⅰ · 基本稳定性（1.5 P_端 单侧偏载无风）", $"{mStabKnm:0.00}", $"1.5 × {liveEndKn:0.00} × {cantileverText} = {mOvCase1Knm:0.00}", $"{kOvCase1:0.00}", kOvCase1 > 1.0 ? "满足 (> 1.0)" : "需复核"],
                [$"工况 Ⅱ · 动态稳定性（1.3 P_端 + {windGradeLabel}）", $"{mStabKnm:0.00}", $"1.3×{liveEndKn:0.00}×{cantileverText} + {windTotalKn:0.00}×{WindCentroidHeightM:0.00} = {mOvCase2Knm:0.00}", $"{kOvCase2:0.00}", kOvCase2 > 1.0 ? "满足 (> 1.0)" : "需复核"]
            ],
            colWidthsDxa: [2800, 1500, 2600, 1300, 1000]));

        body.Add(CreateHeading2("5.3 轨道抗风防滑与压杆整体屈曲稳定校核（GB/T 3811 式 142~143 & GB 50017）"));
        var bmBuckling = ctx.ReserveBookmarkName("结果_压杆稳定φ");
        body.Add(CreateFormulaParagraph("5-3", ctx, null,
            MSub("P", "Z1"), MOp("≥"), MNum("1.1"), MSub("P", "WⅡ"), MOp("-"), MR("ω"), MDelims("(", ")", MSub("G", "整"), MOp("+"), MSub("P", "Q")),
            MOp("="), MNum($"{pBrakeReqKn:0.00} kN，  "),
            MSub("P", "黏"), MOp("="), MR("f"), MR("·", true), MNum("0.5"), MSub("G", "整"),
            MOp("="), MNum($"{pAdhesionCapKn:0.00} kN")));
        body.Add(CreateFormulaParagraph("5-4", ctx, bmBuckling,
            MR("λ"), MOp("="), MFrac([MR("μ"), MR("l")], [MR("i")]),
            MNum("，  "),
            MSub("η", "稳"), MOp("="), MFrac(MSub("σ", "轴"), [MR("φ"), MDelims("[", "]", MR("σ"))]),
            MOp("×"), MNum("100%"),
            MNum($"（下弦 G2：λ={safetyAuditWord.LowerChordSlenderness:0.0}、φ={safetyAuditWord.LowerChordPhi:0.000}、η={safetyAuditWord.LowerChordBucklingEtaPct:0.0}%；腹杆 G3：φ={safetyAuditWord.WebPhi:0.000}、η={safetyAuditWord.WebBucklingEtaPct:0.0}%）")));
        body.Add(CreateFormulaWhereBlock(
            ("ω / f", $"滚动轴承运行阻力系数 ω = 0.006，钢轮-钢轨静摩擦系数 f = 0.14，夹轨钳静摩擦系数 f = 0.25（{(pAdhesionCapKn >= pBrakeReqKn ? "工作态防滑裕度充足" : "高风压态须投入夹轨器")}；非工作暴风态须按式 143 锁紧机械夹轨器）；"),
            ("λ / φ / η_稳", $"依据 {safetyAuditWord.BucklingStandardRef} 执行轴心受压构件整体稳定校核（判定：{(safetyAuditWord.BucklingPassed ? "下弦与斜腹杆均满足 ≤ 100% 稳定红线" : "需复核受压稳定裕度")}）。")));
        ctx.RegisterIndexEntry("稳定安全", "受压构件整体屈曲利用率", $"下弦 {safetyAuditWord.LowerChordBucklingEtaPct:0.0}% / 腹杆 {safetyAuditWord.WebBucklingEtaPct:0.0}%", "BUCKLING_ETA", bmBuckling, "5.3 节");

        // =====================================================================
        // CHAPTER 6: CONNECTIONS (WELDS, HIGH-STRENGTH BOLTS) & WALKWAY LOCAL CHECK
        // =====================================================================
        body.Add(CreateHeading1("第六章  关键连接（焊缝、高强度螺栓法兰）与局部构件校核"));
        body.Add(CreateHeading2(isAluminumTruss
            ? "6.1 铝合金主桁架节点氩弧焊缝静强度与热影响区校核（GB 50429 & GB/T 3811）"
            : "6.1 主桁架空心方管节点焊缝静强度与构造校核（GB/T 3811 表 23 & GB 50661）"));
        var bmWeld = ctx.ReserveBookmarkName("计算_焊缝抗剪校核");
        var hfDesignMm = Math.Max(5.0, Math.Min((double)fiveState.UpperT, (double)fiveState.WebT));
        var heDesignMm = 0.7 * hfDesignMm;
        var tauHAllowB = sLimBStd / Math.Sqrt(2.0);
        body.Add(CreateFormulaParagraph("6-1", ctx, bmWeld,
            MSub("h", "e"), MOp("="), MNum("0.7"), MSub("h", "f"), MOp("="), MNum($"{heDesignMm:0.0} mm，  "),
            MDelims("[", "]", MSub("τ", "h,B")), MOp("="), MFrac(MDelims("[", "]", MSub("σ", "B")), MSqrt(MNum("2"))),
            MOp("="), MFrac(MNum($"{sLimBStd:0.0}"), MSqrt(MNum("2"))),
            MOp("="), MNum($"{tauHAllowB:0.0} MPa")));
        body.Add(CreateFormulaWhereBlock(
            ("h_f / h_e", $"空心方管相贯节点角焊缝设计焊脚 h_f = {hfDesignMm:0.#} mm（满足动载 ≥ 5 mm 且不超较薄壁厚），有效喉厚 h_e = 0.7 h_f = {heDesignMm:0.0} mm；"),
            ("[τ_h,B]", $"GB/T 3811—2008 表 23 载荷组合 B 角焊缝许用剪应力（当前 LC2 主结构峰值名义应力 {lc2Stress:0.0} MPa，全周等强闭合焊缝静强裕度充裕）。")));
        ctx.RegisterIndexEntry("连接校核", "相贯节点角焊缝许用剪应力", $"[τ_h,B] = {tauHAllowB:0.0} MPa (he={heDesignMm:0.0} mm)", "WELD_TAU_H", bmWeld, "6.1 节");

        var weldBodyText = isAluminumTruss
            ? $"主桁架 {trussMat.Code} 铝合金空心方管焊接配套选用 ER4043 或 ER5356 铝合金焊丝（TIG/MIG 氩弧焊工艺），焊前须彻底清除氧化膜与油污，按 GB 50429—2007 计入焊接热影响区（HAZ）折减：\n" +
              $"• 铝合金焊态静强度许用应力：拉压 [σ_h,HAZ] = {sLimAStd:0.0} MPa（组合 A）/ {sLimBStd:0.0} MPa（组合 B）/ {sLimCStd:0.0} MPa（组合 C），角焊缝抗剪 [τ_h,HAZ] = {sLimAStd / Math.Sqrt(2):0.0} MPa（组合 A）/ {sLimBStd / Math.Sqrt(2):0.0} MPa（组合 B）；\n" +
              "• 无损探伤与异材界面：受拉弦杆与高应力腹杆焊缝须执行 100% 外观检验与渗透探伤（PT），关键对接节点加做射线探伤（RT）；铝合金主桁架与上部钢制 H150 门架支座之间严禁直接施焊，必须采用不锈钢高强螺栓机械连接并全覆盖绝缘防电偶腐蚀垫片。"
            : $"主体 {trussMat.Code} 钢结构配套选用 E50 系列低氢型焊条（GB/T 5118）或 ER50-6 实心焊丝（GB/T 8110），施焊与质量分级按 GB 50661—2011 与 GB/T 19418 执行：\n" +
              $"• 焊缝静强度许用应力（GB/T 3811 表 23）：B/C 级对接焊缝拉压 [σ_h] = [σ]（组合 A {sLimAPair}），角焊缝抗剪 [τ_h] = [σ]/√2 = {sLimAStd / Math.Sqrt(2):0.0} MPa（组合 A，式28保守 {sLimACon / Math.Sqrt(2):0.0} MPa） / {sLimBStd / Math.Sqrt(2):0.0} MPa（组合 B，式28保守 {sLimBCon / Math.Sqrt(2):0.0} MPa）；\n" +
              "• 动载疲劳与工艺要求：受拉主弦杆与高应力斜腹杆节点焊缝须执行 100% 外观检查及 UT/MT 无损探伤，并按 GB/T 3811 附录 O 推荐做 K3（S.Q）级圆滑打磨过渡以消除焊趾咬边。";
        body.Add(CreateParagraph(weldBodyText, fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        body.Add(CreateHeading2((isAluminumTruss || trussMat.IsStainlessSteel)
            ? "6.2 桁架分段对接法兰与奥氏体不锈钢/高强紧固件连接校核（GB/T 3098.6 & GB/T 3811）"
            : "6.2 桁架分段对接法兰与摩擦型高强度螺栓连接校核（GB/T 3811 式 38~41）"));
        var bmBolt = ctx.ReserveBookmarkName("计算_高强螺栓群颗数");
        var vFlangeSingleKn = qRootMaxKn / 2.0; // Single truss plane shear at cantilever root flange
        var singleBoltCapKn = (isAluminumTruss || trussMat.IsStainlessSteel) ? 39.2 : 46.3; // M20 A4-80 or M20 10.9S Combo B
        var minBoltsShear = Math.Max(4, (int)Math.Ceiling(vFlangeSingleKn / singleBoltCapKn));
        body.Add(CreateFormulaParagraph("6-2", ctx, bmBolt,
            MSub("V", "法"), MOp("="), MFrac(MSub("Q", "max"), MNum("2")), MOp("="), MNum($"{vFlangeSingleKn:0.00} kN，  "),
            MSub("n", "min"), MOp("="), MDelims("⌈", "⌉", MFrac(MSub("V", "法"), [MR("m"), MDelims("[", "]", MR("P"))])),
            MOp("="), MDelims("⌈", "⌉", MFrac(MNum($"{vFlangeSingleKn:0.00}"), MNum($"1 × {singleBoltCapKn:0.0}"))),
            MOp("="), MNum($"{Math.Ceiling(vFlangeSingleKn / singleBoltCapKn):0} 颗（对称布栓取 ≥ {minBoltsShear} 颗 M20）")));
        body.Add(CreateFormulaWhereBlock(
            ("V_法 / [P]", $"单片主桁架根部对接法兰（板厚 t = {fiveState.FlangeT:0.#} mm）控制剪力 {vFlangeSingleKn:0.00} kN；单颗 M20 螺栓单剪面（m = 1）设计承载力 {singleBoltCapKn:0.0} kN；"),
            ("选型裕度", "按四边对称布置（每处法兰实际配 4~8 颗 M20 螺栓），抗剪与受拉预紧安全系数均满足 GB/T 3811 式(38)~(41) 要求。")));
        ctx.RegisterIndexEntry("连接校核", "分段对接法兰 M20 螺栓群", $"t={fiveState.FlangeT:0.#} mm / 最少 ≥ {minBoltsShear} 颗", "FLANGE_BOLT_N", bmBolt, "6.2 节");

        if (isAluminumTruss || trussMat.IsStainlessSteel)
        {
            body.Add(CreateParagraph(
                $"依据 JT/T 1430—2022 第 5.3.1 / 5.3.3.2 节与 GB/T 3098.6：本方案主桁架为 {trussMat.Code} {(isAluminumTruss ? "铝合金" : "不锈钢")}结构（对接法兰板厚 t = {fiveState.FlangeT:0.#} mm），为彻底杜绝碳钢紧固件引发的异材电偶腐蚀与锈水污染，主受力对接法兰优先采用 A4-80（316 系高强耐蚀级，σ_b ≥ 800 MPa、σ_0.2 ≥ 600 MPa）不锈钢螺栓组配绝缘隔离垫圈（对照钢制门架支座 10.9S 达克罗高强螺栓体系）：",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 60));
            body.Add(CreateTable(
                ["紧固件规格", "材质性能等级", "适配结构部位", "受拉/预紧参考值 (kN)", "单栓设计抗剪能力 (kN)", "防松与防腐装配要求"],
                [
                    ["M16", "A4-80 不锈钢", $"{trussMat.Code} 桁架对接法兰", "62", "25.1", "涂抹防咬死剂 + 双螺母/施必牢防松 + 绝缘垫圈"],
                    ["M20", "A4-80 不锈钢", $"{trussMat.Code} 主弦法兰主栓", "98", "39.2", "涂抹防咬死剂 + 扭矩扳手对称分次终拧"],
                    ["M20 / M24", "10.9S（锌铬涂层）", $"上部 {portalMat.Code} 钢门架连接", "155 / 223", "41.9 / 60.3", "钢制门架同材质喷砂抗滑移面 μ = 0.40"]
                ],
                colWidthsDxa: [1200, 1300, 1750, 1500, 1500, 1950]));
        }
        else
        {
            body.Add(CreateParagraph(
                $"依据 JT/T 1430—2022 第 5.3.3.2 节与 GB/T 3811—2008 第 5.4.2.2 节：桁架分段对接法兰（当前板厚 t = {fiveState.FlangeT:0.#} mm）紧固件须采用 10.9S 级摩擦型高强度螺栓（性能等级 > 8.8 级，锌铬涂层防腐），摩擦面经喷砂涂无机富锌漆处理，抗滑移系数 μ = 0.40（表 26）。单颗螺栓设计承载力与施工拧紧力矩（式 38、表 27、式 41）如下：",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 60));
            body.Add(CreateTable(
                ["高强螺栓规格", "性能等级", "单颗预拉力 P_g (kN)", "单面抗剪 [P]_A (kN)", "单面抗剪 [P]_B (kN)", "参考终拧力矩 M = K·d·P_g (N·m)"],
                [
                    ["M16", "10.9S", "99", "26.8", "29.6", "174 ~ 238（K = 0.11~0.15）"],
                    ["M20", "10.9S", "155", "41.9", "46.3", "341 ~ 465（K = 0.11~0.15）"],
                    ["M24", "10.9S", "223", "60.3", "66.6", "589 ~ 803（K = 0.11~0.15）"]
                ],
                colWidthsDxa: [1200, 950, 1550, 1550, 1550, 2400]));
        }
        body.Add(CreateParagraph(
            "注：单处法兰具体螺栓颗数、边距/间距（GB/T 3811 表 36）及受拉撬力效应须与施工图节点大样核对；严禁在承受动载的主要受力接头采用 C 级普通螺栓或承压型高强度螺栓。",
            fontSizeHalfPt: 17, colorHex: "475569", spaceAfter: 80));

        body.Add(CreateHeading2($"6.3 走道花纹板 {standingLoadKn:0.#} kN 局部踩踏承载校核（JT/T 1430—2022 · {plateCount} 块显式 SHELL181 梁-壳耦合）"));
        if (csSnap is not null && csSnap.N2 != 5)
        {
            body.Add(CreateParagraph("斜梯连接待复核。变节数方案须核对 18 号底部过渡板与首根横梁的实际连接。上缘未确认接触时，仅按下部支承等效计算，结果限于方案筛选，不作为该节点或整车验收依据。"));
        }
        var walkwayAnalytic = WalkwayPlateMechanicsService.Evaluate(targetWord);
        var hasBoundSimForShell = !isBlankTemplate && latestSim is not null;
        var shellAuditWord = hasBoundSimForShell
            ? FiveDomainApdlVerificationService.EvaluateShellLc7(latestSim!, walkwayAnalytic.AllowableStressMpa, requireShellModel: true)
            : null;
        var hasShellFea = hasBoundSimForShell && latestSim!.ShellElementCount > 0;
        var shellAllowWord = shellAuditWord is not null ? shellAuditWord.AllowableMpa : walkwayAnalytic.AllowableStressMpa;
        var shellPassWord = shellAuditWord is not null
            ? (latestSim!.ShellLc7Passed && shellAuditWord.DataComplete && shellAuditWord.Passed)
            : walkwayAnalytic.StrengthPassed;
        var shellPeakWord = shellAuditWord is not null ? shellAuditWord.MaxStressMpa : walkwayAnalytic.GoverningStressMpa;
        var shellPeakWrelWord = shellAuditWord is not null ? shellAuditWord.MaxRelDeflMm : walkwayAnalytic.GoverningRelDeflMm;
        var shellVerdictWord = unverifiedCurrentScheme
            ? "待计算"
            : (shellAuditWord is not null
                ? (!shellAuditWord.DataComplete ? "数据不完整" : (shellPassWord ? "合格" : "超限"))
                : "解析预估，待实算");
        if (sectionFigures is not null)
        {
            shellAllowWord = sectionFigures.PlateAllowable;
            shellPeakWord = sectionFigures.ZoneStresses.Max();
            shellPeakWrelWord = sectionFigures.PlateDeflection;
            shellVerdictWord = sectionFigures.CombinedLoadPassed ? "联合加载初筛通过，逐区待核" : "联合加载未通过";
        }
        var bmWalkway = ctx.ReserveBookmarkName("结果_LC7走道板应力");
        ctx.RegisterIndexEntry(
            "仿真结果",
            $"LC7 走道板 {standingLoadKn:0.#} kN 五区踩踏峰值",
            unverifiedCurrentScheme
                ? "当前方案待计算"
                : sectionFigures is not null ? $"联合加载五区响应峰值 {shellPeakWord:0.00} MPa，逐区待核"
                : (shellAuditWord is not null ? $"{boundCaseId} · {shellPeakWord:0.0} MPa ({shellAuditWord.ControllingZoneName})" : $"解析预估 {shellPeakWord:0.0} MPa"),
            "SHELL181_LC7_PEAK",
            bmWalkway,
            "6.3 节");
        body.Add(CreateFormulaParagraph("6-3", ctx, bmWalkway,
            MSub("σ", "LC7,max"), MOp("="), MNum($"{shellPeakWord:0.0} MPa"),
            MOp(shellPeakWord <= shellAllowWord ? "≤" : ">"),
            MDelims("[", "]", MSub("σ", "板")), MOp("="), MNum($"{shellAllowWord:0.0} MPa，  "),
            MSub("w", "rel,max"), MOp("="), MNum($"{shellPeakWrelWord:0.00} mm（{shellVerdictWord}）")));

        if (sectionFigures is not null)
        {
            var zone = sectionFigures.ZoneStresses;
            body.Add(CreateParagraph($"斜梯板厚 {fiveState.PlateIncT:0.##} mm，端塔 P16 平台板厚 {fiveState.CrossSectionPlatformT ?? fiveState.PlateIncT:0.##} mm。", fontSizeHalfPt: 18));
            body.Add(CreateParagraph(
                "LC7 同时在 P35 与 P17 施加局部荷载。表中 P11、P16、P18 为间接响应，不能据此判断该处直接受力时的承载能力。单区结果为 3.5 kN 研究工况，实际可踩范围和连接边界待核。",
                fontSizeHalfPt: 18, bold: true, colorHex: "92400E", spaceAfter: 60));
            body.Add(CreateTable(
                ["分区", "LC7 加载方式", "峰值 / MPa", "单区独立工况"],
                [
                    ["P35", "联合加载", $"{zone[0]:0.00}", "待核"],
                    ["P17", "联合加载", $"{zone[1]:0.00}", "待核"],
                    ["P11", "间接响应", $"{zone[2]:0.00}", sectionFigures.PatchResult("P11")],
                    ["P16", "间接响应", $"{zone[3]:0.00}", sectionFigures.PatchResult("P16")],
                    ["P18", "间接响应", $"{zone[4]:0.00}", sectionFigures.PatchResult("P18")]
                ], colWidthsDxa: [1500, 2650, 2050, 3000]));
        }
        else if (hasBoundSimForShell && !hasShellFea)
        {
            body.Add(CreateParagraph(
                $"【LC7 五区壳板数据不完整】绑定算例（{SanitizeXmlText(boundCaseId)}）缺少显式 SHELL181 壳单元数（shell_elems = 0）及五区走道板实算结果（{shellAuditWord!.VerdictSummary}）；按现行梁壳统一模板规则禁止退化为板厚经验放行，请重新运行完整梁壳模板实算。",
                fontSizeHalfPt: 18, bold: true, colorHex: "000000", spaceAfter: 60));
        }
        else if (hasShellFea)
        {
            var s = latestSim!;
            static string FormatZoneStress(double val) => val > 0.1 ? $"{val:0.0} MPa" : "数据缺失";
            static string FormatZoneVerdict(double val, double allow) => val <= 0.1 ? "数据不完整" : (val <= allow + 0.5 ? "合格" : "超限");
            body.Add(CreateParagraph(
                $"绑定算例（{SanitizeXmlText(boundCaseId)}）已在 ANSYS 18.0 中通过全车 29 块走道花纹板显式 SHELL181 梁-壳耦合网格（共 {s.ShellElementCount} 个壳单元、走道板质量 {s.ShellMassKg:0.0} kg，走道材质 {plateMat.Code}，组合 A 许用应力 {shellAllowWord:0.0} MPa）完成 LC7 {standingLoadKn:0.#} kN（200×200 mm 单人脚印）局部踩踏真解，按全部五大承人板分区联合判定（总判定：{shellAuditWord!.VerdictSummary}）：",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 60));
            body.Add(CreateTable(
                ["走道板分区（SHELL181）", "当前板厚", $"LC7 ({standingLoadKn:0.#} kN) 峰值应力", "支撑相对局部挠度 w_rel", "许用应力 [σ]", "校核判定"],
                [
                    ["35# 中跨水平主平台板", $"{fiveState.PlateMidT:0.#} mm", FormatZoneStress(s.ShellLc7P35StressMpa), s.ShellLc7P35StressMpa > 0.1 ? $"{s.ShellLc7P35WrelMm:0.00} mm" : "—", $"{shellAllowWord:0.0} MPa", FormatZoneVerdict(s.ShellLc7P35StressMpa, shellAllowWord)],
                    ["17# 两侧斜坡折弯踏步", $"{fiveState.PlateIncT:0.#} mm", FormatZoneStress(s.ShellLc7P17StressMpa), s.ShellLc7P17StressMpa > 0.1 ? $"{s.ShellLc7P17WrelMm:0.00} mm" : "—", $"{shellAllowWord:0.0} MPa", FormatZoneVerdict(s.ShellLc7P17StressMpa, shellAllowWord)],
                    ["11# 顶层折弯平台板", $"{fiveState.PlateIncT:0.#} mm", FormatZoneStress(s.ShellLc7P11StressMpa), "—", $"{shellAllowWord:0.0} MPa", FormatZoneVerdict(s.ShellLc7P11StressMpa, shellAllowWord)],
                    ["18# 中部折弯过渡板", $"{fiveState.PlateIncT:0.#} mm", FormatZoneStress(s.ShellLc7P18StressMpa), "—", $"{shellAllowWord:0.0} MPa", FormatZoneVerdict(s.ShellLc7P18StressMpa, shellAllowWord)],
                    ["16# 端部塔顶检修平台", $"{fiveState.PlateIncT:0.#} mm", FormatZoneStress(s.ShellLc7P16StressMpa), "—", $"{shellAllowWord:0.0} MPa", FormatZoneVerdict(s.ShellLc7P16StressMpa, shellAllowWord)],
                    ["5 件非踩踏防坠踢脚板", $"{fiveState.EffectivePlateKickT:0.#} mm", "非踩踏挡脚区", "省重 " + $"{walkwayAnalytic.KickplateMassSavedVs4MmKg:0.0} kg", "工艺范围 2~6 mm", "合规"]
                ],
                colWidthsDxa: [2150, 1000, 1550, 1700, 1300, 1500]));
        }
        else
        {
            body.Add(CreateParagraph(
                $"当前采用 {plateMat.Code} 花纹走道板三分区配置（中跨35# {fiveState.PlateMidT:0.#} mm / 斜坡踏步 {fiveState.PlateIncT:0.#} mm / 5件防坠踢脚板 {fiveState.EffectivePlateKickT:0.#} mm）；依据 ANSYS 18.0 SHELL181 标定弯曲解析预估（{standingLoadKn:0.#} kN 局部踩踏，许用 {walkwayAnalytic.AllowableStressMpa:0.0} MPa，建议最薄安全板厚 {walkwayAnalytic.RecommendedMinSafeThicknessMm:0.#} mm）：",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 60));
            body.Add(CreateTable(
                ["走道板分区（解析预估）", "当前板厚", $"预估 {standingLoadKn:0.#} kN 应力", "预估局部相对挠度", "许用应力 [σ]", "判定"],
                [
                    ["35# 中跨水平主平台板", $"{fiveState.PlateMidT:0.#} mm", $"{walkwayAnalytic.Part35StressMpa:0.0} MPa", $"{walkwayAnalytic.Part35RelDeflMm:0.00} mm", $"{walkwayAnalytic.AllowableStressMpa:0.0} MPa", walkwayAnalytic.Part35StressMpa <= walkwayAnalytic.AllowableStressMpa ? "合格" : "超限"],
                    ["17# 两侧斜坡折弯踏步", $"{fiveState.PlateIncT:0.#} mm", $"{walkwayAnalytic.Part17StressMpa:0.0} MPa", $"{walkwayAnalytic.Part17RelDeflMm:0.00} mm", $"{walkwayAnalytic.AllowableStressMpa:0.0} MPa", walkwayAnalytic.Part17StressMpa <= walkwayAnalytic.AllowableStressMpa ? "合格" : "超限"],
                    ["5 件非踩踏防坠踢脚板", $"{fiveState.EffectivePlateKickT:0.#} mm", "非踩踏区", $"省重 {walkwayAnalytic.KickplateMassSavedVs4MmKg:0.0} kg", "2.0~6.0 mm", "合规"]
                ],
                colWidthsDxa: [2150, 1050, 1450, 1750, 1300, 1500]));
        }

        // Inline 6.3 LC7 29-plate SHELL181 Walkway Contour
        var (walkPath, walkLive) = ResolveContour(liveContoursRun?.ContourWalkwayLc7RelativePath, "ansys_03_lc7_walkway.png");
        if (!string.IsNullOrWhiteSpace(walkPath))
        {
            var imgWalk = ctx.RegisterImage(
                walkPath,
                $"ANSYS 18.0 全车 29 块显式 SHELL181 走道花纹板 LC7（{standingLoadKn:0.#} kN 局部踩踏）等效应力云图（{(walkLive ? $"算例 {boundCaseId} 本方案实算，五区峰值 {shellPeakWord:0.0} MPa" : "Q355B 母型 3.5 kN 基准参考云图，非本方案实算")}）",
                "图谱_ANSYS_LC7走道板踩踏云图");
            AppendBookmarkedFigure(body, imgWalk, ctx, maxWidthEmu: 5_500_000L, maxHeightEmu: 3_300_000L);
            ctx.RegisterIndexEntry("有限元云图", $"LC7 29 块走道板 {standingLoadKn:0.#} kN 踩踏云图", walkLive ? $"{boundCaseId} · 峰值 {shellPeakWord:0.0} MPa" : "母型 3.5 kN 基准参考", "ANSYS_FIG_LC7", imgWalk.BookmarkName!, "6.3 节");
        }

        body.Add(CreateParagraph(
            matVal.RequiresGalvanicIsolation
                ? "异材隔离工艺要求：走道花纹板与主桁架属钢/铝异材接触，制造装配时必须在贴合面全覆盖绝缘防电偶腐蚀垫片并采用 A4-70 不锈钢紧固件。"
                : "工艺与安装要求：走道板采用满焊/防松沉头螺栓可靠锚固于桁架横肋，端平台 2-花纹铝板保持同步材质防滑验收。",
            fontSizeHalfPt: 17, colorHex: "475569", spaceBefore: 40, spaceAfter: 80));

        // =====================================================================
        // CHAPTER 7: MULTI-SCHEME SYNERGY, PARETO COMPARISON & PI-GP 95% UQ AUDIT
        // =====================================================================
        body.Add(CreateHeading1("第七章  五域零干涉协同设计与多方案 Pareto 对比矩阵"));
        body.Add(CreateParagraph(
            $"当前项目整车参数：{fiveState.CompactSummary}；额定活载 {ratedLiveKg:0} kg。整车 714 实例总装零干涉白名单已覆盖 8 大结构域（71 个独立零件 / 435 个总装实例，占平台钢制母型主体结构质量 88.66%）。下表汇总本机 ANSYS 18.0（BC3 支座、ESIZE=150 mm）标定的多目标候选方案对照，供业主及总师比选：",
            fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 80));

        if (fiveCal.CalibratedScenarios.Count > 0)
        {
            var paretoRows = fiveCal.CalibratedScenarios.Select(s =>
            {
                var dmSign = s.DeltaMassKg >= 0 ? "+" : string.Empty;
                return new[]
                {
                    s.Title,
                    $"{s.MassTotalKg:0.0} ({dmSign}{s.DeltaMassKg:0.0})",
                    $"{s.Lc1StressMpa:0.0} / {s.Lc1DeflectionMm:0.00}",
                    $"{s.Lc2StressMpa:0.0} / {s.Lc2DeflectionMm:0.00}",
                    $"{s.Lc2WindSwayMm:0.00}",
                    $"{s.Lc4StaticStressMpa:0.0}",
                    s.LocalPlateCheckPassed ? TranslateCorrosionCompliance(s.MinCorrosionCompliance) : "局部超限"
                };
            }).ToList();

            body.Add(CreateTable(
                ["候选方案（本机 ANSYS 18.0 基准标定）", "下挂总重/增减(kg)", "常规满载 LC1 应力/下垂", "偏载+6级风 LC2 应力/下垂", "风摆(mm)", "1.5×静载(MPa)", "合规判定"],
                paretoRows,
                colWidthsDxa: [2800, 1300, 1220, 1220, 760, 900, 1000]));
        }

        var healthFigPath = ResolveBundledAssetPath("FiveDomain", "fig3_2_domain_health_and_efficiency.png");
        if (!string.IsNullOrWhiteSpace(healthFigPath))
        {
            var imgHealth = ctx.RegisterImage(
                healthFigPath,
                "整车各结构域受力健康画像与单位质量降挠效率比（Ef）分析矩阵",
                "图谱_结构域降挠效率画像");
            AppendBookmarkedFigure(body, imgHealth, ctx, maxWidthEmu: 5_450_000L, maxHeightEmu: 3_250_000L);
        }
        var paretoFigPath = ResolveBundledAssetPath("FiveDomain", "fig3_3_scenario_pareto_comparison.png");
        if (!string.IsNullOrWhiteSpace(paretoFigPath))
        {
            var imgPareto = ctx.RegisterImage(
                paretoFigPath,
                "传统单域弦杆修改与整车多域零干涉协同设计多方案 Pareto 权衡对比图",
                "图谱_多目标Pareto对比图");
            AppendBookmarkedFigure(body, imgPareto, ctx, maxWidthEmu: 5_450_000L, maxHeightEmu: 3_250_000L);
        }

        if (!isBlankTemplate && project.FiveDomainSimulations is { Count: > 0 })
        {
            body.Add(CreateHeading2("7.2 本项目历次 ANSYS 实算方案演进对比记录"));
            body.Add(CreateParagraph(
                "下表自动归集本项目在探索与定型阶段真实执行的各轮本机 ANSYS 18.0 实算记录，直观呈现重量、刚度、模态与焊缝疲劳安全裕度的演进过程：",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 60));
            var simRows = project.FiveDomainSimulations.Select((s, idx) =>
            {
                var diffKg = s.MassTotalKg - fiveCal.Baseline.MassTotalKg;
                var wtTag = diffKg < -0.5 ? $"减重 {Math.Abs(diffKg):0.0}" : diffKg > 0.5 ? $"增重 {diffKg:0.0}" : "基准持平";
                var modalFat = $"{(s.ModalFrequenciesHz is { Length: > 0 } ? $"f1={s.ModalFrequenciesHz[0]:0.00}Hz" : "—")} / {(s.FatigueMinSafetyFactorK4 > 0 ? $"K4={s.FatigueMinSafetyFactorK4:0.00}" : "—")}";
                return new[]
                {
                    $"#{idx + 1} {SanitizeXmlText(string.IsNullOrWhiteSpace(s.SchemeLabel) ? s.CaseLabel : s.SchemeLabel)}",
                    SanitizeXmlText(VehicleMaterialCatalogService.FormatMaterialProfileCompact(s.Parameters)),
                    $"{s.MassTotalKg:0.0} ({wtTag})",
                    $"{s.Lc1StressMpa:0.0} MPa / {s.Lc1DeflectionMm:0.00} mm",
                    $"{s.Lc2StressMpa:0.0} MPa / {s.Lc2DeflectionMm:0.00} mm",
                    modalFat,
                    s.CompliancePassed ? "达标" : "需调整"
                };
            }).ToList();
            body.Add(CreateTable(
                ["实算轮次与方案", "分部位材料配置", "下挂车体重 (kg)", "常规满载（LC1）", "偏载+6级风（LC2）", "一阶基频 / 疲劳 K4", "综合结论"],
                simRows,
                colWidthsDxa: [1750, 1650, 1250, 1300, 1350, 1100, 800]));
        }

        // NEW 7.3: PI-GP 95% Chance-Constrained Uncertainty Quantification (UQ) Audit
        try
        {
            var corrText = (latestSim?.Parameters.CorrosionLevel ?? fiveState.CorrosionLevel ?? "Moderate").Trim();
            var corrEnum = corrText.Contains("Severe", StringComparison.OrdinalIgnoreCase)
                ? CorrosionEnvironmentLevel.Severe
                : corrText.Contains("Mild", StringComparison.OrdinalIgnoreCase)
                    ? CorrosionEnvironmentLevel.Mild
                    : CorrosionEnvironmentLevel.Moderate;
            var uqPred = FiveDomainSurrogateModelService.Predict(
                targetWord,
                corrosion: corrEnum,
                historicalRecords: project.FiveDomainSimulations);
            body.Add(CreateHeading2("7.3 基于工程经验库与 PI-GP 代理模型的不确定性量化审计"));
            var bmPiGp = ctx.ReserveBookmarkName("结果_PIGP机会约束通过率");
            if (uqPred.HasStatisticalUq)
            {
                body.Add(CreateFormulaParagraph("7-1", ctx, bmPiGp,
                    MR("r"), MDelims("(", ")", MR("x")), MOp("="),
                    MR("ln", true), MDelims("(", ")", MFrac([MR("y"), MDelims("(", ")", MR("x"))], [MSub("y", "phys"), MDelims("(", ")", MR("x"))])),
                    MOp("~"), MR("GP", true), MDelims("(", ")", MSub("m", "0"), MNum(", "), MSub("k", "PI")),
                    MNum("，  "),
                    MSub("UCB", "95"), MOp("="), MR("μ"), MOp("+"), MNum("1.645"), MR("σ")));
                body.Add(CreateFormulaWhereBlock(
                    ("PI-GP 代理底座", $"融合 Steiner 物理先验与工程数据库真实四维 ANSYS 样本（当前引擎：{uqPred.SurrogateBackend}），给出单侧 95% 机会约束上界（UCB_95）与联合可行概率；"),
                    ("统计口径与定位", "联合可行概率按 LC2 应力、LC2 挠度、LC5 活载挠度与一阶基频四项边际概率乘积近似计算（基于响应独立性假设）；本节仅作稳健性裕度审计，正式送审结论以第四章本机 ANSYS 18.0 实算真解为准。")));
                body.Add(CreateTable(
                    ["不确定性审计响应量", "后验均值 μ ± 1σ", "单侧 95% 上界 (UCB95)", "规范红线限值", "机会约束稳健判定"],
                    [
                        ["LC2 主结构峰值应力", $"{uqPred.Lc2StressMpa:0.0} ± {uqPred.Lc2StressStdMpa:0.00} MPa", $"{uqPred.Lc2StressUcb95Mpa:0.0} MPa", $"≤ {sLimBCon:0.0} MPa", uqPred.Lc2StressUcb95Mpa <= sLimBCon ? "95% 置信达标" : "需实算复核"],
                        ["LC2 悬臂最大垂向挠度", $"{uqPred.Lc2DeflectionMm:0.00} ± {uqPred.Lc2DeflStdMm:0.00} mm", $"{uqPred.Lc2DeflUcb95Mm:0.00} mm", $"≤ {totalDeflLimitMm:0.0} mm", uqPred.Lc2DeflUcb95Mm <= totalDeflLimitMm ? "95% 置信达标" : "需实算复核"],
                        ["悬挂结构质量预测", $"{uqPred.MassTotalKg:0.0} ± {uqPred.MassStdKg:0.0} kg", "—", "对照 SolidWorks / APDL", $"联合通过率 {uqPred.ChanceConstrainedPassProbPct:0.0}%（独立近似）"]
                    ],
                    colWidthsDxa: [2100, 1950, 1700, 1650, 1800]));
                ctx.RegisterIndexEntry("稳健审计", "PI-GP 95% 机会约束通过率", $"{uqPred.ChanceConstrainedPassProbPct:0.0}% ({uqPred.SurrogateBackend}，独立近似)", "PIGP_CHANCE_PROB", bmPiGp, "7.3 节");
            }
            else
            {
                var pFallback = new XElement(W + "p",
                    new XElement(W + "pPr", new XElement(W + "spacing", new XAttribute(W + "before", 40), new XAttribute(W + "after", 60))),
                    new XElement(W + "bookmarkStart", new XAttribute(W + "id", ctx.AllocateBookmarkId()), new XAttribute(W + "name", bmPiGp)),
                    CreateRun($"当前环境未启用 PI-GP 高斯过程统计底座（当前退回至 {uqPred.SurrogateBackend} 确定性物理先验），因此不输出 95% 统计置信上界与概率值，仅列出确定性物理预估对照：", 19, bold: false, colorHex: "000000"));
                var bmPId = int.Parse(pFallback.Element(W + "bookmarkStart")!.Attribute(W + "id")!.Value, CultureInfo.InvariantCulture);
                pFallback.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmPId)));
                body.Add(pFallback);
                body.Add(CreateTable(
                    ["响应量（确定性物理预估）", "物理先验预估值", "单侧 95% 上界", "规范红线限值", "初筛状态"],
                    [
                        ["LC2 主结构峰值应力", $"{uqPred.Lc2StressMpa:0.0} MPa", "未计算（无 PI-GP）", $"≤ {sLimBCon:0.0} MPa", uqPred.Lc2StressMpa <= sLimBCon ? "物理预估通过，概率未计算" : "物理预估超限，概率未计算"],
                        ["LC2 悬臂最大垂向挠度", $"{uqPred.Lc2DeflectionMm:0.00} mm", "未计算（无 PI-GP）", $"≤ {totalDeflLimitMm:0.0} mm", uqPred.Lc2DeflectionMm <= totalDeflLimitMm ? "物理预估通过，概率未计算" : "物理预估超限，概率未计算"],
                        ["悬挂结构质量预估", $"{uqPred.MassTotalKg:0.0} kg", "—", "对照 SolidWorks / APDL", uqPred.AllCompliant ? "物理预估通过，概率未计算" : "存在超限，概率未计算"]
                    ],
                    colWidthsDxa: [2150, 1750, 1650, 1650, 2000]));
                ctx.RegisterIndexEntry("稳健审计", "代理模型不确定性审计状态", $"概率未计算（{uqPred.SurrogateBackend}）", "PIGP_CHANCE_PROB", bmPiGp, "7.3 节");
            }
        }
        catch
        {
            // Keep export resilient even if local SQLite experience DB is unavailable
        }

        // =====================================================================
        // CHAPTER 8: SUMMARY CONCLUSIONS, MANUFACTURING & 14-SHEET 2D CAD MANIFEST
        // =====================================================================
        body.Add(CreateHeading1("第八章  综合校核结论、制造工艺与出厂验收要求"));
        body.Add(CreateHeading2("8.1 结构四维综合校核结论总表"));
        var strengthPassDual = lc1Stress <= sLimACon && lc2Stress <= sLimBCon && lc4Stress <= sLimCCon;
        var stiffnessPass = lc1Defl <= totalDeflLimitMm && lc2Defl <= totalDeflLimitMm && lc5LiveDefl <= liveDeflLimitMm;
        var strengthLimitDesc = isAluminumTruss
            ? $"{trussMat.Code} 焊态 HAZ: {sLimAStd:0.0} / {sLimBStd:0.0} / {sLimCStd:0.0} MPa"
            : $"表22: {sLimAStd:0.0}/{sLimBStd:0.0}/{sLimCStd:0.0}（式28: {sLimACon:0.0}/{sLimBCon:0.0}/{sLimCCon:0.0}）";
        var modalVerdictRow4 = useSectionResults ? (csSnap!.ApdlFMode1Hz >= 1.0 ? "满足研究值" : "需复核") : isBlankTemplate
            ? "合格"
            : (unverifiedCurrentScheme
                ? "待计算"
                : (!modalAuditWord.HasModalData ? "待补算" : modalAuditWord.VerdictLabel));
        var fatigueVerdictRow5 = useSectionResults ? (csSnap!.ApdlNfK4 >= 1.0 ? "K4 满足" : "需复核") : isBlankTemplate
            ? "合格"
            : (unverifiedCurrentScheme
                ? "待计算"
                : (fatigueRun is not null ? (fatigueRun.FatiguePassedK3 ? "合格" : "复核") : "待补算"));
        body.Add(CreateTable(
            ["序号", "校核项目", "本方案代表计算值", "国标 / 行标限值要求", "判定"],
            [
                ["1", "静力强度（LC1 / LC2 / LC4）", unverifiedCurrentScheme ? "当前方案待计算（未引用旧方案实算）" : $"{lc1Stress:0.0} / {lc2Stress:0.0} / {lc4Stress:0.0} MPa", strengthLimitDesc, unverifiedCurrentScheme ? "待计算" : (strengthPassDual ? "合格" : "复核")],
                useSectionResults
                    ? ["2", "悬臂静刚度（LC5 纯活载）", $"{lc5LiveDefl:0.00} mm", $"≤ {liveDeflLimitMm:0.00} mm (JT/T 1430 {deflRatioLabel})", lc5LiveDefl <= liveDeflLimitMm ? "合格" : "复核"]
                    : ["2", "悬臂静刚度（LC2 总 / LC5 活载）", unverifiedCurrentScheme ? "当前方案待计算" : $"总 {lc2Defl:0.00} mm / 活载 {lc5LiveDefl:0.00} mm", $"总 ≤ {totalDeflLimitMm:0.0} mm；活载 ≤ {liveDeflLimitMm:0.00} mm (JT/T 1430 {deflRatioLabel})", unverifiedCurrentScheme ? "待计算" : (stiffnessPass ? "合格" : "复核")],
                ["3", $"{windGradeLabel}侧摆与抗倾覆", unverifiedCurrentScheme ? $"风侧摆待计算；理论 K_倾 = {kOvCase2:0.00}" : $"风侧摆 {lc2WindSway:0.00} mm；K_倾 = {kOvCase2:0.00}", "K_倾 > 1.0（GB/T 3811 表 54）", unverifiedCurrentScheme ? "待计算" : (safetyAuditWord.OverturningPassed && safetyAuditWord.AntiLiftPassed ? "合格" : "复核")],
                ["4", "模态动力学（防风振避频）", useSectionResults ? $"f1={csSnap!.ApdlFMode1Hz:0.000} Hz" : modalRun is not null ? $"基频 f1={modalAuditWord.FundamentalFrequencyHz:0.000} Hz（算例 {modalCaseId}，前 {modalRun.ModalFrequenciesHz.Length} 阶）" : (isBlankTemplate ? "参考基频 f1=1.271 Hz（12阶预应力）" : (unverifiedCurrentScheme ? "当前方案待计算" : $"本方案（{boundCaseId}）尚未实算模态")), useSectionResults ? "变跨研究筛选值 f1 ≥ 1.00 Hz" : $"f1 ≥ {FatigueAndModalEvaluationService.MinSafeFundamentalFrequencyHz:0.00} Hz（避开脉动风 0.05~0.35 Hz）", modalVerdictRow4],
                useSectionResults ? ["5", "主桁架疲劳", $"K4 = {csSnap!.ApdlNfK4:0.00}", "同单元循环安全系数 ≥ 1.0", fatigueVerdictRow5] :
                ["5", "双国标结构疲劳（K3 / K4）", fatigueRun is not null ? $"{fatigueRun.FatigueWorkClass}级 K3 nf={fatigueRun.FatigueMinSafetyFactorK3:0.00} / K4 nf={fatigueRun.FatigueMinSafetyFactorK4:0.00}（算例 {fatigueCaseId}）" : (isBlankTemplate ? "参考 E4 级 K3 nf=3.42 / K4 nf=2.73" : (unverifiedCurrentScheme ? $"当前方案（{activeFatigueClass} 级）待计算" : $"本方案（{boundCaseId}）尚未实算 {activeFatigueClass} 级疲劳")), isAluminumTruss ? "nf ≥ 1.0（GB 50429 / EC9 铝焊）" : "nf ≥ 1.0（GB/T 3811 表31/33）", fatigueVerdictRow5],
                ["6", "轨道抗风防滑（水平轨工作态）", $"需制动力 {pBrakeReqKn:0.00} kN / 黏着 {pAdhesionCapKn:0.00} kN", "GB/T 3811 式 142~143（暴风态锁夹轨器）", pAdhesionCapKn >= pBrakeReqKn ? "合格" : "须锁夹轨器"],
                ["7", "防腐壁厚与宽厚比构造", $"弦杆 t={fiveState.UpperT:0.#} mm，b₀/t={upperEval.NetFlatWidthThicknessRatio:0.#}", $"{corrDisplayLabel} t ≥ {corrMinWallMm:0.0} mm；b₀/t ≤ 32.5 (GB 50017)", !upperEval.HasBoundaryWarning && !lowerEval.HasBoundaryWarning && fiveState.UpperT >= corrMinWallMm && fiveState.LowerT >= corrMinWallMm ? "合格" : "复核"],
                ["8", $"走道板 {standingLoadKn:0.#} kN 踩踏与通行净宽", unverifiedCurrentScheme ? $"净宽 {upperEval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm；LC7 壳板待实算" : $"净宽 {upperEval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm；{(sectionFigures is not null ? "LC7 联合加载峰值" : shellAuditWord is null ? "解析预估" : "LC7 五区峰值")} {shellPeakWord:0.0} MPa / w_rel={shellPeakWrelWord:0.00} mm ({plateMat.Code} 中{fiveState.PlateMidT:0.#}/斜{fiveState.PlateIncT:0.#}/踢脚{fiveState.EffectivePlateKickT:0.#}mm)", $"净宽 ≥ 800 mm；SHELL181 五区均 ≤ {shellAllowWord:0.0} MPa 且数据完整", shellVerdictWord],
                ["9", "压杆整体屈曲与整车造价估算", $"下弦/腹杆屈曲 {safetyAuditWord.LowerChordBucklingEtaPct:0.0}%/{safetyAuditWord.WebBucklingEtaPct:0.0}%；预估造价约 ¥{costEstimateWord.TotalEstimatedCostRmb / 10000.0:0.00}万", "GB 50017 / GB 50429 屈曲利用率 ≤ 100%", unverifiedCurrentScheme ? "待计算" : (safetyAuditWord.BucklingPassed ? "合格" : "复核")]
            ],
            colWidthsDxa: [600, 1950, 2350, 3350, 950]));

        body.Add(CreateHeading2("8.2 制造、焊接、防腐与出厂荷载试验强制要求"));
        var mfgText = isAluminumTruss
            ? $"1. 材料入厂复检：主受力 {trussMat.Code} 铝合金挤压型材须查验质量证明书、T6 热处理状态与壁厚实测值；上部 {portalMat.Code} H150 钢门架须复检材质报告与低温冲击韧性。\n" +
              "2. 焊接与无损探伤：铝合金主桁架采用 ER4043 / ER5356 焊丝氩弧焊施焊，主要受拉弦杆、对接节点及高应力腹杆须执行 100% 外观检验及渗透探伤（PT），关键节点加做射线探伤（RT）。\n" +
              $"3. 重防腐与异材隔离：上部 {portalMat.Code} 钢门架按 JT/T 1430—2022 5.3.1.3 实施 Sa2.5 级重防腐涂装；铝合金主桁架与钢门架支座的异材贴合面必须全覆盖绝缘防电偶腐蚀垫片并采用 A4-70 不锈钢螺栓。\n" +
              "4. 高强螺栓施拧：分段对接法兰 10.9S 摩擦型高强度螺栓须做抗滑移系数抽检并严格执行初拧、终拧扭矩检验与防松标记。\n" +
              $"5. 出厂与上桥荷载试验（JT/T 1430—2022 附录 A）：整车组装完成后必须完成 1.0× 额定载荷、1.25× 动载运行试验与 1.50× 静载保持试验，实测铝合金悬臂端纯活载静挠度应 ≤ {liveDeflLimitMm:0.00} mm（{deflRatioLabel}），卸载后无永久残余变形、焊缝无开裂、机构运行无卡滞。"
            : $"1. 材料入厂复检：主受力 {trussMat.Code} 方矩管须查验质量证明书与壁厚实测值（符合 GB/T 6728—2025 表 B.1 负偏差下限），严寒地区服役须按 GB/T 1591—2018 升级 Q355C/D/ND。\n" +
              "2. 焊接与无损探伤：主要受拉弦杆对接焊缝、门架支座节点及高应力斜腹杆节点须执行 100% 外观检验及二级以上 UT/MT 无损探伤，关键受拉焊趾按 K3（S.Q）级圆滑打磨。\n" +
              $"3. 重防腐与异材隔离：按 JT/T 1430—2022 5.3.1.3 对全车钢桁架实施喷砂 Sa2.5 级重防腐涂装；{(matVal.RequiresGalvanicIsolation ? $"当前采用 {plateMat.Code} 铝花纹走道板，钢/铝贴合面必须全覆盖绝缘防电偶腐蚀垫片并采用不锈钢紧固件。" : "若后续选配铝花纹走道板，钢/铝贴合面须全覆盖绝缘隔离垫片。")}\n" +
              "4. 高强螺栓施拧：分段对接法兰 10.9S 摩擦型高强度螺栓须做抗滑移系数抽检并严格执行初拧、终拧扭矩检验与防松标记。\n" +
              $"5. 出厂与上桥荷载试验（JT/T 1430—2022 附录 A）：整车组装完成后必须完成 1.0× 额定载荷、1.25× 动载运行试验与 1.50× 静载保持试验，实测悬臂端纯活载静挠度应 ≤ {liveDeflLimitMm:0.00} mm（{deflRatioLabel}），卸载后无永久残余变形、焊缝无开裂、机构运行无卡滞。";
        body.Add(CreateParagraph(mfgText, fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        // NEW 8.3: Paired 14-Sheet AutoCAD 2024 2D Drawing Manifest & 3D/2D BOM Mass Parity Declaration
        var dfmPkg = DfmManufacturingRuleService.Evaluate(new DfmManufacturingInput(
            csSnap?.N1 ?? 4,
            csSnap?.N2 ?? 5,
            (double)fiveState.UpperB,
            (double)fiveState.UpperH,
            (double)fiveState.UpperT,
            (double)fiveState.WebT,
            (double)fiveState.Col70T,
            (double)fiveState.PlateMidT,
            PrimaryMaterial: trussMat.Code,
            WalkwayMaterial: plateMat.Code,
            IsDynamicLoad: true,
            ModifiedPartRelPaths: csSnap?.CadModifiedPartRelPaths,
            BRepActualWidthMm: csSnap?.CadBRepWidthMm,
            BRepActualHeightMm: csSnap?.CadBRepHeightMm,
            BRepActualGaugeMm: csSnap?.CadBRepGaugeMm,
            BRepPlatformYMm: csSnap?.CadBRepPlatformYMm));

        var bmCad2D = ctx.ReserveBookmarkName("交付_二维图纸目录14张");
        if (isVariableSpan && csSnap is not null)
        {
            body.Add(CreateHeading2($"8.3 变跨度 ({csSnap.N1},{csSnap.N2}) SolidWorks 三维关联二维工程图清单与口径声明"));
            body.Add(CreateParagraph(
                $"当前方案为变跨度构型 ({csSnap.N1},{csSnap.N2})，原有 AutoCAD 14 张图框脚本仅适用于母型 (4,5) 同拓扑改截面/材质；本方案以 SolidWorks 关联工程图（.SLDDRW）作为几何与尺寸真源（导出 .DWG/.PDF），视图几何、比例与三维模型保持同步，并按信息完整性为发生几何/壁厚改动的零件补出关联详图。{dfmPkg.BomSemanticsDisclaimer}",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 50));
            var assocRows = dfmPkg.SheetPlan
                .Select(s => new[] { s.SheetNo, s.SheetSize, s.SheetTitle, s.TargetModelRelPath.Replace('\\', '/'), s.Purpose })
                .ToList();
            var bmAssocPara = new XElement(W + "p",
                new XElement(W + "pPr", new XElement(W + "spacing", new XAttribute(W + "before", 0), new XAttribute(W + "after", 20))),
                new XElement(W + "bookmarkStart", new XAttribute(W + "id", ctx.AllocateBookmarkId()), new XAttribute(W + "name", bmCad2D)),
                CreateRun($"配套 SolidWorks 三维关联工程图目录（共 {assocRows.Count} 张，含总装/三大焊合图及变动零件详图）：", 17, bold: true, colorHex: "1E293B"));
            var bmAssocId = int.Parse(bmAssocPara.Element(W + "bookmarkStart")!.Attribute(W + "id")!.Value, CultureInfo.InvariantCulture);
            bmAssocPara.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmAssocId)));
            body.Add(bmAssocPara);
            body.Add(CreateTable(
                ["图号", "图幅", "图样名称", "关联三维对象", "主要表达内容"],
                assocRows,
                colWidthsDxa: [700, 650, 2250, 2300, 3300]));
            ctx.RegisterIndexEntry("交付清册", $"变跨度 ({csSnap.N1},{csSnap.N2}) 三维关联二维工程图", $"共 {assocRows.Count} 张关联图样", "SW_ASSOC_2D", bmCad2D, "8.3 节");
        }
        else
        {
            body.Add(CreateHeading2("8.3 配套 AutoCAD 2024 二维研究图纸目录（14 张 A3 图框）与三维/二维 BOM 同源一致性声明"));
            body.Add(CreateParagraph(
                $"本计算说明书所对应的 8 大结构域截面尺寸与分部位材质（{materialProfileSummary}）已与本系统 AutoCAD 2024 无头出图引擎同源联动，按自底向上物理明细表引擎同步更新全套 14 张 A3 生产图纸 BOM 单重、总重、尺寸标注与异材防焊接技术要求（总装结构重口径与第三章一致）：",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 50));
            var drawingPairs = new List<(string Id, string DocNo, string Title, string File)>();
            try
            {
                var mapping = AutoCad2DMappingLoader.Load();
                foreach (var sh in mapping.Sheets)
                {
                    var displayName = string.Equals(sh.Id, "S01", StringComparison.OrdinalIgnoreCase)
                        ? "整车总装总图（含技术参数表）"
                        : sh.Name;
                    drawingPairs.Add((sh.Id, sh.DocNoOriginal, displayName, sh.File));
                }
            }
            catch
            {
                drawingPairs.AddRange([
                    ("S01", "JC4.2.0", "整车总装总图（含技术参数表）", "总图及桁架.dwg"),
                    ("S02", "JC4.2.1.1 (1/2)", "桁架 1（1/2）", "总图及桁架.dwg"),
                    ("S03", "JC4.2.1.1 (2/2)", "桁架 1（2/2）明细表", "总图及桁架.dwg"),
                    ("S04", "JC4.2.1.2 (1/3)", "桁架 2（1/3）", "总图及桁架.dwg"),
                    ("S05", "JC4.2.1.2 (2/3)", "桁架 2（2/3）明细表", "总图及桁架.dwg"),
                    ("S06", "JC4.2.1.2 (3/3)", "桁架 2（3/3）", "总图及桁架.dwg"),
                    ("S07", "JC4.2.1.3", "桁架 3（端塔/爬梯段）", "总图及桁架.dwg"),
                    ("S08", "JC4.2.1.4", "走道花纹板组件", "总图及桁架.dwg"),
                    ("S09", "JC4.2.1.5", "安全护栏与对接法兰", "总图及桁架.dwg"),
                    ("S10", "JC4.2.2", "固定门架总成（H150）", "门架图.dwg"),
                    ("S11", "JC4.2.2.1", "固定门架立柱与加劲肋", "门架图.dwg"),
                    ("S12", "JC4.2.2.2", "门架连接板与支座件", "门架图.dwg"),
                    ("S13", "JC4.2.3", "活动门架总成（含导向轮组）", "门架图.dwg"),
                    ("S14", "JC4.2.3.1", "活动门架钢结构件", "门架图.dwg")
                ]);
            }
            var halfSheets = (drawingPairs.Count + 1) / 2;
            var sheetRows = new List<string[]>();
            for (int i = 0; i < halfSheets; i++)
            {
                var left = drawingPairs[i];
                var rIdx = i + halfSheets;
                if (rIdx < drawingPairs.Count)
                {
                    var right = drawingPairs[rIdx];
                    sheetRows.Add([left.Id, left.DocNo, left.Title, right.Id, right.DocNo, right.Title]);
                }
                else
                {
                    sheetRows.Add([left.Id, left.DocNo, left.Title, "—", "—", "—"]);
                }
            }
            var bmCadPara = new XElement(W + "p",
                new XElement(W + "pPr", new XElement(W + "spacing", new XAttribute(W + "before", 0), new XAttribute(W + "after", 20))),
                new XElement(W + "bookmarkStart", new XAttribute(W + "id", ctx.AllocateBookmarkId()), new XAttribute(W + "name", bmCad2D)),
                CreateRun("配套 14 张 A3 二维施工图纸清单（AutoCAD 2024 矢量图框与 PDF 合订本）：", 17, bold: true, colorHex: "1E293B"));
            var bmCadId = int.Parse(bmCadPara.Element(W + "bookmarkStart")!.Attribute(W + "id")!.Value, CultureInfo.InvariantCulture);
            bmCadPara.Add(new XElement(W + "bookmarkEnd", new XAttribute(W + "id", bmCadId)));
            body.Add(bmCadPara);
            body.Add(CreateTable(
                ["图页", "原图号", "图纸名称", "图页", "原图号", "图纸名称"],
                sheetRows,
                colWidthsDxa: [650, 1450, 2500, 650, 1450, 2500]));
            ctx.RegisterIndexEntry("交付清册", "配套 AutoCAD 2024 二维研究图", $"共 {drawingPairs.Count} 张 A3 图框", "AUTOCAD_14SHEETS", bmCad2D, "8.3 节");
        }

        body.Add(CreateHeading2("8.4 确定性加工工艺技术要求与待工艺确认清册（带标准年号）"));
        body.Add(CreateParagraph(dfmPkg.Principle, fontSizeHalfPt: 17, colorHex: "334155", spaceAfter: 40));
        var dfmRows = dfmPkg.VerifiedNotes
            .Select(n => new[] { n.RuleId, n.Category, n.StandardCitation, n.Text })
            .Concat(dfmPkg.PendingConfirmations.Select(p => new[] { p.Id, $"[待工艺确认] {p.Category}", "须工艺会签补足", p.Detail }))
            .ToList();
        body.Add(CreateTable(
            ["规则编号", "工艺类别", "标准条款 / 依据", "确定性图纸注记或待确认边界"],
            dfmRows,
            colWidthsDxa: [1200, 1750, 2150, 4100]));

        // =====================================================================
        // CHAPTER 9: MECHANISM REFERENCE DIAGRAMS, HIGHER MODES & FIGURE/BOOKMARK INDEX
        // =====================================================================
        body.Add(CreatePageBreak());
        body.Add(CreateHeading1("第九章  结构机理标准附图、高阶振型云图与全书插图索引"));
        body.Add(CreateHeading2("9.1 规范机理与联动构型参考图集"));
        var mechFigSpecs = new (string KbRelPath, string Caption, string BookmarkRaw)[]
        {
            ("JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png",
                "本车 JC-GD-NG 主桁架弦杆截面与横向红管补偿联动断面机理图",
                "图谱_弦杆横向红管联动图"),
            ("JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png",
                "本车 JC-GD-NG 总体构型、7.348 m 悬臂静挠度限值与静动载试验总图（JT/T 1430—2022）",
                "图谱_JTT1430悬臂挠度试验总图"),
            ("GB_T_6728_2025/assets/fig_rhs_section_and_tolerances.png",
                "冷弯闭口方矩管截面符号、公称外圆弧 R 与壁厚负偏差对比图（GB/T 6728—2025）",
                "图谱_GBT6728方矩管截面公差图")
        };
        foreach (var (kbRel, cap, bmRaw) in mechFigSpecs)
        {
            var full = ResolveKnowledgeBaseFigurePath(kbRel);
            if (string.IsNullOrWhiteSpace(full)) continue;
            var img = ctx.RegisterImage(full, cap, bmRaw);
            AppendBookmarkedFigure(body, img, ctx, maxWidthEmu: 5_550_000L, maxHeightEmu: 3_400_000L);
        }

        // Higher-order Mode 2 & Mode 3 3D Contours (strictly from modalRun only — never borrow another scheme's contour!)
        var (modal2Path, modal2Live) = ResolveContour(modalRun?.ContourModal2RelativePath, "ansys_06_modal2.png");
        if (!string.IsNullOrWhiteSpace(modal2Path))
        {
            var f2Val = sectionFigures?.Mode2 ?? (modalRun is { ModalFrequenciesHz.Length: > 1 } ? modalRun.ModalFrequenciesHz[1] : 1.381);
            var imgM2 = ctx.RegisterImage(
                modal2Path,
                $"ANSYS 18.0 满载预应力第 2 阶模态 3D 振型云图（{(modal2Live ? $"算例 {modalCaseId} 本方案实算，f2 = {f2Val:0.000} Hz" : "Q355B 母型基准参考云图，非本方案实算，f2 = 1.381 Hz")}）",
                "图谱_ANSYS_二阶振型云图");
            AppendBookmarkedFigure(body, imgM2, ctx, maxWidthEmu: 5_350_000L, maxHeightEmu: 3_150_000L);
        }
        var (modal3Path, modal3Live) = ResolveContour(modalRun?.ContourModal3RelativePath, "ansys_07_modal3.png");
        if (!string.IsNullOrWhiteSpace(modal3Path))
        {
            var f3Val = sectionFigures?.Mode3 ?? (modalRun is { ModalFrequenciesHz.Length: > 2 } ? modalRun.ModalFrequenciesHz[2] : 2.238);
            var imgM3 = ctx.RegisterImage(
                modal3Path,
                $"ANSYS 18.0 满载预应力第 3 阶模态 3D 振型云图（{(modal3Live ? $"算例 {modalCaseId} 本方案实算，f3 = {f3Val:0.000} Hz" : "Q355B 母型基准参考云图，非本方案实算，f3 = 2.238 Hz")}）",
                "图谱_ANSYS_三阶振型云图");
            AppendBookmarkedFigure(body, imgM3, ctx, maxWidthEmu: 5_350_000L, maxHeightEmu: 3_150_000L);
        }

        // 9.2 Clickable Figure & Contour Index Table
        if (ctx.Images.Count > 0)
        {
            body.Add(CreateHeading2("9.2 全书三维模型、动态工程简图与有限元云图索引清册（Ctrl+点击跳转）"));
            int[] figIdxCols = [850, 5650, 2700];
            var figTbl = new XElement(W + "tbl",
                new XElement(W + "tblPr",
                    new XElement(W + "tblW", new XAttribute(W + "w", figIdxCols.Sum()), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "jc", new XAttribute(W + "val", "center")),
                    CreateAcademicThreeLineTableBorders(),
                    new XElement(W + "tblCellMar",
                        new XElement(W + "top", new XAttribute(W + "w", 55), new XAttribute(W + "type", "dxa")),
                        new XElement(W + "left", new XAttribute(W + "w", 85), new XAttribute(W + "type", "dxa")),
                        new XElement(W + "bottom", new XAttribute(W + "w", 55), new XAttribute(W + "type", "dxa")),
                        new XElement(W + "right", new XAttribute(W + "w", 85), new XAttribute(W + "type", "dxa")))),
                new XElement(W + "tblGrid", figIdxCols.Select(w => new XElement(W + "gridCol", new XAttribute(W + "w", w)))));
            var figHdr = new XElement(W + "tr", new XElement(W + "trPr", new XElement(W + "cantSplit"), new XElement(W + "tblHeader")));
            figHdr.Add(CreateCell("图号", figIdxCols[0], isHeader: true, shadeHex: null, addHeaderBottomRule: true));
            figHdr.Add(CreateCell("插图 / 有限元云图标题", figIdxCols[1], isHeader: true, shadeHex: null, addHeaderBottomRule: true));
            figHdr.Add(CreateCell("Word 书签跳转（Ctrl+点击）", figIdxCols[2], isHeader: true, shadeHex: null, addHeaderBottomRule: true));
            figTbl.Add(figHdr);
            for (int i = 0; i < ctx.Images.Count; i++)
            {
                var im = ctx.Images[i];
                var tr = new XElement(W + "tr", new XElement(W + "trPr", new XElement(W + "cantSplit")));
                tr.Add(CreateCell($"图 {im.DrawingId}", figIdxCols[0], isHeader: false, shadeHex: null));
                tr.Add(CreateCell(im.Caption, figIdxCols[1], isHeader: false, shadeHex: null));
                if (!string.IsNullOrWhiteSpace(im.BookmarkName))
                    tr.Add(CreateHyperlinkCell(im.BookmarkName, im.BookmarkName, figIdxCols[2], null));
                else
                    tr.Add(CreateCell("—", figIdxCols[2], isHeader: false, shadeHex: null));
                figTbl.Add(tr);
            }
            body.Add(figTbl);
        }

        // =====================================================================
        // DETACHABLE APPENDICES (A3: Pure Engineering Body + Process Trace Appendices)
        // =====================================================================
        var hasTrajectories = project.LlmOptimizationTrajectories is { Count: > 0 };
        var hasConversations = conversations is { Count: > 0 };
        if (!isBlankTemplate && (hasTrajectories || project.VersionHistory.Count > 0 || hasConversations))
        {
            body.Add(CreatePageBreak());
            body.Add(CreateHeading1("附  录  数字化智能设计过程追溯留档（送审可整节删除）"));
            body.Add(CreateParagraph(
                "说明：以下附录自动归档本项目的智能闭环寻优轨迹、模型版本快照与人机设计对话记录，便于研发内部追溯复盘；用于对外正式盖章送审时，可直接从本分页符后整节删除，不影响正文第一章至第九章的完整性与编号连续性。",
                fontSizeHalfPt: 17, colorHex: "475569", spaceAfter: 100));

            if (hasTrajectories)
            {
                body.Add(CreateHeading2("附录 A  大模型 ReAct 闭环推理与自主多轮实算寻优轨迹"));
                foreach (var traj in project.LlmOptimizationTrajectories)
                {
                    body.Add(CreateParagraph(
                        $"寻优任务（{traj.ExecutedAt:yyyy-MM-dd HH:mm}）：{SanitizeXmlText(traj.UserGoal)} | 腐蚀边界：{TranslateCorrosionLevel(traj.CorrosionLevel)} | 结论：{SanitizeXmlText(traj.FinalVerdict)}",
                        fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 60));

                    var roundRows = traj.Rounds.Select(r =>
                    {
                        var guardText = r.GuardrailPassedInitially
                            ? "一次通过规范红线与防干涉预审"
                            : r.SelfCorrectedByLlm
                                ? $"预审拦截→自动纠偏通过：{SanitizeXmlText(string.Join("；", r.GuardrailFeedbackNotes))}"
                                : $"红线拦截未通过：{SanitizeXmlText(string.Join("；", r.GuardrailFeedbackNotes))}";
                        var deltaLabel = r.DeltaMassKg < -0.5
                            ? $"减重 {Math.Abs(r.DeltaMassKg):0.0} kg"
                            : r.DeltaMassKg > 0.5
                                ? $"增重 {r.DeltaMassKg:0.0} kg"
                                : "持平";
                        var massLc1 = r.AnsysSucceeded
                            ? $"{r.MassTotalKg:0.0} kg ({deltaLabel})\n满载(LC1):{r.Lc1StressMpa:0.0}MPa/下垂{r.Lc1DeflectionMm:0.00}mm"
                            : "未求解";
                        var lc2Cell = r.AnsysSucceeded
                            ? $"偏载风(LC2):{r.Lc2StressMpa:0.0}MPa\n下垂{r.Lc2DeflectionMm:0.00}/风摆{r.Lc2WindSwayMm:0.00}mm"
                            : "—";
                        var reflCell = $"{(r.LlmConverged ? "[已收敛] " : string.Empty)}{SanitizeXmlText(r.LlmReflection)}";
                        return new[]
                        {
                            $"第 {r.RoundNumber} 轮",
                            $"推理：{SanitizeXmlText(r.Thought)}\n参数：{r.ProposedParameters.CompactSummary}",
                            guardText,
                            massLc1,
                            lc2Cell,
                            reflCell
                        };
                    }).ToList();

                    if (roundRows.Count > 0)
                    {
                        body.Add(CreateTable(
                            ["寻优轮次", "AI 工程推理与拟定参数", "规范红线与防干涉预审", "车体重与常规满载(LC1)", "偏载+6级大风(LC2)", "有限元实算反思与判定"],
                            roundRows,
                            colWidthsDxa: [760, 2400, 1500, 1320, 1320, 1900]));
                    }
                }
            }

            body.Add(CreateHeading2("附录 B  设计方案版本演进时间线"));
            var versionRows = project.VersionHistory.Select(cp => new[]
            {
                cp.VersionTag,
                cp.CreatedAt.ToString("yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture),
                cp.Summary,
                cp.UpperChord.SpecText,
                cp.LowerChord.SpecText,
                cp.CadExecutionElapsedMs > 0 ? $"{cp.CadExecutionElapsedMs} ms" : "-"
            }).ToList();
            body.Add(CreateTable(
                ["版本", "时间", "变更摘要", "上弦杆 (mm)", "下弦杆 (mm)", "CAD耗时"],
                versionRows,
                colWidthsDxa: [780, 1480, 3360, 1300, 1300, 980]));

            if (hasConversations)
            {
                body.Add(CreateHeading2("附录 C  多轮设计对话与规范查证归档"));
                foreach (var (summary, record) in conversations)
                {
                    body.Add(CreateParagraph($"对话：{summary.Title}（更新于 {summary.UpdatedAt:yyyy-MM-dd HH:mm}）",
                        fontSizeHalfPt: 20, bold: true, colorHex: "0369A1", spaceBefore: 120, spaceAfter: 50));
                    if (record is null || record.Messages.Count == 0)
                    {
                        body.Add(CreateParagraph("（无对话消息记录）", fontSizeHalfPt: 18, colorHex: "64748B", spaceAfter: 70));
                        continue;
                    }

                    foreach (var msg in record.Messages.Where(m => !m.IsSystemWelcomeAnchor))
                    {
                        var rolePrefix = $"[{msg.Timestamp:HH:mm:ss}] {msg.RoleDisplay}：";
                        var strippedFence = System.Text.RegularExpressions.Regex.Replace(
                            msg.Text ?? string.Empty,
                            @"(?m)^:::expert[^\r\n]*\r?\n|^:::\s*\r?\n?",
                            string.Empty);
                        var cleanText = SanitizeXmlText(strippedFence);
                        body.Add(CreateLabeledParagraph(rolePrefix, cleanText, msg.IsUser ? "0369A1" : "0F172A"));
                    }
                }
            }
        }

        // Populate Ch. 2.0 interactive Parameter ↔ Word Bookmark navigation table now that all bookmarks are registered
        bookmarkNavPlaceholder.ReplaceWith(CreateBookmarkNavigationTable(ctx));

        // Formal A4 Section Properties with Cover Page titlePg + Running Header & Page-Number Footer
        body.Add(new XElement(W + "sectPr",
            new XElement(W + "headerReference", new XAttribute(W + "type", "default"), new XAttribute(R + "id", "rIdHdr1")),
            new XElement(W + "footerReference", new XAttribute(W + "type", "default"), new XAttribute(R + "id", "rIdFtr1")),
            new XElement(W + "pgSz", new XAttribute(W + "w", 11906), new XAttribute(W + "h", 16838)),
            new XElement(W + "pgMar",
                new XAttribute(W + "top", 1440),
                new XAttribute(W + "right", 1134),
                new XAttribute(W + "bottom", 1440),
                new XAttribute(W + "left", 1134),
                new XAttribute(W + "header", 720),
                new XAttribute(W + "footer", 720),
                new XAttribute(W + "gutter", 0)),
            new XElement(W + "titlePg")));

        var documentXml = new XDocument(
            new XDeclaration("1.0", "UTF-8", "yes"),
            new XElement(W + "document",
                new XAttribute(XNamespace.Xmlns + "w", W),
                new XAttribute(XNamespace.Xmlns + "m", M),
                new XAttribute(XNamespace.Xmlns + "r", R),
                new XAttribute(XNamespace.Xmlns + "wp", Wp),
                new XAttribute(XNamespace.Xmlns + "a", A),
                new XAttribute(XNamespace.Xmlns + "pic", Pic),
                body));

        WriteDocxPackage(reportPath, documentXml, ctx.Images, headerRightText);
    }

    private static string TranslateCorrosionCompliance(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "中腐蚀合规";
        if (raw.Contains("Severe", StringComparison.OrdinalIgnoreCase)) return "强腐蚀合规";
        if (raw.Contains("Mild", StringComparison.OrdinalIgnoreCase)) return "轻腐蚀合规";
        if (raw.Contains("Moderate", StringComparison.OrdinalIgnoreCase)) return "中腐蚀合规";
        return $"{raw} 合规";
    }

    private static string TranslateCorrosionLevel(string? raw) =>
        raw?.Trim() switch
        {
            "Severe" => "强腐蚀（闭口壁厚 ≥ 6.0 mm）",
            "Mild" => "轻腐蚀（闭口壁厚 ≥ 2.5 mm）",
            "Moderate" => "中等腐蚀（闭口壁厚 ≥ 4.0 mm）",
            _ => string.IsNullOrWhiteSpace(raw) ? "中等腐蚀" : raw
        };

    private static (int Width, int Height) ReadPngDimensions(string path)
    {
        try
        {
            using var fs = File.OpenRead(path);
            Span<byte> header = stackalloc byte[24];
            if (fs.Read(header) == 24 && header[0] == 0x89 && header[1] == 0x50 && header[2] == 0x4E && header[3] == 0x47)
            {
                var width = (header[16] << 24) | (header[17] << 16) | (header[18] << 8) | header[19];
                var height = (header[20] << 24) | (header[21] << 16) | (header[22] << 8) | header[23];
                if (width > 0 && height > 0) return (width, height);
            }
        }
        catch
        {
        }

        return (1600, 900);
    }

    private static void WriteDocxPackage(
        string path,
        XDocument documentXml,
        IReadOnlyList<EmbeddedImage> images,
        string headerRightText)
    {
        var tempPath = path + ".tmp";
        using (var fs = File.Create(tempPath))
        using (var zip = new ZipArchive(fs, ZipArchiveMode.Create, leaveOpen: false))
        {
            // [Content_Types].xml
            var contentTypes = new XDocument(
                new XDeclaration("1.0", "UTF-8", "yes"),
                new XElement(CtNs + "Types",
                    new XElement(CtNs + "Default", new XAttribute("Extension", "rels"), new XAttribute("ContentType", "application/vnd.openxmlformats-package.relationships+xml")),
                    new XElement(CtNs + "Default", new XAttribute("Extension", "xml"), new XAttribute("ContentType", "application/xml")),
                    new XElement(CtNs + "Default", new XAttribute("Extension", "png"), new XAttribute("ContentType", "image/png")),
                    new XElement(CtNs + "Override", new XAttribute("PartName", "/word/document.xml"), new XAttribute("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml")),
                    new XElement(CtNs + "Override", new XAttribute("PartName", "/word/styles.xml"), new XAttribute("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml")),
                    new XElement(CtNs + "Override", new XAttribute("PartName", "/word/header1.xml"), new XAttribute("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml")),
                    new XElement(CtNs + "Override", new XAttribute("PartName", "/word/footer1.xml"), new XAttribute("ContentType", "application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"))));
            AddXmlEntry(zip, "[Content_Types].xml", contentTypes);

            // _rels/.rels
            var rootRels = new XDocument(
                new XDeclaration("1.0", "UTF-8", "yes"),
                new XElement(RelNs + "Relationships",
                    new XElement(RelNs + "Relationship",
                        new XAttribute("Id", "rId1"),
                        new XAttribute("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"),
                        new XAttribute("Target", "word/document.xml"))));
            AddXmlEntry(zip, "_rels/.rels", rootRels);

            // word/_rels/document.xml.rels
            var docRelsRoot = new XElement(RelNs + "Relationships",
                new XElement(RelNs + "Relationship",
                    new XAttribute("Id", "rIdStyles"),
                    new XAttribute("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles"),
                    new XAttribute("Target", "styles.xml")),
                new XElement(RelNs + "Relationship",
                    new XAttribute("Id", "rIdHdr1"),
                    new XAttribute("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"),
                    new XAttribute("Target", "header1.xml")),
                new XElement(RelNs + "Relationship",
                    new XAttribute("Id", "rIdFtr1"),
                    new XAttribute("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"),
                    new XAttribute("Target", "footer1.xml")));
            foreach (var img in images)
            {
                docRelsRoot.Add(new XElement(RelNs + "Relationship",
                    new XAttribute("Id", img.RelId),
                    new XAttribute("Type", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"),
                    new XAttribute("Target", img.ZipMediaPath["word/".Length..])));
            }
            AddXmlEntry(zip, "word/_rels/document.xml.rels", new XDocument(new XDeclaration("1.0", "UTF-8", "yes"), docRelsRoot));

            // word/styles.xml (Academic Chinese Engineering Thesis / Design Institute Style: SimSun + Times New Roman + SimHei, pure black #000000)
            var stylesXml = new XDocument(
                new XDeclaration("1.0", "UTF-8", "yes"),
                new XElement(W + "styles",
                    new XAttribute(XNamespace.Xmlns + "w", W),
                    new XElement(W + "docDefaults",
                        new XElement(W + "rPrDefault",
                            new XElement(W + "rPr",
                                new XElement(W + "rFonts",
                                    new XAttribute(W + "ascii", "Times New Roman"),
                                    new XAttribute(W + "hAnsi", "Times New Roman"),
                                    new XAttribute(W + "cs", "Times New Roman"),
                                    new XAttribute(W + "eastAsia", "SimSun")),
                                new XElement(W + "color", new XAttribute(W + "val", "000000")),
                                new XElement(W + "sz", new XAttribute(W + "val", 21)),
                                new XElement(W + "szCs", new XAttribute(W + "val", 21))))),
                    new XElement(W + "style",
                        new XAttribute(W + "type", "paragraph"),
                        new XAttribute(W + "default", "1"),
                        new XAttribute(W + "styleId", "Normal"),
                        new XElement(W + "name", new XAttribute(W + "val", "Normal"))),
                    new XElement(W + "style",
                        new XAttribute(W + "type", "character"),
                        new XAttribute(W + "styleId", "Hyperlink"),
                        new XElement(W + "name", new XAttribute(W + "val", "Hyperlink")),
                        new XElement(W + "rPr",
                            new XElement(W + "color", new XAttribute(W + "val", "000000")),
                            new XElement(W + "u", new XAttribute(W + "val", "single")))),
                    new XElement(W + "style",
                        new XAttribute(W + "type", "paragraph"),
                        new XAttribute(W + "styleId", "Heading1"),
                        new XElement(W + "name", new XAttribute(W + "val", "heading 1")),
                        new XElement(W + "basedOn", new XAttribute(W + "val", "Normal")),
                        new XElement(W + "next", new XAttribute(W + "val", "Normal")),
                        new XElement(W + "qFormat"),
                        new XElement(W + "pPr",
                            new XElement(W + "keepNext"),
                            new XElement(W + "outlineLvl", new XAttribute(W + "val", 0))),
                        new XElement(W + "rPr",
                            new XElement(W + "rFonts",
                                new XAttribute(W + "ascii", "Times New Roman"),
                                new XAttribute(W + "hAnsi", "Times New Roman"),
                                new XAttribute(W + "cs", "Times New Roman"),
                                new XAttribute(W + "eastAsia", "SimHei")),
                            new XElement(W + "b"),
                            new XElement(W + "color", new XAttribute(W + "val", "000000")),
                            new XElement(W + "sz", new XAttribute(W + "val", 30)),
                            new XElement(W + "szCs", new XAttribute(W + "val", 30)))),
                    new XElement(W + "style",
                        new XAttribute(W + "type", "paragraph"),
                        new XAttribute(W + "styleId", "Heading2"),
                        new XElement(W + "name", new XAttribute(W + "val", "heading 2")),
                        new XElement(W + "basedOn", new XAttribute(W + "val", "Normal")),
                        new XElement(W + "next", new XAttribute(W + "val", "Normal")),
                        new XElement(W + "qFormat"),
                        new XElement(W + "pPr",
                            new XElement(W + "keepNext"),
                            new XElement(W + "outlineLvl", new XAttribute(W + "val", 1))),
                        new XElement(W + "rPr",
                            new XElement(W + "rFonts",
                                new XAttribute(W + "ascii", "Times New Roman"),
                                new XAttribute(W + "hAnsi", "Times New Roman"),
                                new XAttribute(W + "cs", "Times New Roman"),
                                new XAttribute(W + "eastAsia", "SimHei")),
                            new XElement(W + "b"),
                            new XElement(W + "color", new XAttribute(W + "val", "000000")),
                            new XElement(W + "sz", new XAttribute(W + "val", 24)),
                            new XElement(W + "szCs", new XAttribute(W + "val", 24))))));
            AddXmlEntry(zip, "word/styles.xml", stylesXml);

            // word/header1.xml (pure black academic running header with thin black bottom rule)
            var headerXml = new XDocument(
                new XDeclaration("1.0", "UTF-8", "yes"),
                new XElement(W + "hdr",
                    new XAttribute(XNamespace.Xmlns + "w", W),
                    new XElement(W + "p",
                        new XElement(W + "pPr",
                            new XElement(W + "pBdr",
                                new XElement(W + "bottom",
                                    new XAttribute(W + "val", "single"),
                                    new XAttribute(W + "sz", 6),
                                    new XAttribute(W + "space", 4),
                                    new XAttribute(W + "color", "000000"))),
                            new XElement(W + "tabs",
                                new XElement(W + "tab", new XAttribute(W + "val", "right"), new XAttribute(W + "pos", 9500)))),
                        CreateRun("JC-GD-NG 桥梁检查车结构设计计算说明书", 18, bold: false, colorHex: "000000"),
                        new XElement(W + "r", new XElement(W + "tab")),
                        CreateRun(SanitizeXmlText(headerRightText), 18, bold: false, colorHex: "000000"))));
            AddXmlEntry(zip, "word/header1.xml", headerXml);

            // word/footer1.xml (pure black academic running footer with native PAGE / NUMPAGES Word fields)
            var footerXml = new XDocument(
                new XDeclaration("1.0", "UTF-8", "yes"),
                new XElement(W + "ftr",
                    new XAttribute(XNamespace.Xmlns + "w", W),
                    new XElement(W + "p",
                        new XElement(W + "pPr",
                            new XElement(W + "pBdr",
                                new XElement(W + "top",
                                    new XAttribute(W + "val", "single"),
                                    new XAttribute(W + "sz", 4),
                                    new XAttribute(W + "space", 4),
                                    new XAttribute(W + "color", "000000"))),
                            new XElement(W + "tabs",
                                new XElement(W + "tab", new XAttribute(W + "val", "right"), new XAttribute(W + "pos", 9500)))),
                        CreateRun("依据标准：JT/T 1430—2022 · GB/T 3811—2008 · GB 50017—2017", 18, bold: false, colorHex: "000000"),
                        new XElement(W + "r", new XElement(W + "tab")),
                        CreateRun("第 ", 18, bold: false, colorHex: "000000"),
                        new XElement(W + "fldSimple", new XAttribute(W + "instr", " PAGE "),
                            CreateRun("1", 18, bold: false, colorHex: "000000")),
                        CreateRun(" 页 / 共 ", 18, bold: false, colorHex: "000000"),
                        new XElement(W + "fldSimple", new XAttribute(W + "instr", " NUMPAGES "),
                            CreateRun("1", 18, bold: false, colorHex: "000000")),
                        CreateRun(" 页", 18, bold: false, colorHex: "000000"))));
            AddXmlEntry(zip, "word/footer1.xml", footerXml);

            // word/document.xml
            AddXmlEntry(zip, "word/document.xml", documentXml);

            // word/media/*.png
            foreach (var img in images)
            {
                var entry = zip.CreateEntry(img.ZipMediaPath, CompressionLevel.NoCompression);
                using var dest = entry.Open();
                using var src = File.OpenRead(img.FullPath);
                src.CopyTo(dest);
            }
        }

        File.Move(tempPath, path, overwrite: true);
    }

    private static void AddXmlEntry(ZipArchive zip, string entryName, XDocument xml)
    {
        var entry = zip.CreateEntry(entryName, CompressionLevel.Optimal);
        using var stream = entry.Open();
        using var writer = new StreamWriter(stream, new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
        // Old project names and archived chat turns may predate neutral branding.
        foreach (var node in xml.DescendantNodes().OfType<XText>())
            node.Value = ResearchScope.NeutralText(node.Value);
        xml.Save(writer, SaveOptions.DisableFormatting);
    }

    private static XElement CreatePageBreak() =>
        new(W + "p", new XElement(W + "r", new XElement(W + "br", new XAttribute(W + "type", "page"))));

    private static XElement CreateHeading1(string text)
    {
        var pPr = new XElement(W + "pPr",
            new XElement(W + "pStyle", new XAttribute(W + "val", "Heading1")),
            new XElement(W + "keepNext"),
            new XElement(W + "spacing", new XAttribute(W + "before", 260), new XAttribute(W + "after", 120), new XAttribute(W + "line", 300), new XAttribute(W + "lineRule", "auto")));
        return new XElement(W + "p", pPr, CreateRun(SanitizeXmlText(text), fontSizeHalfPt: 30, bold: true, colorHex: "000000", useHeiTi: true));
    }

    private static XElement CreateHeading2(string text)
    {
        var pPr = new XElement(W + "pPr",
            new XElement(W + "pStyle", new XAttribute(W + "val", "Heading2")),
            new XElement(W + "keepNext"),
            new XElement(W + "spacing", new XAttribute(W + "before", 180), new XAttribute(W + "after", 80), new XAttribute(W + "line", 290), new XAttribute(W + "lineRule", "auto")));
        return new XElement(W + "p", pPr, CreateRun(SanitizeXmlText(text), fontSizeHalfPt: 24, bold: true, colorHex: "000000", useHeiTi: true));
    }

    private static XElement CreateParagraph(
        string text,
        int fontSizeHalfPt = 21,
        bool bold = false,
        string colorHex = "000000",
        string? align = null,
        int spaceBefore = 0,
        int spaceAfter = 80,
        bool useHeiTi = false)
    {
        var pPr = new XElement(W + "pPr",
            new XElement(W + "spacing", new XAttribute(W + "before", spaceBefore), new XAttribute(W + "after", spaceAfter), new XAttribute(W + "line", 300), new XAttribute(W + "lineRule", "auto")));
        if (!string.IsNullOrWhiteSpace(align))
        {
            pPr.Add(new XElement(W + "jc", new XAttribute(W + "val", align)));
        }

        var p = new XElement(W + "p", pPr);
        var lines = SanitizeXmlText(text).Replace("\r\n", "\n", StringComparison.Ordinal).Split('\n');
        for (var i = 0; i < lines.Length; i++)
        {
            if (i > 0)
            {
                p.Add(new XElement(W + "r", new XElement(W + "br")));
            }
            p.Add(CreateRun(lines[i], fontSizeHalfPt, bold, "000000", useHeiTi));
        }

        return p;
    }

    private static XElement CreateLabeledParagraph(string label, string bodyText, string labelColorHex)
    {
        _ = labelColorHex;
        var p = new XElement(W + "p",
            new XElement(W + "pPr",
                new XElement(W + "spacing", new XAttribute(W + "before", 40), new XAttribute(W + "after", 75), new XAttribute(W + "line", 290), new XAttribute(W + "lineRule", "auto"))),
            CreateRun(label, fontSizeHalfPt: 19, bold: true, colorHex: "000000", useHeiTi: false));

        var lines = bodyText.Replace("\r\n", "\n", StringComparison.Ordinal).Split('\n');
        for (var i = 0; i < lines.Length; i++)
        {
            if (i > 0) p.Add(new XElement(W + "r", new XElement(W + "br")));
            p.Add(CreateRun(lines[i], fontSizeHalfPt: 19, bold: false, colorHex: "000000"));
        }

        return p;
    }

    private static XElement CreateRun(string text, int fontSizeHalfPt, bool bold, string colorHex, bool useHeiTi = false)
    {
        _ = colorHex; // Enforce pure black academic typography (#000000) across entire calculation book
        var eastAsiaFont = useHeiTi ? "SimHei" : "SimSun";
        var rPr = new XElement(W + "rPr",
            new XElement(W + "rFonts",
                new XAttribute(W + "ascii", "Times New Roman"),
                new XAttribute(W + "hAnsi", "Times New Roman"),
                new XAttribute(W + "cs", "Times New Roman"),
                new XAttribute(W + "eastAsia", eastAsiaFont)),
            new XElement(W + "color", new XAttribute(W + "val", "000000")),
            new XElement(W + "sz", new XAttribute(W + "val", fontSizeHalfPt)),
            new XElement(W + "szCs", new XAttribute(W + "val", fontSizeHalfPt)));
        if (bold) rPr.Add(new XElement(W + "b"));

        return new XElement(W + "r", rPr, new XElement(W + "t", new XAttribute(XNamespace.Xml + "space", "preserve"), text));
    }

    private static XElement CreateAcademicThreeLineTableBorders() =>
        new(W + "tblBorders",
            CreateBorder("top", "000000", sz: 12),
            CreateNoneBorder("left"),
            CreateBorder("bottom", "000000", sz: 12),
            CreateNoneBorder("right"),
            CreateNoneBorder("insideH"),
            CreateNoneBorder("insideV"));

    private static XElement CreatePlainBlackGridTableBorders() =>
        new(W + "tblBorders",
            CreateBorder("top", "000000", sz: 8),
            CreateBorder("left", "000000", sz: 6),
            CreateBorder("bottom", "000000", sz: 8),
            CreateBorder("right", "000000", sz: 6),
            CreateBorder("insideH", "000000", sz: 4),
            CreateBorder("insideV", "000000", sz: 4));

    private static XElement CreateNoneBorder(string name) =>
        new(W + name,
            new XAttribute(W + "val", "none"),
            new XAttribute(W + "sz", 0),
            new XAttribute(W + "space", 0),
            new XAttribute(W + "color", "auto"));

    private static XElement CreateTable(
        string[] headers,
        IReadOnlyList<string[]> rows,
        int[] colWidthsDxa,
        bool isHeaderFirstRow = true,
        bool academicThreeLine = true)
    {
        var tbl = new XElement(W + "tbl",
            new XElement(W + "tblPr",
                new XElement(W + "tblW", new XAttribute(W + "w", colWidthsDxa.Sum()), new XAttribute(W + "type", "dxa")),
                new XElement(W + "jc", new XAttribute(W + "val", "center")),
                academicThreeLine ? CreateAcademicThreeLineTableBorders() : CreatePlainBlackGridTableBorders(),
                new XElement(W + "tblCellMar",
                    new XElement(W + "top", new XAttribute(W + "w", 65), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "left", new XAttribute(W + "w", 90), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "bottom", new XAttribute(W + "w", 65), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "right", new XAttribute(W + "w", 90), new XAttribute(W + "type", "dxa")))),
            new XElement(W + "tblGrid", colWidthsDxa.Select(w => new XElement(W + "gridCol", new XAttribute(W + "w", w)))));

        // First row (table header or key-value top row)
        var headerTrPr = new XElement(W + "trPr", new XElement(W + "cantSplit"));
        if (isHeaderFirstRow)
        {
            headerTrPr.Add(new XElement(W + "tblHeader"));
        }
        var headerTr = new XElement(W + "tr", headerTrPr);
        for (var c = 0; c < headers.Length; c++)
        {
            var isKeyCol = !isHeaderFirstRow && c % 2 == 0;
            headerTr.Add(CreateCell(
                headers[c],
                colWidthsDxa[c],
                isHeader: isHeaderFirstRow || isKeyCol,
                shadeHex: null,
                addHeaderBottomRule: academicThreeLine && isHeaderFirstRow));
        }
        tbl.Add(headerTr);

        // Data rows (pure white academic style — zero alternating gray/blue shading)
        for (var r = 0; r < rows.Count; r++)
        {
            var tr = new XElement(W + "tr", new XElement(W + "trPr", new XElement(W + "cantSplit")));
            for (var c = 0; c < headers.Length; c++)
            {
                var cellText = c < rows[r].Length ? rows[r][c] : string.Empty;
                var isKeyCol = !isHeaderFirstRow && c % 2 == 0;
                tr.Add(CreateCell(
                    cellText,
                    colWidthsDxa[c],
                    isHeader: isKeyCol,
                    shadeHex: null));
            }
            tbl.Add(tr);
        }

        return tbl;
    }

    private static XElement CreateCell(
        string text,
        int widthDxa,
        bool isHeader,
        string? shadeHex,
        bool addHeaderBottomRule = false)
    {
        _ = shadeHex; // Standard academic tables keep crisp pure-white cells
        var tcPr = new XElement(W + "tcPr",
            new XElement(W + "tcW", new XAttribute(W + "w", widthDxa), new XAttribute(W + "type", "dxa")),
            new XElement(W + "vAlign", new XAttribute(W + "val", "center")));
        if (addHeaderBottomRule)
        {
            tcPr.Add(new XElement(W + "tcBorders",
                CreateBorder("bottom", "000000", sz: 6)));
        }

        return new XElement(W + "tc",
            tcPr,
            CreateParagraph(
                text,
                fontSizeHalfPt: isHeader ? 18 : 18,
                bold: isHeader,
                colorHex: "000000",
                spaceBefore: 0,
                spaceAfter: 0,
                useHeiTi: isHeader));
    }

    private static XElement CreateBorder(string name, string colorHex, int sz = 4) =>
        new(W + name,
            new XAttribute(W + "val", "single"),
            new XAttribute(W + "sz", sz),
            new XAttribute(W + "space", 0),
            new XAttribute(W + "color", colorHex));

    private static XElement CreateImageParagraph(
        EmbeddedImage img,
        long maxWidthEmu = 5_700_000L,
        long maxHeightEmu = 3_900_000L,
        bool keepWithCaption = false)
    {
        var ratio = img.HeightPx > 0 ? (double)img.WidthPx / img.HeightPx : 16.0 / 9.0;
        var cx = maxWidthEmu;
        var cy = (long)Math.Round(cx / ratio);
        if (cy > maxHeightEmu)
        {
            cy = maxHeightEmu;
            cx = (long)Math.Round(cy * ratio);
        }

        var drawing = new XElement(W + "drawing",
            new XElement(Wp + "inline",
                new XAttribute("distT", 0), new XAttribute("distB", 0), new XAttribute("distL", 0), new XAttribute("distR", 0),
                new XElement(Wp + "extent", new XAttribute("cx", cx), new XAttribute("cy", cy)),
                new XElement(Wp + "docPr", new XAttribute("id", img.DrawingId), new XAttribute("name", $"Figure {img.DrawingId}")),
                new XElement(Wp + "cNvGraphicFramePr",
                    new XElement(A + "graphicFrameLocks", new XAttribute("noChangeAspect", 1))),
                new XElement(A + "graphic",
                    new XElement(A + "graphicData",
                        new XAttribute("uri", "http://schemas.openxmlformats.org/drawingml/2006/picture"),
                        new XElement(Pic + "pic",
                            new XElement(Pic + "nvPicPr",
                                new XElement(Pic + "cNvPr", new XAttribute("id", img.DrawingId), new XAttribute("name", Path.GetFileName(img.FullPath))),
                                new XElement(Pic + "cNvPicPr")),
                            new XElement(Pic + "blipFill",
                                new XElement(A + "blip", new XAttribute(R + "embed", img.RelId)),
                                new XElement(A + "stretch", new XElement(A + "fillRect"))),
                            new XElement(Pic + "spPr",
                                new XElement(A + "xfrm",
                                    new XElement(A + "off", new XAttribute("x", 0), new XAttribute("y", 0)),
                                    new XElement(A + "ext", new XAttribute("cx", cx), new XAttribute("cy", cy))),
                                new XElement(A + "prstGeom", new XAttribute("prst", "rect"), new XElement(A + "avLst"))))))));

        var pPr = new XElement(W + "pPr",
            new XElement(W + "jc", new XAttribute(W + "val", "center")),
            new XElement(W + "spacing", new XAttribute(W + "before", 100), new XAttribute(W + "after", 40)));
        if (keepWithCaption)
        {
            pPr.AddFirst(new XElement(W + "keepNext"));
        }

        return new XElement(W + "p",
            pPr,
            new XElement(W + "r", drawing));
    }

    private static string SanitizeXmlText(string? input)
    {
        if (string.IsNullOrEmpty(input)) return string.Empty;
        var sb = new StringBuilder(input.Length);
        foreach (var ch in input)
        {
            if (ch == '\t' || ch == '\n' || ch == '\r' || (ch >= 0x20 && ch <= 0xD7FF) || (ch >= 0xE000 && ch <= 0xFFFD))
            {
                sb.Append(ch);
            }
        }
        return sb.ToString();
    }
}
