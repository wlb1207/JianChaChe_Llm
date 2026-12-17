using System.Globalization;
using System.Text;

namespace LlmWpfPrototype.Services.Design;

public enum CrossSectionSolveStatus
{
    InputIncomplete,
    InfeasibleInTemplate,
    CandidatesFound
}

public enum CrossLayerFaultTarget
{
    None,
    RequirementLayer,
    LayoutLayer,
    MemberSectionLayer
}

public sealed record Point2D(double S, double Y);

public sealed record CrossSectionMissingField(string Field, string Prompt);

public sealed record CrossSectionViolation(
    string Code,
    string Standard,
    string Detail,
    double ViolationMm,
    Point2D? ConflictPointMm = null);

public sealed record BridgeCrossSectionInput(
    string Name,
    double? BottomWidthMm = null,
    double? WebTopWidthMm = null,
    double? DeckTotalWidthMm = null,
    double? GirderHeightMm = null,
    double WingRootThickMm = 400.0,
    double WingTipThickMm = 220.0,
    bool IsStreamlinedBox = false,
    double? NoseTipHeightMm = null,
    string? RailMode = null,
    double? RailGaugeMm = null,
    double? WalkwayToSoffitMm = null,
    double? RatedLoadKn = null,
    IReadOnlyList<string>? InspectionTargets = null,
    double MinClearanceMm = CrossSectionEnvelopeService.DefaultMinCollisionClearanceMm,
    double MaxReachMm = CrossSectionEnvelopeService.DefaultMaxReachDistMm);

public sealed record CarHalfGeometry(
    int N1,
    int N2,
    double RailGaugeMm,
    double RailSMm,
    double TrueWidthMm,
    double TrueHeightMm,
    double CantileverLenMm,
    double EstMassKg,
    IReadOnlyList<Point2D> InnerSteelPolyline,
    IReadOnlyList<Point2D> OuterSteelPolyline,
    IReadOnlyList<(Point2D A, Point2D B)> StandingSegments,
    double ChordHMm = 70.0,
    double PortalBaseYMm = -683.0,
    double PortalHoleYMm = 1343.0,
    double PortalLugTopYMm = 1408.0,
    double FixedPlatformYMm = 6590.8,
    double EntryPlateInwardTipSMm = 7039.1);

public sealed record CrossSectionCandidateResult(
    int N1,
    int N2,
    double RailGaugeMm,
    double RailGaugeErrMm,
    double TrueWidthMm,
    double TrueHeightMm,
    double CantileverLenMm,
    double Jt1430MidDeflLimitMm,
    double Jt1430CantDeflLimitMm,
    double EstMassKg,
    double MinClearanceMm,
    Point2D ClearancePointBridgeMm,
    double WorstReachMm,
    string WorstReachZone,
    Point2D WorstReachPointMm,
    double TowerEdgeGapMm,
    IReadOnlyDictionary<string, double> PerZoneReachMm,
    IReadOnlyList<CrossSectionViolation> Violations,
    double FixedPlatformYMm = 6590.8,
    double DeckTopYMm = 5400.0,
    double PlatformMinusDeckYMm = 0.0,
    string AccessAdvisory = "")
{
    public bool IsFeasible => Violations.Count == 0;
    public string ConfigLabel => $"({N1}, {N2})";
    public string VerdictBadge => IsFeasible ? "几何通过" : Violations[0].Code;
}

public sealed record CrossSectionSolveResult(
    CrossSectionSolveStatus Status,
    string CaseName,
    string ScopeStatement,
    int EvaluatedTotal,
    int FeasibleCount,
    IReadOnlyList<CrossSectionMissingField> MissingFields,
    IReadOnlyList<CrossSectionViolation> GlobalViolations,
    CrossSectionCandidateResult? Recommended,
    IReadOnlyList<CrossSectionCandidateResult> Candidates,
    IReadOnlyList<CrossSectionCandidateResult> NearestMisses,
    IReadOnlyList<Point2D> BridgeHalfPolygon);

public sealed record CrossSectionPreset(
    string Key,
    string Title,
    string ShortTag,
    string Description,
    BridgeCrossSectionInput Input,
    string SamplePrompt);

/// <summary>
/// Deterministic 2D cross-section envelope solver and conflict diagnostics (exact 1:1 port of frozen
/// ThesisExperiments/Ch5_CrossSectionDesign/envelope_solver.py, calibrated to <= 0.25 mm against 4 real
/// 131-part SolidWorks 2018 assemblies). Zero external dependencies, sub-millisecond runtime.
/// </summary>
public static class CrossSectionEnvelopeService
{
    public const int BaseN1 = 4;
    public const int BaseN2 = 5;
    public const double StepN1Mm = 1050.0;
    public const double HalfN1Mm = 525.0;
    public const double StepArmSMm = 1035.85;
    public const double StepArmYMm = 644.52;
    public const double ArmAngleDeg = 31.891;

    public static readonly int[] AllowedN1 = [2, 3, 4, 5, 6, 7];
    public static readonly int[] AllowedN2 = [3, 4, 5, 6, 7];

    // Verified JT/T 1430-2022 conditional limits (recommended active highway standard)
    public const double Jt1430WalkwayClearanceMinMm = 1800.0;
    public const double Jt1430WalkwayClearanceMaxMm = 2200.0;
    public const double Jt1430RailDeviationAdaptabilityMinMm = 50.0; // Clause 5.1.1 e): mechanism adaptability, NOT nominal gauge tolerance
    public const double NominalRailGaugeMatchTolMm = 1.0;            // Q01 fix: strict nominal fixed-rail alignment (float rounding only)
    public const double Jt1430MinTotalLoadKn = 15.0;

