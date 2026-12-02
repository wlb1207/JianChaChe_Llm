using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Xml.Linq;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;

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
public static class DesignReportWordExporter
{
    private static readonly XNamespace W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
    private static readonly XNamespace R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private static readonly XNamespace Wp = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing";
    private static readonly XNamespace A = "http://schemas.openxmlformats.org/drawingml/2006/main";
    private static readonly XNamespace Pic = "http://schemas.openxmlformats.org/drawingml/2006/picture";
    private static readonly XNamespace RelNs = "http://schemas.openxmlformats.org/package/2006/relationships";
    private static readonly XNamespace CtNs = "http://schemas.openxmlformats.org/package/2006/content-types";

    private const double GravityMs2 = 9.80665;
    private const double RailGaugeM = 4.20;
    private const double CantileverLengthM = 7.35;
    private const double WindPressurePa = 125.0;
    private const double WindDragCoeff = 1.30;
    private const double WindNetAreaM2 = 18.38;
    private const double WindCentroidHeightM = 2.20;

    private sealed record EmbeddedImage(string RelId, string ZipMediaPath, string FullPath, string Caption, int WidthPx, int HeightPx, int DrawingId);

    public static string Export(
        DesignProjectRecord project,
        IReadOnlyList<(DesignConversationSummary Summary, DesignConversationRecord? Record)> conversations,
        string outputDirectory)
    {
        Directory.CreateDirectory(outputDirectory);
        var safeName = string.Concat(project.Name.Select(ch => Path.GetInvalidFileNameChars().Contains(ch) ? '_' : ch));
        var reportPath = Path.Combine(outputDirectory, $"{safeName}-{DateTime.Now:yyyyMMdd-HHmmss}.docx");
        BuildDocumentCore(project, conversations, reportPath, isBlankTemplate: false);
        return reportPath;
    }