    // Unified research geometric assumptions (explicitly NOT claimed as national standards)
    public const double DefaultMinCollisionClearanceMm = 150.0;
    public const double DefaultMaxReachDistMm = 3300.0;
    public const double DefaultTowerEdgeMaxGapMm = 1800.0;
    public const double DefaultRailEdgeMarginMm = 600.0;             // Q04 unified free-rail soffit edge margin
    public const double BaselineChordHMm = 70.0;
    public const double ChordHToPlatformYMmPerMm = 2.0025;           // Q03 calibrated to native V3 (4,6, h=80 -> 7255.34 mm)
    public const double ChordHToTowerSMmPerMm = 0.7078;              // Q03 calibrated to native V3 (4,6, h=80 -> 9401.53 mm)
    public const double PortalHoleToBaseMm = 2026.0;                 // Stage 1 B01 native measurement
    public const double PortalLugRadiusMm = 65.0;                    // Stage 1 B05 (2026 + 65 = 2091 mm)
    public const double PortalHalfWidthSMm = 400.0;                  // Stage 1 B06 (800 mm transverse H-base)
    public const double OemRail28bHeightMm = 280.0;                  // v2.2 original drawing 288118/288120 profile height
    public const double OemRail28bTopYMm = 1847.203;                 // v2.2 original drawing rail top relative to walkway datum
    public const double OemRailHangerOffsetMm = 180.0;               // v2.2 soffit (2027.203) - rail top (1847.203) = 180.0 mm
    public const double EntryPlateInwardReachMm = 1319.5;            // Stage 1 C03/C04 (1230x980 / frame 1300x1050)
    public const double AccessElevationAdvisoryMm = 1000.0;          // Q02 informational advisory only (not hard reject)

    public const string ResearchScopeStatementV2 =
        "【研究边界】以原厂盘龙柳江 JC4.2.0 实车（铁路梁原型）为结构母型，面向公路箱梁场景参照推荐行标 JT/T 1430-2022 建立条件约束与研究假设；二维包络仅作几何预筛查，不替代三维运动扫掠与驻车登临细部验收。";

    // Empirical Q355 steel mass model calibrated to 3 real SW assemblies (5862 / 6535 / 7173 kg)
    public const double MassBaseKg = 6535.0;
    public const double MassPerN1Kg = 197.0;
    public const double MassPerN2Kg = 441.0;

    public static IReadOnlyList<CrossSectionPreset> GetBenchmarkPresets() =>
    [
        new(
            "Dev-1",
            "Dev-1 常规 15m 箱梁（固定 4.2m 轨）",
            "开发基准",
            "双车道预应力斜腹板箱梁 · 底宽 6.8m / 桥面 15.0m / 梁高 2.6m · 预期推荐 (4,5)",
            new BridgeCrossSectionInput(
                "Dev-1_StandardBox_15m",
                BottomWidthMm: 6800, WebTopWidthMm: 9000, DeckTotalWidthMm: 15000, GirderHeightMm: 2600,
                WingRootThickMm: 400, WingTipThickMm: 220, IsStreamlinedBox: false,
                RailMode: "fixed", RailGaugeMm: 4200, WalkwayToSoffitMm: 2000, RatedLoadKn: 15.0,
                InspectionTargets: ["soffit", "web", "wing_soffit"]),
            "我们有一座标准箱梁桥，底宽 6.8 米，腹板顶宽 9 米，桥面总宽 15 米，梁高 2.6 米，既有轨道中心距 4.2 米不能动，要求踏板距梁底净高 2 米，额定载重 15 kN，梁底、两侧斜腹板和翼缘底都要检修，尽量轻。"),
        new(
            "Test-1A",
            "Test-1A 宽幅 17.6m 箱梁（固定 4.2m 轨）",
            "盲测A · 15kN",
            "宽幅深腹箱梁 · 底宽 7.4m / 腹板顶宽 11.0m / 桥面 17.6m / 梁高 3.4m · 盲选解耦构型 (4,6)",
            new BridgeCrossSectionInput(
                "Test-1A_WideBox_17.6m_Fixed",
                BottomWidthMm: 7400, WebTopWidthMm: 11000, DeckTotalWidthMm: 17600, GirderHeightMm: 3400,
                WingRootThickMm: 450, WingTipThickMm: 250, IsStreamlinedBox: false,
                RailMode: "fixed", RailGaugeMm: 4200, WalkwayToSoffitMm: 2000, RatedLoadKn: 15.0,
                InspectionTargets: ["soffit", "web", "wing_soffit"]),
            "有一座宽幅预应力箱梁桥，底宽 7.4 米，斜腹板顶宽 11 米，桥面总宽 17.6 米，梁高 3.4 米；桥底既有轨道 4.2 米严禁改动，踏板到梁底净高 2.0 米，载重 15 kN，两侧斜腹板和悬臂翼缘底面必须全部能修到，在满足前提下尽量控制自重。"),
        new(
            "Test-1B",
            "Test-1B 宽幅 17.6m 箱梁（自由布轨 · 25kN 重载）",
            "盲测B · 重载",
            "宽幅深腹箱梁 + 25 kN 重型检测载荷 · (4,6) 几何合格但 ANSYS 悬臂挠度 24.90mm 超限，触发截面层升级",
            new BridgeCrossSectionInput(
                "Test-1B_WideBox_17.6m_25kN",
                BottomWidthMm: 7400, WebTopWidthMm: 11000, DeckTotalWidthMm: 17600, GirderHeightMm: 3400,
                WingRootThickMm: 450, WingTipThickMm: 250, IsStreamlinedBox: false,
                RailMode: "free", RailGaugeMm: null, WalkwayToSoffitMm: 2000, RatedLoadKn: 25.0,
                InspectionTargets: ["soffit", "web", "wing_soffit"]),
            "新建宽幅箱梁桥，底宽 7.4 米，腹板顶宽 11 米，桥面总宽 17.6 米，梁高 3.4 米，还没有装轨道可以由你们推荐轨距，踏板距梁底净高 2.0 米，上面要放重型检测仪要求整车额定载重 25 kN，要求两侧腹板和翼缘全覆盖，希望整车越轻越好。"),
        new(
            "Test-2",
            "Test-2 28m 扁平流线型钢箱梁（越界拒判）",
            "越界无解",
            "跨江扁平风嘴钢箱梁 · 平底 18.0m / 总宽 28.0m / 梁高 3.0m · 穷举 30 组无解并输出碰撞坐标",
            new BridgeCrossSectionInput(
                "Test-2_StreamlinedSteelBox_28m",
                BottomWidthMm: 18000, WebTopWidthMm: null, DeckTotalWidthMm: 28000, GirderHeightMm: 3000,
                IsStreamlinedBox: true, NoseTipHeightMm: 2400,
                RailMode: "fixed", RailGaugeMm: 4200, WalkwayToSoffitMm: 2000, RatedLoadKn: 15.0,
                InspectionTargets: ["soffit", "web", "wing_soffit"]),
            "跨江扁平钢箱梁，平底宽 18 米，桥面带风嘴总宽 28 米，梁高只有 3 米，既有轨距 4.2 米固定不变，踏板距梁底净高 2.0 米，载重 15 kN，要求不撞梁体且底板和两侧风嘴都能修到。"),
        new(
            "OEM-Panlong",
            "原厂母型基准 · 盘龙柳江 JC4.2.0（v2.2 原图校准）",
            "原图基准",
            "按 v2.2 原图块 2EC6AC 折点（s=7300 腹板外缘 y=4666.1mm）与真实 28b 轨顶 y=1847.2mm（吊挂高差 180mm）校准 · 仅作开发对照基准",
            new BridgeCrossSectionInput(
                "OEM_Panlong_JC420_Reference",
                BottomWidthMm: 6600, WebTopWidthMm: 14600, DeckTotalWidthMm: 16200, GirderHeightMm: 4500,
                WingRootThickMm: 1861.1, WingTipThickMm: 1400, IsStreamlinedBox: false,
                RailMode: "fixed", RailGaugeMm: 4200, WalkwayToSoffitMm: 2027.2, RatedLoadKn: 15.69,
                InspectionTargets: ["soffit", "web", "wing_soffit"]),
            "按原厂母型盘龙柳江参考断面：箱梁底宽 6.6 米，斜底顶宽 14.6 米，桥面外缘总宽 16.2 米，梁高 4.5 米，既有固定轨距 4.2 米，中跨踏板距梁底净高 2.027 米，额定载荷 1.6 吨，全断面检修。")
    ];

    public static (IReadOnlyList<Point2D> Polygon, Dictionary<string, (Point2D A, Point2D B)> Segments) BuildBridgeHalfPolygon(
        BridgeCrossSectionInput inp)
    {
        var h = inp.WalkwayToSoffitMm!.Value;
        var wb2 = inp.BottomWidthMm!.Value * 0.5;
        var wt2 = inp.DeckTotalWidthMm!.Value * 0.5;
        var hg = inp.GirderHeightMm!.Value;

        if (inp.IsStreamlinedBox)
        {
            var yNose = h + (inp.NoseTipHeightMm ?? hg * 0.8);
            Point2D[] poly =
            [
                new(0.0, h),
                new(wb2, h),
                new(wt2, yNose),
                new(wt2, h + hg),
                new(0.0, h + hg)
            ];
            var segs = new Dictionary<string, (Point2D, Point2D)>
            {
                ["soffit"] = (new(0.0, h), new(wb2, h)),
                ["web"] = (new(wb2, h), new(wt2, yNose)),
                ["wing_soffit"] = (new(wb2, h), new(wt2, yNose))
            };
            return (poly, segs);
        }
        else
        {
            var wweb2 = inp.WebTopWidthMm!.Value * 0.5;
            var yWingRoot = h + hg - inp.WingRootThickMm;
            var yWingTip = h + hg - inp.WingTipThickMm;
            Point2D[] poly =
            [
                new(0.0, h),
                new(wb2, h),
                new(wweb2, yWingRoot),
                new(wt2, yWingTip),
                new(wt2, h + hg),
                new(0.0, h + hg)
            ];
            var segs = new Dictionary<string, (Point2D, Point2D)>
            {
                ["soffit"] = (new(0.0, h), new(wb2, h)),
                ["web"] = (new(wb2, h), new(wweb2, yWingRoot)),
                ["wing_soffit"] = (new(wweb2, yWingRoot), new(wt2, yWingTip))
            };
            return (poly, segs);
        }
    }