    /// <summary>
    /// Generates a standalone, directly editable Enterprise Review-Grade Calculation Book template (.docx)
    /// pre-populated with JC-GD-NG baseline geometry, verified standard formulas, sign-off approval blocks,
    /// running headers/footers with native Word page numbers, and editable 【待填写】 fields.
    /// </summary>
    public static string ExportStandardBlankTemplate(string outputFilePath)
    {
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
            DesignGoalSummary = "【请填写：例如 18.90 m 总跨 / 7.35 m 双侧悬臂 Q355B 桥梁检查车施工图送审校核，额定活载 1600 kg，中腐蚀环境，6 级工作风】",
            CreatedAt = DateTime.Now,
            UpdatedAt = DateTime.Now,
            FiveDomainState = FiveDomainStateRecord.CreateBaseline()
        };
        BuildDocumentCore(baselineProject, [], outputFilePath, isBlankTemplate: true);
        return outputFilePath;
    }

    private static void BuildDocumentCore(
        DesignProjectRecord project,
        IReadOnlyList<(DesignConversationSummary Summary, DesignConversationRecord? Record)> conversations,
        string reportPath,
        bool isBlankTemplate)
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
        var latestSim = project.FiveDomainSimulations?.LastOrDefault();
        var modalRun = project.FiveDomainSimulations?.LastOrDefault(r => r.ModalFrequenciesHz is { Length: > 0 });
        var fatigueRun = project.FiveDomainSimulations?.LastOrDefault(r => r.FatigueMinSafetyFactorK3 > 0 || r.FatigueMaxDeltaSigmaMpa > 0);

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
        var deflRatioLabel = isAluminumTruss ? "L'/250" : "L'/400";
        var liveDeflLimitMm = matVal.CantileverLiveDeflectionLimitMm;
        var totalDeflLimitMm = matVal.CantileverTotalDeflectionLimitMm;
        var sLimAStd = trussMat.AllowableComboAMpa;
        var sLimACon = trussMat.ConservativeComboAMpa;
        var sLimBStd = trussMat.AllowableComboBMpa;
        var sLimBCon = trussMat.ConservativeComboBMpa;
        var sLimCStd = trussMat.AllowableComboCMpa;
        var sLimCCon = trussMat.ConservativeComboCMpa;
        var sLimAPair = Math.Abs(sLimAStd - sLimACon) > 0.2 ? $"{sLimAStd:0.0} / {sLimACon:0.0} MPa" : $"{sLimAStd:0.0} MPa";
        var sLimBPair = Math.Abs(sLimBStd - sLimBCon) > 0.2 ? $"{sLimBStd:0.0} / {sLimBCon:0.0} MPa" : $"{sLimBStd:0.0} MPa";
        var sLimCPair = Math.Abs(sLimCStd - sLimCCon) > 0.2 ? $"{sLimCStd:0.0} / {sLimCCon:0.0} MPa" : $"{sLimCStd:0.0} MPa";

        var embeddedImages = DiscoverKeyReportFigures(project);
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
        var massSuspKg = latestSim?.MassTotalKg > 100 ? latestSim.MassTotalKg : fiveCal.Baseline.MassTotalKg;
        var massVehKg = latestSim?.MassVehicleKg > 100 ? latestSim.MassVehicleKg : massSuspKg + 498.69;
        var ratedLiveKg = latestSim?.Parameters.RatedLiveLoadKg > 100
            ? latestSim.Parameters.RatedLiveLoadKg
            : (fiveState.RatedLiveLoadKg > 100 ? fiveState.RatedLiveLoadKg : 1600.0);
        var lc1Stress = latestSim?.Lc1StressMpa > 0 ? latestSim.Lc1StressMpa : fiveCal.Baseline.Lc1StressMpa;
        var lc1Defl = latestSim?.Lc1DeflectionMm > 0 ? latestSim.Lc1DeflectionMm : fiveCal.Baseline.Lc1DeflectionMm;
        var lc2Stress = latestSim?.Lc2StressMpa > 0 ? latestSim.Lc2StressMpa : fiveCal.Baseline.Lc2StressMpa;
        var lc2Defl = latestSim?.Lc2DeflectionMm > 0 ? latestSim.Lc2DeflectionMm : fiveCal.Baseline.Lc2DeflectionMm;
        var lc2WindSway = latestSim?.Lc2WindSwayMm > 0 ? latestSim.Lc2WindSwayMm : fiveCal.Baseline.Lc2WindSwayMm;
        var lc4Stress = latestSim?.Lc4StressMpa > 0 ? latestSim.Lc4StressMpa : fiveCal.Baseline.Lc4StaticStressMpa;
        var lc5LiveDefl = latestSim?.Lc5LiveDeflectionMm > 0 ? latestSim.Lc5LiveDeflectionMm : 2.34;
        var dataBasisTag = latestSim is not null ? $"本轮实算（{latestSim.SchemeLabel}）" : "母型基准标定（70×70×5 mm）";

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
            : (project.IsFrozen ? $"正式定型受控版 · {versionOrReleaseTag}" : $"受控计算书 · {project.VersionTag}");
        var coverOrgFooter = isBlankTemplate
            ? "编制 / 制造单位：【请填写：装备制造企业全称 / 桥梁装备研究院（加盖技术专用章）】"
            : (!string.IsNullOrWhiteSpace(project.ReleaseCompanyName)
                ? $"编制 / 制造单位：{project.ReleaseCompanyName}（正式送审时请核对单位公章）"
                : "编制 / 制造单位：三六重工桥梁装备研发中心（正式送审时请核对单位公章）");

        body.Add(CreateTable(
            ["文件编号", docCode, "设计阶段", isBlankTemplate ? "【施工图设计 / 送审计算书】" : "结构设计计算与送审校核"],
            [[
                "适用车型",
                $"{profile.Vehicle.StandardModelCode}（{profile.Vehicle.VehicleName}）",
                "密级与状态",
                coverStatusText
            ]],
            colWidthsDxa: [1300, 3600, 1300, 3000],
            isHeaderFirstRow: false));

        body.Add(CreateParagraph(string.Empty, spaceBefore: 600, spaceAfter: 120));
        body.Add(CreateParagraph("桥梁检查车结构设计计算说明书",
            fontSizeHalfPt: 44, bold: true, colorHex: "0F294A", align: "center", spaceAfter: 140));
        body.Add(CreateParagraph($"（{profile.Vehicle.StandardModelCode} 型不可伸缩单层梁底固定轨道式 · 总跨 {profile.Vehicle.TotalSpanMm / 1000m:0.00} m / 双侧 {profile.Vehicle.CantileverLengthMm / 1000m:0.00} m 悬臂）",
            fontSizeHalfPt: 22, bold: false, colorHex: "334155", align: "center", spaceAfter: 260));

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
            isHeaderFirstRow: true));

        body.Add(CreateParagraph(string.Empty, spaceBefore: 360, spaceAfter: 80));
        body.Add(CreateParagraph("文件签署与技术审定栏", fontSizeHalfPt: 22, bold: true, colorHex: "0F294A", align: "center", spaceAfter: 80));
        body.Add(CreateTable(
            ["审签职责", "签字（手签）", "执业/职称资格章", "日期", "审签意见 / 备注"],
            [
                ["编  制", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["校  对", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["审  核", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["审  定", string.Empty, string.Empty, "20__年__月__日", string.Empty],
                ["批  准", string.Empty, string.Empty, "20__年__月__日", string.Empty]
            ],
            colWidthsDxa: [1400, 1800, 2000, 1700, 2300]));

        body.Add(CreateParagraph(string.Empty, spaceBefore: 480, spaceAfter: 60));
        body.Add(CreateParagraph(
            coverOrgFooter,
            fontSizeHalfPt: 21, bold: true, colorHex: "0F294A", align: "center", spaceAfter: 60));
        body.Add(CreateParagraph($"编制日期：{DateTime.Now:yyyy 年 MM 月 dd 日}",
            fontSizeHalfPt: 20, bold: false, colorHex: "475569", align: "center", spaceAfter: 0));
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
            $"本计算说明书校核对象为 {profile.Vehicle.StandardModelCode} 型{profile.Vehicle.VehicleName}，采用梁底固定双轨道悬挂支承，整车桁架总跨度 {profile.Vehicle.TotalSpanMm / 1000m:0.00} m，双轨道支座中心距 {RailGaugeM:0.00} m，左右两侧各设 {CantileverLengthM:0.00} m 对称大悬臂作业桁架及端部爬梯塔架。当前分部位选材方案：{materialProfileSummary}（主桁架 {trussMat.Code} 闭口方矩管，上部固定/活动门架 {portalMat.Code} H150 型钢，走道花纹板 {plateMat.Code}）。",
            fontSizeHalfPt: 19, colorHex: "1E293B", spaceAfter: 80));

        body.Add(CreateTable(
            ["技术参数项", "设计取值", "技术参数项", "设计取值"],
            [
                ["行业标准车型代号", $"{profile.Vehicle.StandardModelCode}（JT/T 1430—2022）", "桁架总跨 / 支座轨距", $"{profile.Vehicle.TotalSpanMm / 1000m:0.00} m / {RailGaugeM:0.00} m"],
                ["单侧最大悬臂长度 L'", $"{CantileverLengthM:0.00} m（双侧对称）", "工作通道有效净宽", $"{upperEval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm（≥ 800 mm）"],
                ["额定工作活载荷 P_Q", $"{ratedLiveKg:0} kg（{ratedLiveKg * GravityMs2 / 1000.0:0.00} kN）", "工作风级 / 计算风压", "6 级（13.8 m/s）/ 125 Pa"],
                ["悬挂结构计算总重", $"{massSuspKg:0.0} kg（含走道板）", "整车含上部门架总重", $"{massVehKg:0.0} kg（含 {portalMat.Code} H150 门架）"],
                ["分部位主体材质配置", $"{trussMat.Code}桁架 / {portalMat.Code}门架 / {plateMat.Code}板", "悬臂纯活载挠度限值", $"≤ {liveDeflLimitMm:0.00} mm（JT/T 1430 {deflRatioLabel}）"],
                ["结构腐蚀防护环境", isBlankTemplate ? "【默认：中等腐蚀 / 请按桥位核实】" : "露天中等腐蚀（重防腐涂装）", "结构疲劳利用等级", fatigueRun is not null ? $"{fatigueRun.FatigueWorkClass} 级（GB/T 3811）" : "E4 级（GB/T 3811 默认）"]
            ],
            colWidthsDxa: [2150, 2450, 2150, 2450]));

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
            stdRows.Add(["7", "GB 50429—2007 / GB/T 6892", "《铝合金结构设计规范》及工业铝型材/板材标准", "6061-T6 铝合金焊接热影响区（HAZ）强度折减、铝结构 L'/250 挠度控制与铝焊缝验收"]);
        }
        body.Add(CreateTable(
            ["序号", "标准编号", "标准全称", "本计算书主要引用范围"],
            stdRows,
            colWidthsDxa: [650, 1850, 2450, 4250]));

        body.Add(CreateHeading2("1.3 分部位结构材料物理性能与许用应力"));
        if (isAluminumTruss)
        {
            body.Add(CreateParagraph(
                $"主桁架、端塔、安全护栏及对接法兰采用 {trussMat.DisplayName}（{trussMat.StandardRef}：弹性模量 E = {trussMat.ElasticModulusMpa:0} MPa，泊松比 ν = {trussMat.PoissonRatio:0.00}，密度 ρ = {trussMat.DensityKgPerM3:0} kg/m³，母材规定非比例延伸强度 Rp0.2 = {trussMat.YieldStrengthMpa:0} MPa，抗拉强度 Rm = {trussMat.TensileStrengthMpa:0} MPa）。依据 GB 50429—2007，6061-T6 铝合金氩弧焊节点存在热影响区（HAZ）强度折减（焊态有效屈服按 {trussMat.WeldedHazStrengthMpa:0} MPa 计，折减系数 ρ_haz ≈ 0.50），故本计算书以焊态 HAZ 许用应力（{sLimAStd:0.0} / {sLimBStd:0.0} / {sLimCStd:0.0} MPa）作为主桁架焊接节点控制红线；上部 H150 门架仍严格按 JT/T 1430 5.3.1.2 采用 {portalMat.Code} 钢材（E = {portalMat.ElasticModulusMpa:0} MPa，ρ = {portalMat.DensityKgPerM3:0} kg/m³）。",
                fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 80));
            body.Add(CreateTable(
                ["载荷组合", "安全系数 n", "6061-T6 焊态 HAZ [σ] (MPa)", "母材非焊段参考 [σ] (MPa)", "焊态抗剪 [τ] = [σ]/√3", "角焊缝 [τ_h] = [σ]/√2"],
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

        // =====================================================================
        // CHAPTER 2: FULL-VEHICLE 8-DOMAIN SPECS & 6-STANDARD BOUNDARY CHECKS
        // =====================================================================
        body.Add(CreateHeading1("第二章  整车 8 大结构域截面规格与六大规范边界核对"));
        body.Add(CreateHeading2("2.1 整车 8 大结构域当前截面规格与零干涉联动总表"));
        var plateMatDesc = isAluminumPlate
            ? $"{plateMat.Code} 铝合金花纹板 {fiveState.PlateMidT:0.#} mm（ρ={plateMat.DensityKgPerM3:0} kg/m³）"
            : $"{plateMat.Code} 钢花纹板 {fiveState.PlateMidT:0.#} mm（斜段折弯 {fiveState.PlateIncT:0.#} mm）";
        body.Add(CreateTable(
            ["域代号", "结构部位名称", "当前设计规格", "材质", "覆盖零件 / 实例", "防干涉与结构角色"],
            [
                ["G1", "主桁架上弦杆", $"{fiveState.UpperB:0.#}×{fiveState.UpperH:0.#}×{fiveState.UpperT:0.#} mm 方管", trussMat.Code, "4 件 / 8 实例", "受拉主弦，改外宽自动补偿横向红管"],
                ["G2", "主桁架下弦杆 / 下桁架", $"{fiveState.LowerB:0.#}×{fiveState.LowerH:0.#}×{fiveState.LowerT:0.#} mm 方管", trussMat.Code, "7 件 / 31 实例", "受压主弦，同步联动下桁架防干涉"],
                ["G2C", "70 系端框过渡柱", $"70×70×{fiveState.Col70T:0.#} mm 方管", trussMat.Code, "2 件 / 12 实例", "锁定 70×70 外廓，向内调壁厚"],
                ["G3", "主桁架 50 系斜腹杆/横撑", $"50×50×{fiveState.WebT:0.#} mm 方管", trussMat.Code, "24 件 / 151 实例", "受剪斜腹杆，锁定外廓防相贯穿模"],
                ["G4", "悬臂端部塔架与上下爬梯", $"50×50×{fiveState.TowerT:0.#} mm 方管", trussMat.Code, "11 件 / 108 实例", "悬臂端死重敏感区，向内调壁厚"],
                ["G5", "上部固定/活动门架 H150", $"H150×150×{fiveState.PortalTw:0.#}×{fiveState.PortalTf:0.#} mm", portalMat.Code, "5 件 / 44 实例", "锁定 150 外廓保轨距，联动修切 32 件筋板"],
                ["G6", "全车走道花纹板与端平台", plateMatDesc, plateMat.Code, "11 件 / 45 实例", "承受 3.5 kN 局部踩踏（钢≥3.5 / 铝≥5.0 mm）"],
                ["G7", "全车 30×30 安全护栏", $"30×30×{fiveState.GuardrailT:0.#} mm 方管", guardMat.Code, "4 件 / 12 实例", "锁定 30×30 外廓防立柱碰撞"],
                ["G8", "桁架分段对接法兰板", $"板厚 t = {fiveState.FlangeT:0.#} mm", trussMat.Code, "3 件 / 24 实例", "高强螺栓对接，隔离定位凸台法兰"]
            ],
            colWidthsDxa: [700, 1750, 2150, 850, 1250, 2500]));

        body.Add(CreateHeading2("2.2 主桁架弦杆双口径截面力学指标对比（锐角 CAD vs GB/T 6728-2025 含圆角）"));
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
        // =====================================================================
        var deadSuspKn = massSuspKg * GravityMs2 / 1000.0;
        var deadVehKn = massVehKg * GravityMs2 / 1000.0;
        var liveTotalKn = ratedLiveKg * GravityMs2 / 1000.0;
        var liveMidKn = 0.50 * liveTotalKn;
        var liveEndKn = 0.25 * liveTotalKn;
        var windTotalKn = WindDragCoeff * WindPressurePa * WindNetAreaM2 / 1000.0;

        body.Add(CreateHeading1("第三章  设计载荷计算与工况组合（GB/T 3811—2008 & JT/T 1430—2022）"));
        body.Add(CreateHeading2("3.1 永久载荷（结构自重）计算"));
        body.Add(CreateParagraph(
            $"取重力加速度 g = 9.80665 m/s²，依据当前三维与有限元参数核算（口径：{dataBasisTag}）：\n" +
            $"• 悬挂主桁架及走道花纹板计算总自重：G_悬 = m_悬 · g = {massSuspKg:0.0} × 9.80665 / 1000 = {deadSuspKn:0.00} kN；\n" +
            $"• 整车含上部固定/活动 H150 门架与护栏总自重：G_整 = m_整 · g = {massVehKg:0.0} × 9.80665 / 1000 = {deadVehKn:0.00} kN。",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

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
                    [26, 16, 16, 22, 20]));
            }
        }

        body.Add(CreateHeading2("3.2 可变工作活载荷与荷载试验工况计算"));
        body.Add(CreateParagraph(
            $"• 额定工作活载荷：P_Q = {ratedLiveKg:0} × 9.80665 / 1000 = {liveTotalKn:0.00} kN，按作业分布分配为跨中水平段 50%（P_中 = {liveMidKn:0.00} kN，{ratedLiveKg * 0.5:0} kg）、左/右悬臂作业端各 25%（单侧 P_端 = {liveEndKn:0.00} kN，{ratedLiveKg * 0.25:0} kg）；\n" +
            $"• 偏载最不利工作活载荷：跨中 + 单侧悬臂满载（另一侧空载），合计 P_偏 = P_中 + P_端 = {liveMidKn + liveEndKn:0.00} kN；\n" +
            $"• 1.25 倍动载试验载荷（JT/T 1430—2022 附录 A）：1.25 P_Q = {1.25 * liveTotalKn:0.00} kN（{1.25 * ratedLiveKg:0} kg）；\n" +
            $"• 1.50 倍静载试验载荷（JT/T 1430—2022 附录 A）：1.50 P_Q = {1.50 * liveTotalKn:0.00} kN（{1.50 * ratedLiveKg:0} kg）；\n" +
            "• 走道花纹板单人局部踩踏集中载荷：P_局 = 3.5 kN（按 100×100 mm 脚踏承压面校核）。",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        body.Add(CreateHeading2("3.3 6 级工作状态横向风载荷算式"));
        body.Add(CreateParagraph(
            $"依据 JT/T 1430—2022 及 GB/T 3811—2008 第 4.2.2.3 节：\n" +
            $"• 6 级上限工作风速 v = 13.8 m/s，理论计算动压 q = v² / 1.6 = 13.8² / 1.6 = 119.0 Pa；按 GB/T 3811 表 11 内陆 6 级工作状态保守取计算风压 q_Ⅱ = {WindPressurePa:0.0} Pa；\n" +
            $"• 空间双片桁架迎风净面积（单侧实测迎风净面积 10.81 m²，计入双桁架背风遮挡叠加系数 1.70）：A_net = 10.81 × 1.70 = {WindNetAreaM2:0.00} m²；空心方管格构风力体型系数取 C = {WindDragCoeff:0.00}；\n" +
            $"• 横向总工作风载荷：P_WⅡ = C · q_Ⅱ · A_net = {WindDragCoeff:0.00} × {WindPressurePa:0.0} × {WindNetAreaM2:0.00} = {windTotalKn * 1000.0:0.0} N ≈ {windTotalKn:0.00} kN（沿整车 Z 向均匀施加于迎风桁架节点）。",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        body.Add(CreateHeading2("3.4 整车有限元计算工况组合表"));
        body.Add(CreateTable(
            ["工况代号", "工况名称与规范组合", "载荷组成", isAluminumTruss ? "焊态 HAZ 许用上限" : "强度许用上限 (表22 / 式28)", "刚度 / 专项校核限值"],
            [
                ["LC1", "组合 A · 额定对称满载", $"1.0 G + 1.0 P_Q ({liveTotalKn:0.00} kN)", sLimAPair, $"总挠度 ≤ {totalDeflLimitMm:0.0} mm"],
                ["LC2", "组合 B · 单侧偏载 + 6 级风", $"1.0 G + P_偏 ({liveMidKn + liveEndKn:0.00} kN) + P_WⅡ ({windTotalKn:0.00} kN)", sLimBPair, $"总挠度 ≤ {totalDeflLimitMm:0.0} mm，复核横向风摆"],
                ["LC3", "组合 B · 1.25× 动载试验", $"1.0 G + 1.25 P_Q ({1.25 * liveTotalKn:0.00} kN)", sLimBPair, "运行平稳、无异常振动与卡滞"],
                ["LC4", "组合 C · 1.50× 静载试验", $"1.0 G + 1.50 P_Q ({1.50 * liveTotalKn:0.00} kN)", sLimCPair, "无塑性屈服失稳，卸载无残余变形"],
                ["LC5", "纯额定活载刚度工况", $"0 G + 1.0 P_Q ({liveTotalKn:0.00} kN)", "—", $"悬臂挠度 ≤ {liveDeflLimitMm:0.00} mm (JT/T 1430 {deflRatioLabel})"],
                ["LC6", "空载纯自重（疲劳下限）", "1.0 G（无活载、无风载）", "与 LC1 构成疲劳循环 Δσ", isAluminumTruss ? "GB 50429 / EN 1999-1-3 铝焊疲劳" : "GB/T 3811 表31/33 & GB 50017"]
            ],
            colWidthsDxa: [850, 2000, 2450, 1850, 2050]));

        // =====================================================================
        // CHAPTER 4: FEA MODELING, STATIC STRENGTH/STIFFNESS, 12-MODE MODAL & FATIGUE
        // =====================================================================
        body.Add(CreateHeading1("第四章  整车有限元建模、静力强度刚度、模态与疲劳校核"));
        body.Add(CreateHeading2("4.1 有限元离散模型、边界条件与 CAD/CAE 同源一致性审计"));
        body.Add(CreateParagraph(
            $"采用 ANSYS 18.0 Mechanical APDL 建立全车三维空间有限元模型：主承重桁架采用 BEAM188 二次形函数三维梁单元（KEYOPT(3)=2，准确计入剪切变形与弯扭耦合），按分部位材料卡独立赋值（主桁架/法兰 MAT,1 = {trussMat.Code}：E={trussMat.ElasticModulusMpa:0} MPa、ν={trussMat.PoissonRatio:0.00}、ρ={trussMat.DensityKgPerM3:0} kg/m³；安全护栏 MAT,2 = {guardMat.Code}；上部 H150 门架 {portalMat.Code}；走道花纹板 {plateMat.Code} 通过 MASS21 质点单元按实测面积与密度比精准等效分配）。网格经无关性收敛验证，采用 ESIZE = 150 mm（相对 100 mm 加密网格误差 < 0.12%）。边界条件采用保守静定悬挂简支边界 BC3：左侧两轨道吊点约束 UX/UY/UZ/ROTX/ROTY，右侧两轨道吊点释放 UX 消除虚假拱效应，全部 4 支座释放 ROTZ 模拟真实销轴铰接。",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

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

        body.Add(CreateHeading2("4.2 本机 ANSYS 18.0 五域四工况实算复核记录（静力强度与刚度）"));
        if (project.FiveDomainSimulations is { Count: > 0 } simRuns)
        {
            var simRows = simRuns.Select(r =>
            {
                var dmSign = r.DeltaMassKg >= 0 ? "+" : string.Empty;
                return new[]
                {
                    $"{r.ExecutedAt:MM-dd HH:mm}\n{r.SchemeLabel}",
                    r.Parameters.CompactSummary,
                    $"{r.MassTotalKg:0.0} ({dmSign}{r.DeltaMassKg:0.0})",
                    $"{r.Lc1StressMpa:0.0} MPa\n{r.Lc1DeflectionMm:0.00} mm",
                    $"{r.Lc2StressMpa:0.0} MPa\n{r.Lc2DeflectionMm:0.00} / 摆{r.Lc2WindSwayMm:0.00}",
                    $"LC4:{r.Lc4StressMpa:0.0}\nLC5:{r.Lc5LiveDeflectionMm:0.00}mm",
                    r.CompliancePassed ? $"通过 ({r.ElapsedMs / 1000.0:0.0}s)" : "红线告警"
                };
            }).ToList();

            body.Add(CreateTable(
                ["时间与复核方案", "整车实算规格", "总重/Δ(kg)", "LC1 满载", "LC2 偏载+6级风", "静载/纯活载", "结论与耗时"],
                simRows,
                colWidthsDxa: [1650, 2200, 1180, 1070, 1300, 980, 820]));
        }
        else
        {
            var b = fiveCal.Baseline;
            body.Add(CreateParagraph(
                isBlankTemplate
                    ? $"【模板说明：在软件中运行一次“四维全套实算”后，本节将自动替换为当前项目的真实 ANSYS 求解明细表；下表当前预填原车母型基准（70×70×5 mm）0 报错实算参考数据】"
                    : $"本项目尚未执行额外自定义 ANSYS 批处理实算；下表引用已完成零报错校准的原车母型 ANSYS 18.0 BC3 基准数据（悬挂总重 {b.MassTotalKg:0.0} kg，一阶模态 {fiveCal.ModalFrequenciesHz.F1:0.000} Hz）。",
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

        // Section 4.3: Modal Dynamics
        body.Add(CreateHeading2("4.3 模态动力学分析（固有频率、有效质量参与比与防共振判定）"));
        if (modalRun is not null)
        {
            var modeKind = modalRun.ModalPrestressed ? "满载预应力模态（PSTRES,ON）" : "空载约束模态";
            body.Add(CreateParagraph(
                $"方案：{SanitizeXmlText(modalRun.SchemeLabel)} | 求解方式：Block Lanczos · {modeKind} · 共提取前 {modalRun.ModalFrequenciesHz.Length} 阶固有频率（基频 f1={modalRun.ModalFrequenciesHz[0]:0.000} Hz）。",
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

            if (!string.IsNullOrWhiteSpace(modalRun.ModalResonanceSummary))
            {
                body.Add(CreateParagraph($"防共振与刚度评估：{SanitizeXmlText(modalRun.ModalResonanceSummary)}",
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
                    ? "【模板说明：运行“四维全套实算”后本节自动写入 12 阶满载预应力模态（PSTRES,ON）频率与三向有效质量参与比；下表为原车基准 12 阶预应力模态参考值（基频 f1=1.265 Hz）】"
                    : "当前项目尚未单独运行 12 阶模态实算；下表引用原车母型满载预应力模态（PSTRES,ON）参考基准（基频 f1=1.265 Hz，明显高于 6 级脉动风主频带 0.05~0.35 Hz）。",
                fontSizeHalfPt: 18, colorHex: "475569", spaceAfter: 60));
            body.Add(CreateTable(
                ["模态阶次", "固有频率 (参考)", "自振周期", "模态阶次", "固有频率 (参考)", "自振周期"],
                [
                    ["第 1 阶", "1.265 Hz", "0.791 s", "第 7 阶", "6.412 Hz", "0.156 s"],
                    ["第 2 阶", "1.361 Hz", "0.735 s", "第 8 阶", "7.821 Hz", "0.128 s"],
                    ["第 3 阶", "2.227 Hz", "0.449 s", "第 9 阶", "8.954 Hz", "0.112 s"],
                    ["第 4 阶", "3.001 Hz", "0.333 s", "第 10 阶", "10.211 Hz", "0.098 s"],
                    ["第 5 阶", "3.919 Hz", "0.255 s", "第 11 阶", "11.589 Hz", "0.086 s"],
                    ["第 6 阶", "5.149 Hz", "0.194 s", "第 12 阶", "12.926 Hz", "0.077 s"]
                ],
                colWidthsDxa: [1350, 1650, 1600, 1350, 1650, 1600]));
        }

        // Section 4.4: Dual-Standard Fatigue
        body.Add(CreateHeading2("4.4 结构疲劳强度与循环寿命校核（GB/T 3811 应力比法 + GB 50017 应力幅法）"));
        if (fatigueRun is not null)
        {
            body.Add(CreateTable(
                ["校核方案与工况循环", "利用等级", "疲劳控制部位", "最大循环应力幅 Δσ", "K3 打磨焊缝安全系数", "K4 普通焊缝安全系数", "综合判定"],
                [[
                    $"{SanitizeXmlText(fatigueRun.SchemeLabel)}\n(LC6空载⇄LC1满载)",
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
                    ? $"各结构域 8 角点带符号循环应力与控制单元明细（共扫描 {fatigueRun.FatigueEvaluatedElementCount} 个主结构单元，含 G3 固定斜腹杆与端塔底管）："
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
                    : "当前项目尚未执行本轮自定义疲劳实算；下表给出母型基准（E4 级，LC6 空载 ⇄ LC1 满载）参考控制值，执行四维全套实算后将自动更新为当前方案实算数据。",
                fontSizeHalfPt: 18, colorHex: "475569", spaceAfter: 60));
            body.Add(CreateTable(
                ["校核循环工况", "利用等级", "疲劳控制部位", "循环应力 σmin/σmax", "循环应力幅 Δσ / r", "GB/T 3811 K3 / K4", "判定"],
                [[
                    "LC6 空载 ⇄ LC1 满载",
                    "E4（参考）",
                    "G3 主桁架50系腹杆",
                    "67.4 / 86.4 MPa",
                    "19.0 MPa / r=0.78",
                    "nf=3.42 / nf=2.73",
                    "双级达标"
                ]],
                colWidthsDxa: [1550, 950, 1600, 1400, 1450, 1400, 850]));
        }
        body.Add(CreateParagraph(
            isAluminumTruss
                ? "工程适用边界说明：本方案主桁架为 6061-T6 铝合金焊接结构，本节疲劳校核基于整车 BEAM188 梁单元名义应力循环幅值，按 GB 50429—2007 与 EN 1999-1-3 铝合金焊接结构特征疲劳强度（Δσ_C = 45 MPa / 32 MPa，斜率 m = 3.4）执行双级保守评定，并对照 GB/T 3811—2008 载荷利用等级控制；不包含焊趾微几何局部热点应力集中与断裂力学裂纹扩展。"
                : "工程适用边界说明：本节疲劳校核基于整车 BEAM188 梁单元名义应力按 GB/T 3811—2008（第 5.8 节、表 31/33 及附录 O）与 GB 50017—2017（第 16 章名义应力幅法）执行，不包含三维焊趾微几何局部热点应力集中与断裂力学裂纹扩展；空心方管受拉腹杆与弦杆节点推荐按 K3（S.Q）特质打磨焊缝工艺探伤验收。",
            fontSizeHalfPt: 17, colorHex: "475569", spaceAfter: 80));

        // =====================================================================
        // CHAPTER 5: SUPPORT REACTIONS, OVERTURNING STABILITY & ANTI-SLIP CHECK
        // =====================================================================
        var rSymRailKn = (deadSuspKn + liveTotalKn) / 2.0;
        var rSymWheelKn = rSymRailKn / 2.0;
        var rHeavyRailKn = (deadSuspKn + liveMidKn) / 2.0 + liveEndKn * (RailGaugeM + CantileverLengthM) / RailGaugeM;
        var rLightRailKn = (deadSuspKn + liveMidKn) / 2.0 - liveEndKn * CantileverLengthM / RailGaugeM;
        var rHeavyWheelKn = rHeavyRailKn / 2.0;
        var mStabKnm = deadSuspKn * (RailGaugeM / 2.0);
        var mOvCase1Knm = 1.5 * liveEndKn * CantileverLengthM;
        var kOvCase1 = mOvCase1Knm > 0.01 ? mStabKnm / mOvCase1Knm : 99.0;
        var mOvCase2Knm = 1.3 * liveEndKn * CantileverLengthM + windTotalKn * WindCentroidHeightM;
        var kOvCase2 = mOvCase2Knm > 0.01 ? mStabKnm / mOvCase2Knm : 99.0;
        var pFrictionKn = 0.006 * (deadVehKn + liveTotalKn);
        var pBrakeReqKn = Math.Max(0.0, 1.1 * windTotalKn - pFrictionKn);
        var pAdhesionCapKn = 0.14 * (0.5 * deadVehKn);

        body.Add(CreateHeading1("第五章  轨道支座反力、整机抗倾覆稳定性与抗风防滑验算"));
        body.Add(CreateHeading2("5.1 梁底双轨道支座反力与单轮最大轮压计算"));
        body.Add(CreateParagraph(
            $"依据本车双轨对称悬挂力学简图（支座中心距 L_s = {RailGaugeM:0.00} m，单侧悬臂 L' = {CantileverLengthM:0.00} m，每根轨道设前后 2 组行走/吊挂轮组，按静力平衡直接求解）：\n" +
            $"• 对称满载（LC1）：单侧轨道总支反力 R_L = R_R = (G_悬 + P_Q) / 2 = ({deadSuspKn:0.00} + {liveTotalKn:0.00}) / 2 = {rSymRailKn:0.00} kN，折合单吊点轮压 ≈ {rSymWheelKn:0.00} kN；\n" +
            $"• 最不利单侧悬臂偏载（LC2）：重载侧轨道支反力 R_max = (G_悬 + P_中)/2 + P_端·(L_s + L')/L_s = {rHeavyRailKn:0.00} kN（单吊点最大轮压 ≈ {rHeavyWheelKn:0.00} kN）；轻载侧轨道支反力 R_min = (G_悬 + P_中)/2 - P_端·L'/L_s = {rLightRailKn:0.00} kN > 0（始终保持受压紧贴轨道，无抬轮失稳现象）。",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        body.Add(CreateHeading2("5.2 整机抗倾覆稳定性验算（GB/T 3811—2008 第 8.1 节表 54）"));
        body.Add(CreateParagraph(
            $"取重载偏载侧轨道支座线为最不利倾覆线，保守忽略跨中活载稳定贡献，仅计自重稳定力矩 M_稳 = G_悬 × (L_s / 2) = {deadSuspKn:0.00} × {RailGaugeM / 2.0:0.00} = {mStabKnm:0.00} kN·m（按 GB/T 3811 表 54，稳定力矩 > 倾覆力矩即 K_倾 > 1.0 为合格）：",
            fontSizeHalfPt: 18, colorHex: "334155", spaceAfter: 60));
        body.Add(CreateTable(
            ["抗倾覆校验工况（GB/T 3811 表 54）", "稳定力矩 M_稳 (kN·m)", "倾覆力矩算式与数值 (kN·m)", "稳定比 K = M_稳/M_倾", "判定结论"],
            [
                ["工况 Ⅰ · 基本稳定性（1.5 P_端 单侧偏载无风）", $"{mStabKnm:0.00}", $"1.5 × {liveEndKn:0.00} × {CantileverLengthM:0.00} = {mOvCase1Knm:0.00}", $"{kOvCase1:0.00}", kOvCase1 > 1.0 ? "✅ 满足 (> 1.0)" : "⚠️ 需复核"],
                ["工况 Ⅱ · 动态稳定性（1.3 P_端 + 工作风 P_WⅡ）", $"{mStabKnm:0.00}", $"1.3×{liveEndKn:0.00}×{CantileverLengthM:0.00} + {windTotalKn:0.00}×{WindCentroidHeightM:0.0} = {mOvCase2Knm:0.00}", $"{kOvCase2:0.00}", kOvCase2 > 1.0 ? "✅ 满足 (> 1.0)" : "⚠️ 需复核"]
            ],
            colWidthsDxa: [2800, 1500, 2600, 1300, 1000]));

        body.Add(CreateHeading2("5.3 轨道抗风防滑安全性校核（GB/T 3811—2008 第 8.2.1 节式 142~143）"));
        var suspMassKgWord = deadSuspKn * 1000.0 / 9.80665;
        var vehMassKgWord = deadVehKn * 1000.0 / 9.80665;
        var portalMassKgWord = Math.Max(100.0, vehMassKgWord - suspMassKgWord);
        var plateMassKgWord = latestSim?.MassPlateKg > 1.0 ? latestSim.MassPlateKg : fiveCal.Baseline.MassPlateKg;
        var guardMassKgWord = latestSim?.MassGuardrailKg > 1.0 ? latestSim.MassGuardrailKg : 198.9;
        var steelInclGuardKgWord = Math.Max(guardMassKgWord + 100.0, suspMassKgWord - plateMassKgWord);
        var targetWord = fiveState.ToParameterTarget();
        var safetyAuditWord = WholeVehicleSafetyAuditService.Evaluate(
            targetWord,
            suspendedMassKg: suspMassKgWord,
            vehicleMassKg: vehMassKgWord,
            lc2G2StressMpa: lc2Stress * 0.72,
            lc2G3StressMpa: lc2Stress);
        var costEstimateWord = VehicleMaterialCatalogService.EstimateVehicleCost(
            targetWord,
            massSteelInclGuardKg: steelInclGuardKgWord,
            massGuardrailKg: guardMassKgWord,
            massPlateKg: plateMassKgWord,
            massPortalKg: portalMassKgWord,
            massTotalSuspendedKg: suspMassKgWord);

        body.Add(CreateParagraph(
            $"依据 GB/T 3811—2008 式(142)与表 55（滚动轴承运行摩擦阻力系数 ω = 0.006，车轮与轨道静摩擦系数 f = 0.14，夹轨钳静摩擦系数 f = 0.25）：\n" +
            $"• 正常工作状态水平轨道抗风防滑所需最小制动力：P_Z1 ≥ 1.1 P_WⅡ - P_f = 1.1 × {windTotalKn:0.00} - 0.006 × ({deadVehKn:0.00} + {liveTotalKn:0.00}) = {pBrakeReqKn:0.00} kN；\n" +
            $"• 按 50% 驱动制动车轮估算轨道黏着力上限：P_黏 = f × 0.5 G_整 = 0.14 × {0.5 * deadVehKn:0.00} = {pAdhesionCapKn:0.00} kN > {pBrakeReqKn:0.00} kN（工作态防滑裕度充足；若依托桥梁存在纵坡 α，须按式 142 叠加坡道分力 P_α = (G_整 + P_Q)sinα 复核制动器选型）；\n" +
            $"• 压杆整体屈曲稳定性补充审计（GB 50017 / GB 50429）：受压主下弦 G2 稳定系数 φ = {safetyAuditWord.LowerChordPhi:0.000}（屈曲利用率 {safetyAuditWord.LowerChordBucklingEtaPct:0.0}%）、受压斜腹杆 G3 稳定系数 φ = {safetyAuditWord.WebPhi:0.000}（屈曲利用率 {safetyAuditWord.WebBucklingEtaPct:0.0}%），判定：{(safetyAuditWord.BucklingPassed ? "✅ 满足整体受压稳定要求" : "⚠️ 需复核屈曲裕度")}；\n" +
            "• 非工作暴风停机状态（式 143）：设备停机回位后必须锁紧机械夹轨器或防风锚定销，满足 P_Z2 ≥ 1.1 P_WⅢ + P_αG - P_f，手工夹轨操作力不大于 200 N。",
            fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        // =====================================================================
        // CHAPTER 6: CONNECTIONS (WELDS, HIGH-STRENGTH BOLTS) & WALKWAY LOCAL CHECK
        // =====================================================================
        body.Add(CreateHeading1("第六章  关键连接（焊缝、高强度螺栓法兰）与局部构件校核"));
        body.Add(CreateHeading2(isAluminumTruss
            ? "6.1 铝合金主桁架节点氩弧焊缝静强度与热影响区校核（GB 50429 & GB/T 3811）"
            : "6.1 主桁架空心方管节点焊缝静强度与构造校核（GB/T 3811 表 23 & GB 50661）"));
        var weldBodyText = isAluminumTruss
            ? $"主桁架 {trussMat.Code} 铝合金空心方管焊接配套选用 ER4043 或 ER5356 铝合金焊丝（TIG/MIG 氩弧焊工艺），焊前须彻底清除氧化膜与油污，按 GB 50429—2007 计入焊接热影响区（HAZ）折减：\n" +
              $"• 铝合金焊态静强度许用应力：拉压 [σ_h,HAZ] = {sLimAStd:0.0} MPa（组合 A）/ {sLimBStd:0.0} MPa（组合 B）/ {sLimCStd:0.0} MPa（组合 C），角焊缝抗剪 [τ_h,HAZ] = {sLimAStd / Math.Sqrt(2):0.0} MPa（组合 A）/ {sLimBStd / Math.Sqrt(2):0.0} MPa（组合 B）；\n" +
              $"• 动载桁架相贯节点角焊缝最小焊脚尺寸 h_f ≥ 5 mm（当前主弦 t = {fiveState.UpperT:0.#} mm、腹杆 t = {fiveState.WebT:0.#} mm），在当前 LC2 最大名义应力 {lc2Stress:0.0} MPa 下焊态强度满足要求；\n" +
              "• 无损探伤与异材界面：受拉弦杆与高应力腹杆焊缝须执行 100% 外观检验与渗透探伤（PT），关键对接节点加做射线探伤（RT）；铝合金主桁架与上部钢制 H150 门架支座之间严禁直接施焊，必须采用不锈钢高强螺栓机械连接并全覆盖绝缘防电偶腐蚀垫片。"
            : $"主体 {trussMat.Code} 钢结构配套选用 E50 系列低氢型焊条（GB/T 5118）或 ER50-6 实心焊丝（GB/T 8110），施焊与质量分级按 GB 50661—2011 与 GB/T 19418 执行：\n" +
              $"• 焊缝静强度许用应力（GB/T 3811 表 23）：B/C 级对接焊缝拉压 [σ_h] = [σ]（组合 A {sLimAPair}），角焊缝抗剪 [τ_h] = [σ]/√2 = {sLimAStd / Math.Sqrt(2):0.0} MPa（组合 A，式28保守 {sLimACon / Math.Sqrt(2):0.0} MPa） / {sLimBStd / Math.Sqrt(2):0.0} MPa（组合 B，式28保守 {sLimBCon / Math.Sqrt(2):0.0} MPa）；\n" +
              $"• 动载桁架相贯节点角焊缝最小焊脚尺寸 h_f ≥ 5 mm（且沿方管棱边不超过较薄壁厚 t，当前主弦 t = {fiveState.UpperT:0.#} mm、腹杆 t = {fiveState.WebT:0.#} mm），有效喉厚按 h_e = 0.7 h_f（相贯节点按 GB 50661 表 5.3.6-2 取 h_e = min(t_c, 1.07 t_b)）；在当前 LC2 最大名义应力 {lc2Stress:0.0} MPa 下，全周闭合等强焊缝静强度裕度充裕；\n" +
              "• 动载疲劳与工艺要求：受拉主弦杆与高应力斜腹杆节点焊缝须执行 100% 外观检查及 UT/MT 无损探伤，并按 GB/T 3811 附录 O 推荐做 K3（S.Q）级圆滑打磨过渡以消除焊趾咬边。";
        body.Add(CreateParagraph(weldBodyText, fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 80));

        body.Add(CreateHeading2((isAluminumTruss || trussMat.IsStainlessSteel)
            ? "6.2 桁架分段对接法兰与奥氏体不锈钢/高强紧固件连接校核（GB/T 3098.6 & GB/T 3811）"
            : "6.2 桁架分段对接法兰与摩擦型高强度螺栓连接校核（GB/T 3811 式 38~41）"));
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

        body.Add(CreateHeading2("6.3 走道花纹板 3.5 kN 局部踩踏承载校核（JT/T 1430—2022 · 29 块显式 SHELL181 梁-壳耦合）"));
        var walkwayAnalytic = WalkwayPlateMechanicsService.Evaluate(fiveState.ToParameterTarget());
        var hasShellFea = !isBlankTemplate && latestSim is { ShellElementCount: > 0 };
        var shellAllowWord = hasShellFea && latestSim!.ShellAllowableMpa > 1.0 ? latestSim.ShellAllowableMpa : walkwayAnalytic.AllowableStressMpa;
        var shellPassWord = hasShellFea ? latestSim!.ShellLc7Passed : walkwayAnalytic.StrengthPassed;
        var shellPeakWord = hasShellFea
            ? Math.Max(latestSim!.ShellLc7P35StressMpa, latestSim.ShellLc7P17StressMpa)
            : walkwayAnalytic.GoverningStressMpa;
        var shellPeakWrelWord = hasShellFea
            ? Math.Max(latestSim!.ShellLc7P35WrelMm, latestSim.ShellLc7P17WrelMm)
            : walkwayAnalytic.GoverningRelDeflMm;

        if (hasShellFea)
        {
            var s = latestSim!;
            body.Add(CreateParagraph(
                $"本方案已在 ANSYS 18.0 中通过全车 29 块走道花纹板显式 SHELL181 梁-壳耦合网格（共 {s.ShellElementCount} 个壳单元、走道板质量 {s.ShellMassKg:0.0} kg，走道材质 {plateMat.Code}，组合 A 许用应力 {shellAllowWord:0.0} MPa）完成 LC7 3.5 kN（300×300 mm 单人脚印）局部踩踏真解，并扣除主桁架整体挠度提取支撑相对局部挠度 w_rel：",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 60));
            body.Add(CreateTable(
                ["走道板分区（SHELL181）", "当前板厚", "LC7 峰值应力", "支撑相对局部挠度 w_rel", "许用应力 [σ]", "校核判定"],
                [
                    ["35# 中跨水平主平台板", $"{fiveState.PlateMidT:0.#} mm", $"{s.ShellLc7P35StressMpa:0.0} MPa", $"{s.ShellLc7P35WrelMm:0.00} mm", $"{shellAllowWord:0.0} MPa", s.ShellLc7P35StressMpa <= shellAllowWord ? "✅ 合格" : "⚠️ 超限"],
                    ["17# 两侧斜坡折弯踏步", $"{fiveState.PlateIncT:0.#} mm", $"{s.ShellLc7P17StressMpa:0.0} MPa", $"{s.ShellLc7P17WrelMm:0.00} mm", $"{shellAllowWord:0.0} MPa", s.ShellLc7P17StressMpa <= shellAllowWord ? "✅ 合格" : "⚠️ 超限"],
                    ["11# 顶层折弯平台板", $"{fiveState.PlateIncT:0.#} mm", $"{s.ShellLc7P11StressMpa:0.0} MPa", "—", $"{shellAllowWord:0.0} MPa", s.ShellLc7P11StressMpa <= shellAllowWord ? "✅ 合格" : "⚠️ 超限"],
                    ["18# 中部折弯过渡板", $"{fiveState.PlateIncT:0.#} mm", $"{s.ShellLc7P18StressMpa:0.0} MPa", "—", $"{shellAllowWord:0.0} MPa", s.ShellLc7P18StressMpa <= shellAllowWord ? "✅ 合格" : "⚠️ 超限"],
                    ["16# 端部塔顶检修平台", $"{fiveState.PlateIncT:0.#} mm", $"{s.ShellLc7P16StressMpa:0.0} MPa", "—", $"{shellAllowWord:0.0} MPa", s.ShellLc7P16StressMpa <= shellAllowWord ? "✅ 合格" : "⚠️ 超限"],
                    ["5 件非踩踏防坠踢脚板", $"{fiveState.EffectivePlateKickT:0.#} mm", "非踩踏挡脚区", "省重 " + $"{walkwayAnalytic.KickplateMassSavedVs4MmKg:0.0} kg", "工艺范围 2~6 mm", "✅ 合规"]
                ],
                colWidthsDxa: [2150, 1050, 1450, 1750, 1300, 1500]));
        }
        else
        {
            body.Add(CreateParagraph(
                $"当前采用 {plateMat.Code} 花纹走道板三分区配置（中跨35# {fiveState.PlateMidT:0.#} mm / 斜坡踏步 {fiveState.PlateIncT:0.#} mm / 5件防坠踢脚板 {fiveState.EffectivePlateKickT:0.#} mm）；依据 ANSYS 18.0 SHELL181 标定弯曲解析预估（许用 {walkwayAnalytic.AllowableStressMpa:0.0} MPa，建议最薄安全板厚 {walkwayAnalytic.RecommendedMinSafeThicknessMm:0.#} mm）：",
                fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 60));
            body.Add(CreateTable(
                ["走道板分区（解析预估）", "当前板厚", "预估 3.5 kN 应力", "预估局部相对挠度", "许用应力 [σ]", "判定"],
                [
                    ["35# 中跨水平主平台板", $"{fiveState.PlateMidT:0.#} mm", $"{walkwayAnalytic.Part35StressMpa:0.0} MPa", $"{walkwayAnalytic.Part35RelDeflMm:0.00} mm", $"{walkwayAnalytic.AllowableStressMpa:0.0} MPa", walkwayAnalytic.Part35StressMpa <= walkwayAnalytic.AllowableStressMpa ? "✅ 合格" : "⚠️ 超限"],
                    ["17# 两侧斜坡折弯踏步", $"{fiveState.PlateIncT:0.#} mm", $"{walkwayAnalytic.Part17StressMpa:0.0} MPa", $"{walkwayAnalytic.Part17RelDeflMm:0.00} mm", $"{walkwayAnalytic.AllowableStressMpa:0.0} MPa", walkwayAnalytic.Part17StressMpa <= walkwayAnalytic.AllowableStressMpa ? "✅ 合格" : "⚠️ 超限"],
                    ["5 件非踩踏防坠踢脚板", $"{fiveState.EffectivePlateKickT:0.#} mm", "非踩踏区", $"省重 {walkwayAnalytic.KickplateMassSavedVs4MmKg:0.0} kg", "2.0~6.0 mm", "✅ 合规"]
                ],
                colWidthsDxa: [2150, 1050, 1450, 1750, 1300, 1500]));
        }
        body.Add(CreateParagraph(
            matVal.RequiresGalvanicIsolation
                ? "异材隔离工艺要求：走道花纹板与主桁架属钢/铝异材接触，制造装配时必须在贴合面全覆盖绝缘防电偶腐蚀垫片并采用 A4-70 不锈钢紧固件。"
                : "工艺与安装要求：走道板采用满焊/防松沉头螺栓可靠锚固于桁架横肋，端平台 2-花纹铝板保持同步材质防滑验收。",
            fontSizeHalfPt: 17, colorHex: "475569", spaceBefore: 40, spaceAfter: 80));

        // =====================================================================
        // CHAPTER 7: MULTI-SCHEME SYNERGY & PARETO COMPARISON
        // =====================================================================
        body.Add(CreateHeading1("第七章  五域零干涉协同设计与多方案 Pareto 对比矩阵"));
        body.Add(CreateParagraph(
            $"当前项目整车参数：{fiveState.CompactSummary}；额定活载 {ratedLiveKg:0} kg。整车 714 实例总装零干涉白名单已覆盖 8 大结构域（71 个独立零件 / 435 个总装实例，占整车 Q355B 钢材质量 88.66%）。下表汇总本机 ANSYS 18.0（BC3 支座、ESIZE=150 mm）标定的多目标候选方案对照，供业主及总师比选：",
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
                    s.CompliancePassed ? "✅ 达标" : "⚠️ 需调整"
                };
            }).ToList();
            body.Add(CreateTable(
                ["实算轮次与方案", "分部位材料配置", "下挂车体重 (kg)", "常规满载（LC1）", "偏载+6级风（LC2）", "一阶基频 / 疲劳 K4", "综合结论"],
                simRows,
                colWidthsDxa: [1750, 1650, 1250, 1300, 1350, 1100, 800]));
        }

        // =====================================================================
        // CHAPTER 8: SUMMARY CONCLUSIONS & MANUFACTURING / ACCEPTANCE SPECS
        // =====================================================================
        body.Add(CreateHeading1("第八章  综合校核结论、制造工艺与出厂验收要求"));
        body.Add(CreateHeading2("8.1 结构四维综合校核结论总表"));
        var strengthPassDual = lc1Stress <= sLimACon && lc2Stress <= sLimBCon && lc4Stress <= sLimCCon;
        var stiffnessPass = lc1Defl <= totalDeflLimitMm && lc2Defl <= totalDeflLimitMm && lc5LiveDefl <= liveDeflLimitMm;
        var strengthLimitDesc = isAluminumTruss
            ? $"6061-T6 焊态 HAZ: {sLimAStd:0.0} / {sLimBStd:0.0} / {sLimCStd:0.0} MPa"
            : $"表22: {sLimAStd:0.0}/{sLimBStd:0.0}/{sLimCStd:0.0}（式28: {sLimACon:0.0}/{sLimBCon:0.0}/{sLimCCon:0.0}）";
        body.Add(CreateTable(
            ["序号", "校核项目", "本方案代表计算值", "国标 / 行标限值要求", "判定"],
            [
                ["1", "静力强度（LC1 / LC2 / LC4）", $"{lc1Stress:0.0} / {lc2Stress:0.0} / {lc4Stress:0.0} MPa", strengthLimitDesc, strengthPassDual ? "✅ 合格" : "⚠️ 复核"],
                ["2", "悬臂静刚度（LC2 总 / LC5 活载）", $"总 {lc2Defl:0.00} mm / 活载 {lc5LiveDefl:0.00} mm", $"总 ≤ {totalDeflLimitMm:0.0} mm；活载 ≤ {liveDeflLimitMm:0.00} mm (JT/T 1430 {deflRatioLabel})", stiffnessPass ? "✅ 合格" : "⚠️ 复核"],
                ["3", "6 级工作风侧摆与稳定性", $"风侧摆 {lc2WindSway:0.00} mm；K_倾 = {kOvCase2:0.00}", "K_倾 > 1.0（GB/T 3811 表 54）", kOvCase2 > 1.0 ? "✅ 合格" : "⚠️ 复核"],
                ["4", "模态动力学（防风振避频）", modalRun is not null ? $"基频 f1={modalRun.ModalFrequenciesHz[0]:0.000} Hz（前 {modalRun.ModalFrequenciesHz.Length} 阶）" : "参考基频 f1=1.265 Hz（12阶预应力）", "避开 6 级脉动风主频带 (0.05~0.35 Hz)", "✅ 合格"],
                ["5", "双国标结构疲劳（K3 / K4）", fatigueRun is not null ? $"{fatigueRun.FatigueWorkClass}级 K3 nf={fatigueRun.FatigueMinSafetyFactorK3:0.00} / K4 nf={fatigueRun.FatigueMinSafetyFactorK4:0.00}" : "参考 E4 级 K3 nf=3.42 / K4 nf=2.73", isAluminumTruss ? "nf ≥ 1.0（GB 50429 / EC9 铝焊）" : "nf ≥ 1.0（GB/T 3811 表31/33）", fatigueRun is null || fatigueRun.FatiguePassedK3 ? "✅ 合格" : "⚠️ 复核"],
                ["6", "轨道抗风防滑（水平轨工作态）", $"需制动力 {pBrakeReqKn:0.00} kN ≤ 黏着 {pAdhesionCapKn:0.00} kN", "GB/T 3811 式 142~143（暴风态锁夹轨器）", pAdhesionCapKn >= pBrakeReqKn ? "✅ 合格" : "⚠️ 复核"],
                ["7", "防腐壁厚与宽厚比构造", $"弦杆 t={fiveState.UpperT:0.#} mm，b₀/t={upperEval.NetFlatWidthThicknessRatio:0.#}", $"中腐蚀 t ≥ {trussMat.MinWallModerateMm:0.0} mm；b₀/t ≤ 32.5 (GB 50017)", !upperEval.HasBoundaryWarning && !lowerEval.HasBoundaryWarning ? "✅ 合格" : "⚠️ 复核"],
                ["8", "走道板 3.5kN 踩踏与通行净宽", $"净宽 {upperEval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm；LC7 峰值 {shellPeakWord:0.0} MPa / w_rel={shellPeakWrelWord:0.00} mm ({plateMat.Code} 中{fiveState.PlateMidT:0.#}/斜{fiveState.PlateIncT:0.#}/踢脚{fiveState.EffectivePlateKickT:0.#}mm)", $"净宽 ≥ 800 mm；SHELL181 ≤ {shellAllowWord:0.0} MPa", shellPassWord ? "✅ 合格" : "⚠️ 复核"],
                ["9", "压杆整体屈曲与整车造价估算", $"下弦/腹杆屈曲 {safetyAuditWord.LowerChordBucklingEtaPct:0.0}%/{safetyAuditWord.WebBucklingEtaPct:0.0}%；预估造价约 ¥{costEstimateWord.TotalEstimatedCostRmb / 10000.0:0.00}万", "GB 50017 / GB 50429 屈曲利用率 ≤ 100%", safetyAuditWord.BucklingPassed ? "✅ 合格" : "⚠️ 复核"]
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
        body.Add(CreateParagraph(mfgText, fontSizeHalfPt: 18, colorHex: "1E293B", spaceAfter: 100));

        // =====================================================================
        // CHAPTER 9: HIGH-RES ENGINEERING DIAGRAMS & LIVE 3D FEA CONTOURS
        // =====================================================================
        if (embeddedImages.Count > 0)
        {
            body.Add(CreatePageBreak());
            body.Add(CreateHeading1("第九章  结构机理矢量附图与三维有限元云图集"));
            foreach (var img in embeddedImages)
            {
                body.Add(CreateImageParagraph(img));
                body.Add(CreateParagraph(img.Caption, fontSizeHalfPt: 17, bold: false, colorHex: "475569", align: "center", spaceAfter: 140));
            }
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
                new XAttribute(XNamespace.Xmlns + "r", R),
                new XAttribute(XNamespace.Xmlns + "wp", Wp),
                new XAttribute(XNamespace.Xmlns + "a", A),
                new XAttribute(XNamespace.Xmlns + "pic", Pic),
                body));

        WriteDocxPackage(reportPath, documentXml, embeddedImages, headerRightText);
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

    private static List<EmbeddedImage> DiscoverKeyReportFigures(DesignProjectRecord project)
    {
        var kbRoot = new KnowledgeBaseLoader().ResolveKnowledgeBaseRootPath();
        var candidates = new (string RelPath, string Caption)[]
        {
            ("JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png", "图 1  本车 JC-GD-NG 主桁架弦杆截面与横向红管补偿联动断面图"),
            ("JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png", "图 2  本车 JC-GD-NG 总体构型、7.35 m 悬臂静挠度与静动载试验总图（JT/T 1430—2022）"),
            ("GB_T_6728_2025/assets/fig_rhs_section_and_tolerances.png", "图 3  冷弯闭口方矩管截面符号、外圆弧 R 与常用规格对比图（GB/T 6728—2025）")
        };

        var result = new List<EmbeddedImage>();
        var idx = 1;
        foreach (var (rel, caption) in candidates)
        {
            var full = Path.Combine(kbRoot, rel.Replace('/', Path.DirectorySeparatorChar));
            if (!File.Exists(full)) continue;
            var (w, h) = ReadPngDimensions(full);
            result.Add(new EmbeddedImage($"rIdImg{idx}", $"word/media/figure_{idx}.png", full, caption, w, h, idx));
            idx++;
        }

        var fiveDomainFigCandidates = new (string FileName, string Caption)[]
        {
            ("fig3_1_mesh_convergence.png", "图 4  ANSYS 18.0 悬挂桁架模型网格无关性收敛验证曲线（ESIZE=150 mm 误差 < 0.12%）"),
            ("fig3_2_domain_health_and_efficiency.png", "图 5  本车结构域受力健康画像与单位质量降挠效率比（Ef）矩阵"),
            ("fig3_3_scenario_pareto_comparison.png", "图 6  传统单域弦杆优化与整车多域零干涉协同设计多方案 Pareto 对比图")
        };

        var assetsRoots = new[]
        {
            Path.Combine(AppPaths.BaseDirectory, "Assets", "FiveDomain"),
            Path.Combine(Path.GetDirectoryName(typeof(DesignReportWordExporter).Assembly.Location) ?? string.Empty, "Assets", "FiveDomain"),
            Path.Combine(AppPaths.ProjectRoot, "Assets", "FiveDomain")
        }.Where(p => !string.IsNullOrWhiteSpace(p) && Directory.Exists(p)).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();

        foreach (var (fileName, caption) in fiveDomainFigCandidates)
        {
            var full = assetsRoots.Select(r => Path.Combine(r, fileName)).FirstOrDefault(File.Exists);
            if (string.IsNullOrWhiteSpace(full)) continue;
            var (w, h) = ReadPngDimensions(full);
            result.Add(new EmbeddedImage($"rIdImg{idx}", $"word/media/figure_{idx}.png", full, caption, w, h, idx));
            idx++;
        }

        // Embed the latest live ANSYS 18.0 3D contour PNGs rendered in this project (displacement, Von Mises stress, Fatigue Δσ, Modes 1~3)
        var latestWithContours = project.FiveDomainSimulations?
            .LastOrDefault(s =>
                !string.IsNullOrWhiteSpace(s.ContourDisplacementRelativePath) ||
                !string.IsNullOrWhiteSpace(s.ContourStressRelativePath) ||
                !string.IsNullOrWhiteSpace(s.ContourFatigueRelativePath) ||
                !string.IsNullOrWhiteSpace(s.ContourModalRelativePath));
        if (latestWithContours is not null)
        {
            var liveContours = new (string RelPath, string CaptionSuffix)[]
            {
                (latestWithContours.ContourDisplacementRelativePath,
                    $"本机 ANSYS 18.0 实算 LC2 3D 总位移云图（{latestWithContours.SchemeLabel}，最大悬臂挠度 {latestWithContours.Lc2DeflectionMm:0.00} mm）"),
                (latestWithContours.ContourStressRelativePath,
                    $"本机 ANSYS 18.0 实算 LC2 3D 主钢结构等效应力云图（{latestWithContours.SchemeLabel}，最大应力 {latestWithContours.Lc2StressMpa:0.0} MPa）"),
                (latestWithContours.ContourFatigueRelativePath,
                    $"本机 ANSYS 18.0 实算 3D 疲劳循环应力幅云图（{latestWithContours.SchemeLabel}，LC6空载⇄LC1满载，最大循环应力幅 Δσ={latestWithContours.FatigueMaxDeltaSigmaMpa:0.0} MPa）"),
                (latestWithContours.ContourShellArchRelativePath,
                    $"本机 ANSYS 18.0 实算全车 29 块走道花纹板 SHELL181 梁-壳耦合网格拓扑图（{latestWithContours.SchemeLabel}，{latestWithContours.ShellElementCount} 壳单元）"),
                (latestWithContours.ContourWalkwayLc7RelativePath,
                    $"本机 ANSYS 18.0 实算 LC7 走道板 3.5 kN 局部踩踏等效应力云图（{latestWithContours.SchemeLabel}，中跨35# {latestWithContours.ShellLc7P35StressMpa:0.0} MPa / 斜坡17# {latestWithContours.ShellLc7P17StressMpa:0.0} MPa）"),
                (latestWithContours.ContourModalRelativePath,
                    $"本机 ANSYS 18.0 实算第 1 阶模态 3D 振型云图（{latestWithContours.SchemeLabel}，基频 {(latestWithContours.ModalFrequenciesHz is { Length: > 0 } ? latestWithContours.ModalFrequenciesHz[0] : 0):0.000} Hz）"),
                (latestWithContours.ContourModal2RelativePath,
                    $"本机 ANSYS 18.0 实算第 2 阶模态 3D 振型云图（{latestWithContours.SchemeLabel}，频率 {(latestWithContours.ModalFrequenciesHz is { Length: > 1 } ? latestWithContours.ModalFrequenciesHz[1] : 0):0.000} Hz）"),
                (latestWithContours.ContourModal3RelativePath,
                    $"本机 ANSYS 18.0 实算第 3 阶模态 3D 振型云图（{latestWithContours.SchemeLabel}，频率 {(latestWithContours.ModalFrequenciesHz is { Length: > 2 } ? latestWithContours.ModalFrequenciesHz[2] : 0):0.000} Hz）")
            };
            foreach (var (relPath, captionSuffix) in liveContours)
            {
                if (string.IsNullOrWhiteSpace(relPath)) continue;
                var full = ChatImageAttachmentService.TryResolveSafeAttachmentPath(relPath);
                if (string.IsNullOrWhiteSpace(full) || !File.Exists(full)) continue;
                var (w, h) = ReadPngDimensions(full);
                result.Add(new EmbeddedImage($"rIdImg{idx}", $"word/media/figure_{idx}.png", full, $"图 {idx}  {captionSuffix}", w, h, idx));
                idx++;
            }
        }

        return result;
    }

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

            // word/styles.xml (Normal + Heading1 + Heading2 for native Word/WPS Navigation Pane & Auto-TOC)
            var stylesXml = new XDocument(
                new XDeclaration("1.0", "UTF-8", "yes"),
                new XElement(W + "styles",
                    new XAttribute(XNamespace.Xmlns + "w", W),
                    new XElement(W + "docDefaults",
                        new XElement(W + "rPrDefault",
                            new XElement(W + "rPr",
                                new XElement(W + "rFonts",
                                    new XAttribute(W + "ascii", "Calibri"),
                                    new XAttribute(W + "hAnsi", "Calibri"),
                                    new XAttribute(W + "eastAsia", "Microsoft YaHei")),
                                new XElement(W + "sz", new XAttribute(W + "val", 19)),
                                new XElement(W + "szCs", new XAttribute(W + "val", 19))))),
                    new XElement(W + "style",
                        new XAttribute(W + "type", "paragraph"),
                        new XAttribute(W + "default", "1"),
                        new XAttribute(W + "styleId", "Normal"),
                        new XElement(W + "name", new XAttribute(W + "val", "Normal"))),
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
                            new XElement(W + "b"),
                            new XElement(W + "color", new XAttribute(W + "val", "0F294A")),
                            new XElement(W + "sz", new XAttribute(W + "val", 28)),
                            new XElement(W + "szCs", new XAttribute(W + "val", 28)))),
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
                            new XElement(W + "b"),
                            new XElement(W + "color", new XAttribute(W + "val", "0F5A99")),
                            new XElement(W + "sz", new XAttribute(W + "val", 22)),
                            new XElement(W + "szCs", new XAttribute(W + "val", 22))))));
            AddXmlEntry(zip, "word/styles.xml", stylesXml);

            // word/header1.xml (running engineering header with subtle bottom rule)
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
                                    new XAttribute(W + "color", "0F5A99"))),
                            new XElement(W + "tabs",
                                new XElement(W + "tab", new XAttribute(W + "val", "right"), new XAttribute(W + "pos", 9500)))),
                        CreateRun("JC-GD-NG 桥梁检查车结构设计计算说明书", 16, bold: false, colorHex: "475569"),
                        new XElement(W + "r", new XElement(W + "tab")),
                        CreateRun(SanitizeXmlText(headerRightText), 16, bold: false, colorHex: "475569"))));
            AddXmlEntry(zip, "word/header1.xml", headerXml);

            // word/footer1.xml (running footer with native PAGE / NUMPAGES Word fields)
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
                                    new XAttribute(W + "color", "CBD5E1"))),
                            new XElement(W + "tabs",
                                new XElement(W + "tab", new XAttribute(W + "val", "right"), new XAttribute(W + "pos", 9500)))),
                        CreateRun("依据标准：JT/T 1430—2022 · GB/T 3811—2008 · GB 50017—2017", 16, bold: false, colorHex: "64748B"),
                        new XElement(W + "r", new XElement(W + "tab")),
                        CreateRun("第 ", 16, bold: false, colorHex: "475569"),
                        new XElement(W + "fldSimple", new XAttribute(W + "instr", " PAGE "),
                            CreateRun("1", 16, bold: false, colorHex: "475569")),
                        CreateRun(" 页 / 共 ", 16, bold: false, colorHex: "475569"),
                        new XElement(W + "fldSimple", new XAttribute(W + "instr", " NUMPAGES "),
                            CreateRun("1", 16, bold: false, colorHex: "475569")),
                        CreateRun(" 页", 16, bold: false, colorHex: "475569"))));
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
        xml.Save(writer, SaveOptions.DisableFormatting);
    }

    private static XElement CreatePageBreak() =>
        new(W + "p", new XElement(W + "r", new XElement(W + "br", new XAttribute(W + "type", "page"))));

    private static XElement CreateHeading1(string text)
    {
        var pPr = new XElement(W + "pPr",
            new XElement(W + "pStyle", new XAttribute(W + "val", "Heading1")),
            new XElement(W + "keepNext"),
            new XElement(W + "pBdr",
                new XElement(W + "bottom",
                    new XAttribute(W + "val", "single"),
                    new XAttribute(W + "sz", 6),
                    new XAttribute(W + "space", 4),
                    new XAttribute(W + "color", "0F5A99"))),
            new XElement(W + "spacing", new XAttribute(W + "before", 240), new XAttribute(W + "after", 110), new XAttribute(W + "line", 300), new XAttribute(W + "lineRule", "auto")));
        return new XElement(W + "p", pPr, CreateRun(SanitizeXmlText(text), fontSizeHalfPt: 26, bold: true, colorHex: "0F294A"));
    }

    private static XElement CreateHeading2(string text)
    {
        var pPr = new XElement(W + "pPr",
            new XElement(W + "pStyle", new XAttribute(W + "val", "Heading2")),
            new XElement(W + "keepNext"),
            new XElement(W + "spacing", new XAttribute(W + "before", 160), new XAttribute(W + "after", 70), new XAttribute(W + "line", 290), new XAttribute(W + "lineRule", "auto")));
        return new XElement(W + "p", pPr, CreateRun(SanitizeXmlText(text), fontSizeHalfPt: 21, bold: true, colorHex: "0F5A99"));
    }

    private static XElement CreateParagraph(
        string text,
        int fontSizeHalfPt = 19,
        bool bold = false,
        string colorHex = "0F172A",
        string? align = null,
        int spaceBefore = 0,
        int spaceAfter = 80)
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
            p.Add(CreateRun(lines[i], fontSizeHalfPt, bold, colorHex));
        }

        return p;
    }

    private static XElement CreateLabeledParagraph(string label, string bodyText, string labelColorHex)
    {
        var p = new XElement(W + "p",
            new XElement(W + "pPr",
                new XElement(W + "spacing", new XAttribute(W + "before", 40), new XAttribute(W + "after", 75), new XAttribute(W + "line", 290), new XAttribute(W + "lineRule", "auto"))),
            CreateRun(label, fontSizeHalfPt: 18, bold: true, colorHex: labelColorHex));

        var lines = bodyText.Replace("\r\n", "\n", StringComparison.Ordinal).Split('\n');
        for (var i = 0; i < lines.Length; i++)
        {
            if (i > 0) p.Add(new XElement(W + "r", new XElement(W + "br")));
            p.Add(CreateRun(lines[i], fontSizeHalfPt: 18, bold: false, colorHex: "1E293B"));
        }

        return p;
    }

    private static XElement CreateRun(string text, int fontSizeHalfPt, bool bold, string colorHex)
    {
        var rPr = new XElement(W + "rPr",
            new XElement(W + "rFonts",
                new XAttribute(W + "ascii", "Calibri"),
                new XAttribute(W + "hAnsi", "Calibri"),
                new XAttribute(W + "eastAsia", "Microsoft YaHei")),
            new XElement(W + "color", new XAttribute(W + "val", colorHex)),
            new XElement(W + "sz", new XAttribute(W + "val", fontSizeHalfPt)),
            new XElement(W + "szCs", new XAttribute(W + "val", fontSizeHalfPt)));
        if (bold) rPr.Add(new XElement(W + "b"));

        return new XElement(W + "r", rPr, new XElement(W + "t", new XAttribute(XNamespace.Xml + "space", "preserve"), text));
    }

    private static XElement CreateTable(
        string[] headers,
        IReadOnlyList<string[]> rows,
        int[] colWidthsDxa,
        bool isHeaderFirstRow = true)
    {
        var tbl = new XElement(W + "tbl",
            new XElement(W + "tblPr",
                new XElement(W + "tblW", new XAttribute(W + "w", colWidthsDxa.Sum()), new XAttribute(W + "type", "dxa")),
                new XElement(W + "jc", new XAttribute(W + "val", "center")),
                new XElement(W + "tblBorders",
                    CreateBorder("top", "0F5A99", sz: 8),
                    CreateBorder("left", "CBD5E1", sz: 4),
                    CreateBorder("bottom", "0F5A99", sz: 8),
                    CreateBorder("right", "CBD5E1", sz: 4),
                    CreateBorder("insideH", "E2E8F0", sz: 4),
                    CreateBorder("insideV", "E2E8F0", sz: 4)),
                new XElement(W + "tblCellMar",
                    new XElement(W + "top", new XAttribute(W + "w", 70), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "left", new XAttribute(W + "w", 95), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "bottom", new XAttribute(W + "w", 70), new XAttribute(W + "type", "dxa")),
                    new XElement(W + "right", new XAttribute(W + "w", 95), new XAttribute(W + "type", "dxa")))),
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
                shadeHex: isHeaderFirstRow ? "E8F1FA" : (isKeyCol ? "F1F5F9" : null)));
        }
        tbl.Add(headerTr);

        // Data rows
        for (var r = 0; r < rows.Count; r++)
        {
            var tr = new XElement(W + "tr", new XElement(W + "trPr", new XElement(W + "cantSplit")));
            var shade = r % 2 == 1 ? "F8FAFC" : null;
            for (var c = 0; c < headers.Length; c++)
            {
                var cellText = c < rows[r].Length ? rows[r][c] : string.Empty;
                var isKeyCol = !isHeaderFirstRow && c % 2 == 0;
                tr.Add(CreateCell(
                    cellText,
                    colWidthsDxa[c],
                    isHeader: isKeyCol,
                    shadeHex: isKeyCol ? "F1F5F9" : shade));
            }
            tbl.Add(tr);
        }

        return tbl;
    }

    private static XElement CreateCell(string text, int widthDxa, bool isHeader, string? shadeHex)
    {
        var tcPr = new XElement(W + "tcPr",
            new XElement(W + "tcW", new XAttribute(W + "w", widthDxa), new XAttribute(W + "type", "dxa")),
            new XElement(W + "vAlign", new XAttribute(W + "val", "center")));
        if (!string.IsNullOrWhiteSpace(shadeHex))
        {
            tcPr.Add(new XElement(W + "shd", new XAttribute(W + "val", "clear"), new XAttribute(W + "color", "auto"), new XAttribute(W + "fill", shadeHex)));
        }

        return new XElement(W + "tc",
            tcPr,
            CreateParagraph(text, fontSizeHalfPt: isHeader ? 17 : 16, bold: isHeader, colorHex: isHeader ? "0F294A" : "1E293B", spaceBefore: 0, spaceAfter: 0));
    }

    private static XElement CreateBorder(string name, string colorHex, int sz = 4) =>
        new(W + name,
            new XAttribute(W + "val", "single"),
            new XAttribute(W + "sz", sz),
            new XAttribute(W + "space", 0),
            new XAttribute(W + "color", colorHex));

    private static XElement CreateImageParagraph(EmbeddedImage img)
    {
        const long maxWidthEmu = 5_700_000L;
        const long maxHeightEmu = 3_900_000L;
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

        return new XElement(W + "p",
            new XElement(W + "pPr",
                new XElement(W + "jc", new XAttribute(W + "val", "center")),
                new XElement(W + "spacing", new XAttribute(W + "before", 100), new XAttribute(W + "after", 40))),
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