    public static CarHalfGeometry BuildCarHalfGeometry(int n1, int n2, double chordHMm = BaselineChordHMm, double innerDeltaMm = 0)
    {
        var d1 = n1 - BaseN1;
        var d2 = n2 - BaseN2;
        var dh = chordHMm - BaselineChordHMm;
        var dyPlatChord = ChordHToPlatformYMmPerMm * dh;
        var dsTowChord = ChordHToTowerSMmPerMm * dh;

        var railS = 2100.0 + (HalfN1Mm * d1 + innerDeltaMm);
        var gauge = 2.0 * railS;

        var midTopS = 2830.4 + (HalfN1Mm * d1 + innerDeltaMm);
        var midTopY = 1151.8 + dh;
        var armTopIn = new Point2D(3148.3 + (HalfN1Mm * d1 + innerDeltaMm), 1302.6 + dh);
        var armTopOut = new Point2D(8279.7 + (HalfN1Mm * d1 + innerDeltaMm) + StepArmSMm * d2 + dsTowChord, 4531.9 + StepArmYMm * d2 + dyPlatChord);
        var towInS = 8358.6 + (HalfN1Mm * d1 + innerDeltaMm) + StepArmSMm * d2 + dsTowChord;
        var towYLo = 4571.8 + StepArmYMm * d2 + dyPlatChord;
        var towYHi = 7941.8 + StepArmYMm * d2 + dyPlatChord;

        Point2D[] innerPoly =
        [
            new(0.0, midTopY),
            new(midTopS, midTopY),
            armTopIn,
            armTopOut,
            new(towInS, towYLo),
            new(towInS, towYHi)
        ];

        var armBotIn = new Point2D(3993.6 + (HalfN1Mm * d1 + innerDeltaMm), -55.9);
        var armBotOut = new Point2D(9443.4 + (HalfN1Mm * d1 + innerDeltaMm) + StepArmSMm * d2 + dsTowChord, 3371.5 + StepArmYMm * d2 + dyPlatChord);
        var towOutS = towInS + 1000.0;
        Point2D[] outerPoly =
        [
            new(0.0, -518.0),
            new(3287.5 + (HalfN1Mm * d1 + innerDeltaMm), -518.0),
            armBotIn,
            armBotOut,
            new(towOutS, towYLo),
            new(towOutS, towYHi),
            new(towInS, towYHi)
        ];

        var walkSEnd = 3970.0 + (HalfN1Mm * d1 + innerDeltaMm);
        var stairStart = new Point2D(4130.7 + (HalfN1Mm * d1 + innerDeltaMm), 343.3);
        var stairEnd = new Point2D(8891.4 + (HalfN1Mm * d1 + innerDeltaMm) + StepArmSMm * d2 + dsTowChord, 3304.8 + StepArmYMm * d2 + dyPlatChord);
        var platY = 6590.8 + StepArmYMm * d2 + dyPlatChord;
        var platSIn = towInS + 50.0;
        var platSOut = towInS + 960.0;

        (Point2D, Point2D)[] standing =
        [
            (new(0.0, 0.0), new(walkSEnd, 0.0)),
            (stairStart, stairEnd),
            (new(platSIn, platY), new(platSOut, platY)),
            (new(towInS + 300.0, stairEnd.Y), new(towInS + 300.0, platY))
        ];

        var portalBaseY = -683.0 + 1.0 * dh;
        var portalHoleY = portalBaseY + PortalHoleToBaseMm;
        var portalLugTopY = portalHoleY + PortalLugRadiusMm;

        var estMass = Math.Round(MassBaseKg + MassPerN1Kg * (d1 + 2 * innerDeltaMm / StepN1Mm) + MassPerN2Kg * d2, 1);
        var trueW = Math.Round(18886.7 + StepN1Mm * d1 + 2 * innerDeltaMm + 2.0 * StepArmSMm * d2 + 2.0 * dsTowChord, 1);
        var trueH = Math.Round(8644.8 + StepArmYMm * d2 + dyPlatChord, 1);

        return new CarHalfGeometry(
            n1, n2, Math.Round(gauge, 1), Math.Round(railS, 1),
            trueW, trueH, Math.Round(towOutS - railS, 1), estMass,
            innerPoly, outerPoly, standing,
            chordHMm, Math.Round(portalBaseY, 2), Math.Round(portalHoleY, 2), Math.Round(portalLugTopY, 2),
            Math.Round(platY, 2), Math.Round(towInS - EntryPlateInwardReachMm, 2));
    }

    public static CrossSectionCandidateResult EvaluateSingleCandidate(
        BridgeCrossSectionInput inp,
        int n1,
        int n2,
        double chordHMm = BaselineChordHMm)
    {
        var (bridgePoly, bridgeSegs) = BuildBridgeHalfPolygon(inp);
        return EvaluateSingleCandidateCore(inp, bridgePoly, bridgeSegs, n1, n2, chordHMm);
    }

    public static IReadOnlyList<(int N1, int N2, double Height)> FindAdditionalLayouts(
        BridgeCrossSectionInput input, CrossSectionSolveResult current, IEnumerable<double> heights)
    {
        var seen = current.Candidates.Select(c => (c.N1, c.N2)).ToHashSet();
        var results = new List<(int, int, double)>();
        if (current.EvaluatedTotal == 0) return results;
        foreach (var h in heights.Distinct().OrderBy(h => h))
            foreach (var candidate in Solve(input, h).Candidates)
                if (seen.Add((candidate.N1, candidate.N2))) results.Add((candidate.N1, candidate.N2, h));
        return results;
    }

    public static CrossSectionSolveResult Solve(BridgeCrossSectionInput inp, double chordHMm = BaselineChordHMm)
    {
        // State 1: Input completeness check (never misclassify missing inputs as infeasible)
        var missing = new List<CrossSectionMissingField>();
        if (!inp.BottomWidthMm.HasValue)
            missing.Add(new("bottom_width_mm", "请提供桥梁箱梁底板全宽（mm 或 m）"));
        if (!inp.DeckTotalWidthMm.HasValue)
            missing.Add(new("deck_total_width_mm", "请提供桥面总宽（含双侧翼缘悬臂，mm 或 m）"));
        if (!inp.IsStreamlinedBox && !inp.WebTopWidthMm.HasValue)
            missing.Add(new("web_top_width_mm", "请提供斜腹板顶宽/翼缘根部全宽（mm 或 m）"));
        if (!inp.GirderHeightMm.HasValue)
            missing.Add(new("girder_height_mm", "请提供箱梁梁高（mm 或 m）"));
        if (!inp.WalkwayToSoffitMm.HasValue)
            missing.Add(new("walkway_to_soffit_mm", "请提供轨道安装标高或踏板至梁底净高（JT/T 1430-2022 表2规定为 1.8~2.2 m）"));
        if (inp.RailMode is not ("fixed" or "free"))
            missing.Add(new("rail_mode", "请明确桥底是否已有既有固定轨道（fixed）或新建自由布轨（free）"));
        else if (inp.RailMode == "fixed" && !inp.RailGaugeMm.HasValue)
            missing.Add(new("rail_gauge_mm", "既有轨道模式下必须提供既有轨道中心距/轨距（mm 或 m）"));
        if (!inp.RatedLoadKn.HasValue)
            missing.Add(new("rated_load_kn", "请提供整车额定载荷要求（JT/T 1430-2022 第5.1.3条规定不应小于 15 kN）"));
        if (inp.InspectionTargets is null || inp.InspectionTargets.Count == 0)
            missing.Add(new("inspection_targets", "请明确需要检修的目标区域（如梁底 soffit、斜腹板 web、翼缘底面 wing_soffit）"));

        else if (inp.InspectionTargets.Any(t => t is not ("soffit" or "web" or "wing_soffit")))
            missing.Add(new("inspection_targets", "存在未识别的检修区域，请核对梁底、腹板或翼缘底面"));
        foreach (var (field, v) in new (string, double?)[] {
            ("bottom_width_mm", inp.BottomWidthMm), ("deck_total_width_mm", inp.DeckTotalWidthMm),
            ("web_top_width_mm", inp.WebTopWidthMm), ("girder_height_mm", inp.GirderHeightMm),
            ("wing_root_thick_mm", inp.WingRootThickMm), ("wing_tip_thick_mm", inp.WingTipThickMm),
            ("walkway_to_soffit_mm", inp.WalkwayToSoffitMm), ("rated_load_kn", inp.RatedLoadKn),
            ("min_clearance_mm", inp.MinClearanceMm), ("max_reach_mm", inp.MaxReachMm),
            ("rail_gauge_mm", inp.RailGaugeMm), ("nose_tip_height_mm", inp.NoseTipHeightMm) })
            if (v.HasValue && (!double.IsFinite(v.Value) || v.Value <= 0))
                missing.Add(new(field, "请核对尺寸、载荷或判据，须为有限正数"));
        if (missing.Count == 0)
        {
            if (inp.BottomWidthMm > inp.DeckTotalWidthMm || (!inp.IsStreamlinedBox &&
                (inp.WebTopWidthMm > inp.DeckTotalWidthMm || Math.Max(inp.WingRootThickMm, inp.WingTipThickMm) >= inp.GirderHeightMm)))
                missing.Add(new("section_outline", "请核实断面宽度及板厚与梁高的关系"));
            if (inp.IsStreamlinedBox && inp.NoseTipHeightMm > inp.GirderHeightMm)
                missing.Add(new("nose_tip_height_mm", "请核实风嘴相对高度"));
        }
        if (missing.Count > 0)
        {
            return new CrossSectionSolveResult(
                CrossSectionSolveStatus.InputIncomplete,
                inp.Name,
                $"输入信息不足（缺失 {missing.Count} 项关键设计条件），请先补充后再进行断面选型。",
                0, 0, missing, [], null, [], [], []);
        }

        // Global JT/T 1430-2022 parameter gate
        var globalViol = new List<CrossSectionViolation>();
        var h = inp.WalkwayToSoffitMm!.Value;
        if (h < Jt1430WalkwayClearanceMinMm || h > Jt1430WalkwayClearanceMaxMm)
        {
            var err = Math.Round(Math.Min(Math.Abs(h - Jt1430WalkwayClearanceMinMm), Math.Abs(h - Jt1430WalkwayClearanceMaxMm)), 1);
            globalViol.Add(new(
                "WALKWAY_CLEARANCE_OUT_OF_JT1430",
                "JT/T 1430-2022 第4.3.2条 表2",
                $"踏板至梁底净高 h={h:0.0} mm 超出规范允许范围 [1800, 2200] mm",
                err));
        }

        var load = inp.RatedLoadKn!.Value;
        if (load < Jt1430MinTotalLoadKn)
        {
            globalViol.Add(new(
                "RATED_LOAD_BELOW_JT1430",
                "JT/T 1430-2022 第5.1.3条",
                $"额定总载荷 {load:0.0} kN 低于标准最低限值 15.0 kN",
                Math.Round(Jt1430MinTotalLoadKn - load, 2)));
        }

        var (bridgePoly, bridgeSegs) = BuildBridgeHalfPolygon(inp);

        if (globalViol.Count > 0)
        {
            return new CrossSectionSolveResult(
                CrossSectionSolveStatus.InfeasibleInTemplate,
                inp.Name,
                "当前输入超出本研究所用判据范围，请核对约束适用条件。",
                0, 0, [], globalViol, null, [], [], bridgePoly);
        }

        var feasible = new List<CrossSectionCandidateResult>();
        var rejected = new List<CrossSectionCandidateResult>();

        foreach (var n1 in AllowedN1)
        {
            foreach (var n2 in AllowedN2)
            {
                var rec = EvaluateSingleCandidateCore(inp, bridgePoly, bridgeSegs, n1, n2, chordHMm);
                if (rec.IsFeasible)
                    feasible.Add(rec);
                else
                    rejected.Add(rec);
            }
        }

        var evalTotal = AllowedN1.Length * AllowedN2.Length;
        if (feasible.Count > 0)
        {
            feasible.Sort((a, b) =>
            {
                var c = a.EstMassKg.CompareTo(b.EstMassKg);
                return c != 0 ? c : a.WorstReachMm.CompareTo(b.WorstReachMm);
            });
            return new CrossSectionSolveResult(
                CrossSectionSolveStatus.CandidatesFound,
                inp.Name,
                $"二维断面几何初筛通过（32° 对称模板 N1∈[2..7], N2∈[3..7] 共找到 {feasible.Count}/{evalTotal} 个可行组合），推荐最轻组合 ({feasible[0].N1}, {feasible[0].N2})，尚需进入三维装配与变节数 APDL 力学复核。",
                evalTotal, feasible.Count, [], [], feasible[0], feasible, [], bridgePoly);
        }

        rejected.Sort((a, b) =>
        {
            var ra = a.Violations.Any(v => v.Code.StartsWith("RAIL_GAUGE", StringComparison.Ordinal)) ? 1 : 0;
            var rb = b.Violations.Any(v => v.Code.StartsWith("RAIL_GAUGE", StringComparison.Ordinal)) ? 1 : 0;
            if (ra != rb) return ra.CompareTo(rb);
            var sa = a.Violations.Sum(v => v.ViolationMm);
            var sb = b.Violations.Sum(v => v.ViolationMm);
            return sa.CompareTo(sb);
        });

        return new CrossSectionSolveResult(
            CrossSectionSolveStatus.InfeasibleInTemplate,
            inp.Name,
            "在给定断面、轨道条件、32° 对称单层构型、当前允许节数（N1∈[2..7], N2∈[3..7]）及所设净空与可达判据下，未找到几何可行方案。若放宽端塔高度、改用非对称/无斜臂扁平构型或调整轨道接口，可行性可能改变。",
            evalTotal, 0, [], [], null, [], rejected.Take(3).ToList(), bridgePoly);
    }

    public static CrossLayerFaultTarget AttributeFaultLayer(
        CrossSectionSolveResult solveResult,
        CrossSectionCandidateResult? selectedCandidate,
        bool? apdlOverallPass)
    {
        if (solveResult.Status == CrossSectionSolveStatus.InputIncomplete || solveResult.GlobalViolations.Count > 0)
            return CrossLayerFaultTarget.RequirementLayer;
        if (solveResult.Status == CrossSectionSolveStatus.InfeasibleInTemplate || (selectedCandidate is not null && !selectedCandidate.IsFeasible))
            return CrossLayerFaultTarget.LayoutLayer;
        if (apdlOverallPass == false)
            return CrossLayerFaultTarget.MemberSectionLayer;
        return CrossLayerFaultTarget.None;
    }

    public const double MaxInnerDeltaMm = 262.5;

    public static double FixedInnerDeltaMm(int n1, string? railMode, double? railGaugeMm)
    {
        if (!string.Equals(railMode, "fixed", StringComparison.OrdinalIgnoreCase)
            || !railGaugeMm.HasValue || !double.IsFinite(railGaugeMm.Value) || n1 < 3 || n1 > 7)
            return 0.0;
        var diff = railGaugeMm.Value - StepN1Mm * n1;
        if (Math.Abs(diff) <= NominalRailGaugeMatchTolMm)
            return 0.0;
        var delta = diff * 0.5;
        if (delta > -MaxInnerDeltaMm && delta <= MaxInnerDeltaMm)
            return delta;
        if (n1 == 3 && Math.Abs(delta + MaxInnerDeltaMm) <= 1e-6)
            return delta;
        return 0.0;
    }

    private static CrossSectionCandidateResult EvaluateSingleCandidateCore(
        BridgeCrossSectionInput inp,
        IReadOnlyList<Point2D> bridgePoly,
        Dictionary<string, (Point2D A, Point2D B)> bridgeSegs,
        int n1,
        int n2,
        double chordHMm = BaselineChordHMm)
    {
        var innerDelta = FixedInnerDeltaMm(n1, inp.RailMode, inp.RailGaugeMm);
        var car = BuildCarHalfGeometry(n1, n2, chordHMm, innerDelta);
        var violations = new List<CrossSectionViolation>();

        double gErr;
        if (string.Equals(inp.RailMode, "fixed", StringComparison.OrdinalIgnoreCase))
        {
            gErr = Math.Abs(car.RailGaugeMm - inp.RailGaugeMm!.Value);
            if (gErr > NominalRailGaugeMatchTolMm)
            {
                violations.Add(new(
                    "RAIL_GAUGE_MISMATCH",
                    "客户固定轨距精确锁定（JT/T 1430 50mm为机构适应能力，不放宽轨距）",
                    $"车体名义轨距 {car.RailGaugeMm:0} mm 与锁定轨距 {inp.RailGaugeMm:0} mm 偏差 {gErr:0.0} mm（单侧错位 {gErr * 0.5:0.0} mm，按总轨距偏差判定）",
                    Math.Round(gErr - NominalRailGaugeMatchTolMm, 1)));
            }
        }
        else
        {
            gErr = 0.0;
            var maxFreeGauge = inp.BottomWidthMm!.Value - 2.0 * DefaultRailEdgeMarginMm;
            if (car.RailGaugeMm > maxFreeGauge)
            {
                violations.Add(new(
                    "RAIL_GAUGE_EXCEEDS_SOFFIT",
                    $"研究布轨假设（每侧退距>={DefaultRailEdgeMarginMm:0} mm）",
                    $"推荐轨距 {car.RailGaugeMm:0} mm 超出梁底有效布轨宽度 {maxFreeGauge:0} mm",
                    Math.Round(car.RailGaugeMm - maxFreeGauge, 1)));
            }
        }

        var (minClr, _, clrBrPt) = SignedClearanceCarToBridge(car.InnerSteelPolyline, bridgePoly);
        if (minClr + 1e-9 < inp.MinClearanceMm)
        {
            var tag = minClr < 0 ? "（二维包络重叠）" : "（净距不足）";
            violations.Add(new(
                "BRIDGE_COLLISION",
                $"试验几何防碰撞判据 (>={inp.MinClearanceMm:G} mm)",
                $"桥-车最小净距 {minClr:0.0#####} mm < {inp.MinClearanceMm:G} mm{tag}，最险点位于桥体 (s={clrBrPt.S:0.0}, y={clrBrPt.Y:0.0}) mm",
                Math.Round(inp.MinClearanceMm - minClr, 6),
                clrBrPt));
        }

        var targets = inp.InspectionTargets ?? ["soffit", "web", "wing_soffit"];
        var (worstReach, reachZone, reachPt, perZone) = CheckInspectionReach(bridgeSegs, targets, car.StandingSegments);
        if (worstReach > inp.MaxReachMm)
        {
            var zoneName = reachZone switch { "soffit" => "梁底", "web" => "腹板", "wing_soffit" => "翼缘底面", _ => reachZone };
            violations.Add(new(
                "INSPECTION_UNREACHABLE",
                $"试验人工可达判据 (<={inp.MaxReachMm:0} mm)",
                $"{zoneName}最远检修点 (s={reachPt.S:0.0}, y={reachPt.Y:0.0}) mm 距作业面 {worstReach:0.0#####} mm，超过 {inp.MaxReachMm:0} mm 判据 {worstReach - inp.MaxReachMm:0.0#####} mm",
                Math.Round(worstReach - inp.MaxReachMm, 6),
                reachPt));
        }

        var towInS = car.InnerSteelPolyline[^1].S;
        var towYLo = car.InnerSteelPolyline[^2].Y;
        var towYHi = car.InnerSteelPolyline[^1].Y;
        var deckHalf = inp.DeckTotalWidthMm!.Value * 0.5;
        var deckTopY = inp.WalkwayToSoffitMm!.Value + inp.GirderHeightMm!.Value;
        var towerEdgeGap = towInS - deckHalf;

        if (towerEdgeGap > DefaultTowerEdgeMaxGapMm)
        {
            violations.Add(new(
                "TOWER_EDGE_MISALIGNED",
                $"试验端塔桥边对接判据 (间隙 150..{DefaultTowerEdgeMaxGapMm:0} mm)",
                $"端塔内立柱 s={towInS:0.0} mm 超出桥面外缘 s={deckHalf:0.0} mm 达 {towerEdgeGap:0.0} mm (> {DefaultTowerEdgeMaxGapMm:0} mm)",
                Math.Round(towerEdgeGap - DefaultTowerEdgeMaxGapMm, 1),
                new(Math.Round(deckHalf, 1), Math.Round(deckTopY, 1))));
        }
        else if (deckTopY < towYLo - 500.0 || deckTopY > towYHi)
        {
            var vMm = Math.Round(Math.Max((towYLo - 500.0) - deckTopY, deckTopY - towYHi), 1);
            violations.Add(new(
                "TOWER_EDGE_MISALIGNED",
                "试验端塔竖向登车判据",
                $"桥面顶标高 y={deckTopY:0.0} mm 超出端塔竖向覆盖区 [{towYLo - 500.0:0.0}, {towYHi:0.0}] mm",
                vMm,
                new(Math.Round(deckHalf, 1), Math.Round(deckTopY, 1))));
        }

        var platMinusDeck = Math.Round(car.FixedPlatformYMm - deckTopY, 1);
        var notes = new List<string>();
        if (Math.Abs(platMinusDeck) > AccessElevationAdvisoryMm)
            notes.Add($"固定端平台{(platMinusDeck > 0 ? "高于" : "低于")}桥面 {Math.Abs(platMinusDeck):0} mm");
        if (towerEdgeGap > 1300.0)
            notes.Add($"端塔桥边隙 {towerEdgeGap:0} mm 超出原厂踏板框长 1300 mm");
        // OEM large hinge relative to tower and P16. The deck corner is a proxy,
        // not a surveyed landing. Never infer safe access from radius alone.
        var hingeDistance = double.Hypot(towerEdgeGap - 10.1377319234, car.StandingSegments[2].A.Y - deckTopY - 4.1143160845);
        var margin = 1310.32 - hingeDistance;
        notes.Add(margin < 0 ? $"桥面外缘超出原型翻板参考半径 {-margin:0.0} mm" : "桥面外缘在原型翻板参考半径内");
        notes.Add("驻车落点、开度及支承待核");
        if (Math.Abs(minClr - inp.MinClearanceMm) <= 1.0)
            notes.Add("临界净距，请复核三维实测尺寸");
        var accessAdvisory = "登临复核提示：" + string.Join("；", notes);
        if (n1 == 4 && n2 == 5 && car.RailGaugeMm == 4200 && chordHMm is 70 or 80 or 85 or 100)
        {
            var gap = 85.0 - chordHMm;
            accessAdvisory += gap switch
            {
                < 0 => $"。原型固定门架与 34 号管竖向包络重叠 {-gap:0.#} mm，须核对装配",
                0 => "。原型固定门架与 34 号管竖向间隙为零，须核对安装余量",
                _ => $"。原型固定门架与 34 号管竖向参考间隙 {gap:0.#} mm"
            };
        }

        return new CrossSectionCandidateResult(
            n1, n2,
            car.RailGaugeMm, Math.Round(gErr, 1),
            car.TrueWidthMm, car.TrueHeightMm, car.CantileverLenMm,
            Math.Round(car.RailGaugeMm / 800.0, 2),
            Math.Round(car.CantileverLenMm / 400.0, 2),
            car.EstMassKg,
            minClr, clrBrPt,
            worstReach, reachZone, reachPt,
            towerEdgeGap, perZone, violations,
            car.FixedPlatformYMm, Math.Round(deckTopY, 1), platMinusDeck, accessAdvisory);
    }

    private static (double Dist, Point2D Closest) DistPtToSeg(double px, double py, Point2D a, Point2D b)
    {
        var vx = b.S - a.S;
        var vy = b.Y - a.Y;
        var l2 = vx * vx + vy * vy;
        if (l2 < 1e-12)
            return (double.Hypot(px - a.S, py - a.Y), a);
        var t = Math.Clamp(((px - a.S) * vx + (py - a.Y) * vy) / l2, 0.0, 1.0);
        var cx = a.S + t * vx;
        var cy = a.Y + t * vy;
        return (double.Hypot(px - cx, py - cy), new(cx, cy));
    }

    private static bool PointInPoly(double px, double py, IReadOnlyList<Point2D> poly)
    {
        var inside = false;
        var n = poly.Count;
        for (var i = 0; i < n; i++)
        {
            var p1 = poly[i];
            var p2 = poly[(i + 1) % n];
            if ((p1.Y > py) != (p2.Y > py))
            {
                var xInt = p1.S + (py - p1.Y) * (p2.S - p1.S) / (p2.Y - p1.Y);
                if (px < xInt) inside = !inside;
            }
        }
        return inside;
    }

    private static List<Point2D> SamplePolyline(IReadOnlyList<Point2D> pts, double stepMm)
    {
        var outPts = new List<Point2D>();
        for (var i = 0; i < pts.Count - 1; i++)
        {
            var a = pts[i];
            var b = pts[i + 1];
            var segLen = double.Hypot(b.S - a.S, b.Y - a.Y);
            var nSteps = Math.Max(1, (int)Math.Ceiling(segLen / stepMm));
            for (var k = 0; k <= nSteps; k++)
            {
                var t = (double)k / nSteps;
                outPts.Add(new(a.S + t * (b.S - a.S), a.Y + t * (b.Y - a.Y)));
            }
        }
        return outPts;
    }

    private static (double MinSigned, Point2D CarPt, Point2D BrPt) SignedClearanceCarToBridge(
        IReadOnlyList<Point2D> carInner,
        IReadOnlyList<Point2D> bridgePoly)
    {
        var minSigned = 1e18;
        var worstCar = new Point2D(0, 0);
        var worstBr = new Point2D(0, 0);

        // Bidirectional projections and a proper crossing test. Sampling only
        // estimates overlap for diagnostics after contact has been detected.
        for (int j = 1; j < carInner.Count; j++)
        {
            var a = carInner[j - 1];
            var b = carInner[j];
            double x = b.S - a.S, y = b.Y - a.Y;
            for (int i = 0; i < bridgePoly.Count; i++)
            {
                var c = bridgePoly[i];
                var d = bridgePoly[(i + 1) % bridgePoly.Count];
                double u = d.S - c.S, v = d.Y - c.Y, det = x * v - y * u;
                if (det != 0)
                {
                    double dx = c.S - a.S, dy = c.Y - a.Y;
                    double t = (dx * v - dy * u) / det, r = (dx * y - dy * x) / det;
                    if (t >= 0 && t <= 1 && r >= 0 && r <= 1)
                    {
                        minSigned = 0;
                        worstCar = worstBr = new Point2D(a.S + t * x, a.Y + t * y);
                    }
                }
                foreach (var p in new[] { a, b })
                {
                    var (len, q) = DistPtToSeg(p.S, p.Y, c, d);
                    if (len < minSigned) (minSigned, worstCar, worstBr) = (len, p, q);
                }
                var (back, carPt) = DistPtToSeg(c.S, c.Y, a, b);
                if (back < minSigned) (minSigned, worstCar, worstBr) = (back, carPt, c);
            }
        }

        if (minSigned <= 0 || PointInPoly(carInner[0].S, carInner[0].Y, bridgePoly))
        foreach (var p in SamplePolyline(carInner, 40.0))
        {
            var inside = PointInPoly(p.S, p.Y, bridgePoly);
            var bestD = 1e18;
            var bestQ = new Point2D(0, 0);
            for (var i = 0; i < bridgePoly.Count; i++)
            {
                var (d, q) = DistPtToSeg(p.S, p.Y, bridgePoly[i], bridgePoly[(i + 1) % bridgePoly.Count]);
                if (d < bestD)
                {
                    bestD = d;
                    bestQ = q;
                }
            }
            var signed = inside ? -bestD : bestD;
            if (signed < minSigned)
            {
                minSigned = signed;
                worstCar = new(Math.Round(p.S, 1), Math.Round(p.Y, 1));
                worstBr = new(Math.Round(bestQ.S, 1), Math.Round(bestQ.Y, 1));
            }
        }

        var towInS = carInner[^1].S;
        var towYHi = carInner[^1].Y;
        var armIn = carInner[2];
        var armOut = carInner[3];
        var cosArm = Math.Cos(ArmAngleDeg * Math.PI / 180.0);

        var outerEdgePts = bridgePoly.Take(Math.Min(4, bridgePoly.Count)).ToList();
        foreach (var bp in SamplePolyline(outerEdgePts, 50.0))
        {
            double? pen = null;
            if (bp.S > towInS && bp.Y <= towYHi)
                pen = -(bp.S - towInS);
            else if (bp.S >= armIn.S && bp.S <= armOut.S)
            {
                var t = (bp.S - armIn.S) / Math.Max(1e-6, armOut.S - armIn.S);
                var yArm = armIn.Y + t * (armOut.Y - armIn.Y);
                if (bp.Y < yArm)
                    pen = -(yArm - bp.Y) * cosArm;
            }
            else if (bp.S < armIn.S && bp.Y < carInner[0].Y)
            {
                pen = -(carInner[0].Y - bp.Y);
            }

            if (pen.HasValue && pen.Value < minSigned)
            {
                minSigned = pen.Value;
                worstBr = new(Math.Round(bp.S, 1), Math.Round(bp.Y, 1));
                worstCar = new(Math.Round(Math.Min(bp.S, towInS), 1), Math.Round(bp.Y, 1));
            }
        }

        return (minSigned, worstCar, worstBr);
    }

    private static (double WorstD, string WorstZone, Point2D WorstPt, Dictionary<string, double> PerZone) CheckInspectionReach(
        Dictionary<string, (Point2D A, Point2D B)> bridgeSegs,
        IReadOnlyList<string> targets,
        IReadOnlyList<(Point2D A, Point2D B)> standingSegs)
    {
        var worstD = -1.0;
        var worstZone = string.Empty;
        var worstPt = new Point2D(0, 0);
        var perZone = new Dictionary<string, double>();

        foreach (var z in targets)
        {
            var seg = bridgeSegs[z];
            double[] Distances(Point2D p) => standingSegs
                .Select(pair => DistPtToSeg(p.S, p.Y, pair.A, pair.B).Dist).ToArray();
            var stack = new Stack<(Point2D, Point2D, double[], double[])>();
            stack.Push((seg.A, seg.B, Distances(seg.A), Distances(seg.B)));
            double lower = -1, upper = -1;
            var witness = seg.A;
            while (stack.Count > 0)
            {
                var (a, b, da, db) = stack.Pop();
                if (da.Min() > lower) (lower, witness) = (da.Min(), a);
                if (db.Min() > lower) (lower, witness) = (db.Min(), b);
                // Each individual distance is convex. Min of endpoint maxima
                // is an upper bound on the nearest distance along the interval.
                var bound = da.Zip(db, Math.Max).Min();
                if (bound <= lower + 1e-6)
                    upper = Math.Max(upper, bound);
                else
                {
                    var mid = new Point2D((a.S + b.S) / 2, (a.Y + b.Y) / 2);
                    if (mid == a || mid == b) throw new ArithmeticException("断面尺寸超出数值精度范围");
                    var dm = Distances(mid);
                    stack.Push((mid, b, dm, db));
                    stack.Push((a, mid, da, dm));
                }
            }
            perZone[z] = Math.Max(lower, upper);
            if (perZone[z] > worstD) (worstD, worstZone, worstPt) = (perZone[z], z, witness);
            }

        return (worstD, worstZone, worstPt, perZone);
    }
}
