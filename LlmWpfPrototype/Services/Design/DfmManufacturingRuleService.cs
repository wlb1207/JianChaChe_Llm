using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;

namespace LlmWpfPrototype.Services.Design;

public sealed record DfmStandardRecord(
    string Code,
    string Title,
    string Status,
    string EffectiveDate,
    bool LocalVerified,
    string LocalEvidence,
    string Notes);

public sealed record DfmPendingConfirmation(
    string Id,
    string Category,
    string Detail);

public sealed record DfmVerifiedNote(
    string RuleId,
    string Category,
    string BasisType,
    string StandardCitation,
    string Text);

public sealed record DfmDrawingSheetEntry(
    string SheetNo,
    string SheetTitle,
    string TargetModelRelPath,
    string SheetSize,
    string Purpose,
    bool IsChangedPartDetail);

public sealed record DfmManufacturingInput(
    int N1,
    int N2,
    double ChordBMm,
    double ChordHMm,
    double ChordTMm,
    double WebTMm,
    double Col70TMm,
    double PlateMidTMm = 4.0,
    string PrimaryMaterial = "Q355B",
    string WalkwayMaterial = "Q355B",
    bool IsDynamicLoad = true,
    IReadOnlyList<string>? ModifiedPartRelPaths = null,
    double? BRepActualWidthMm = null,
    double? BRepActualHeightMm = null,
    double? BRepActualGaugeMm = null,
    double? BRepPlatformYMm = null);

public sealed record DfmManufacturingPackage(
    string Principle,
    IReadOnlyList<DfmStandardRecord> Standards,
    IReadOnlyList<DfmVerifiedNote> VerifiedNotes,
    IReadOnlyList<DfmPendingConfirmation> PendingConfirmations,
    IReadOnlyList<DfmDrawingSheetEntry> SheetPlan,
    string BomSemanticsDisclaimer)
{
    public string ToDrawingNoteBlockText()
    {
        var sb = new StringBuilder();
        sb.AppendLine("技术要求（由已核验标准条款 + 参数计算规则确定性生成；无依据项标待工艺确认）：");
        var idx = 1;
        foreach (var note in VerifiedNotes)
        {
            sb.AppendLine($"{idx}. [{note.StandardCitation}] {note.Text}");
            idx++;
        }
        sb.AppendLine($"{idx}. [明细表口径] {BomSemanticsDisclaimer}");
        idx++;
        foreach (var pend in PendingConfirmations)
        {
            sb.AppendLine($"{idx}. [待工艺确认·{pend.Category}] {pend.Detail}");
            idx++;
        }
        return sb.ToString().TrimEnd();
    }
}

/// <summary>
/// Deterministic DFM manufacturing rule engine for 2D associative engineering drawings and calculation books.
/// Implements: (OEM verified facts / local verified standards / calculated parameters) -> conditional rules -> annotations.
/// Never delegates weld size, tolerance, or roughness invention to an LLM; unverified items emit explicit pending markers.
/// </summary>
public static class DfmManufacturingRuleService
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true
    };

    private sealed class DfmRuleConfigDoc
    {
        public int SchemaVersion { get; set; }
        public string UpdatedAt { get; set; } = string.Empty;
        public string Principle { get; set; } = string.Empty;
        public List<DfmStandardRecord> Standards { get; set; } = [];
        public string BomSemanticsDisclaimer { get; set; } = string.Empty;
        public List<DfmPendingConfirmation> DefaultPendingItems { get; set; } = [];
    }

    private static DfmRuleConfigDoc LoadConfig()
    {
        const string fileName = "dfm-manufacturing-rules.json";
        var candidates = new[]
        {
            AppPaths.GetBundledConfigPath(fileName),
            Path.Combine(AppPaths.BaseDirectory, "Config", fileName),
            Path.Combine(Path.GetDirectoryName(typeof(DfmManufacturingRuleService).Assembly.Location) ?? string.Empty, "Config", fileName),
            Path.Combine(AppPaths.ProjectRoot, "Config", fileName)
        };
        foreach (var p in candidates)
        {
            if (!string.IsNullOrWhiteSpace(p) && File.Exists(p))
            {
                var doc = JsonSerializer.Deserialize<DfmRuleConfigDoc>(File.ReadAllText(p, Encoding.UTF8), JsonOptions);
                if (doc is not null && doc.Standards.Count > 0) return doc;
            }
        }
        throw new FileNotFoundException($"Missing required DFM rule registry: Config\\{fileName}");
    }

    public static IReadOnlyList<DfmStandardRecord> GetStandardRegistry() => LoadConfig().Standards;

    public static DfmManufacturingPackage Evaluate(DfmManufacturingInput input)
    {
        var cfg = LoadConfig();
        var notes = new List<DfmVerifiedNote>();
        var pending = new List<DfmPendingConfirmation>(cfg.DefaultPendingItems);

        var primaryMat = string.IsNullOrWhiteSpace(input.PrimaryMaterial) ? "Q355B" : input.PrimaryMaterial.Trim();
        var walkwayMat = string.IsNullOrWhiteSpace(input.WalkwayMaterial) ? primaryMat : input.WalkwayMaterial.Trim();
        var isPrimaryAl = IsAluminumMaterial(primaryMat);
        var isWalkwayAl = IsAluminumMaterial(walkwayMat);
        var isHybrid = isPrimaryAl != isWalkwayAl;

        // 1. Cold-formed hollow section tolerances & corner radius (GB/T 6728-2025 verified)
        if (!isPrimaryAl)
        {
            var tMin = Math.Min(input.ChordTMm, Math.Min(input.WebTMm, input.Col70TMm));
            var tMax = Math.Max(input.ChordTMm, Math.Max(input.WebTMm, input.Col70TMm));
            var tolChord = ResolveGbt6728WallTolMm(input.ChordTMm);
            var tolWeb = ResolveGbt6728WallTolMm(input.WebTMm);
            var (rMinF, rMaxF) = ResolveGbt6728CornerRadiusFactor(input.ChordTMm, isLowAlloy: primaryMat.Contains("Q355", StringComparison.OrdinalIgnoreCase));
            var rLo = Math.Round(rMinF * input.ChordTMm, 1);
            var rHi = Math.Round(rMaxF * input.ChordTMm, 1);
            var maxSide = Math.Max(input.ChordBMm, input.ChordHMm);
            var sawTol = maxSide <= 100.0 ? "< 2 mm" : (maxSide <= 300.0 ? "< 4 mm" : "< 6 mm");

            notes.Add(new(
                "DFM-RHS-TOL",
                "型钢选材与入厂公差",
                "LocalVerifiedStandard",
                "GB/T 6728-2025 表4 / 附录B表B.1 / 表23",
                $"主弦方矩管 {input.ChordBMm:0}×{input.ChordHMm:0}×{input.ChordTMm:0} mm（{primaryMat}）外圆弧半径 R={rLo:0.0}~{rHi:0.0} mm，壁厚允许偏差 ±{tolChord:0.00} mm；腹杆壁厚 {input.WebTMm:0} mm 允许偏差 ±{tolWeb:0.00} mm；锯切斜度 {sawTol}，每米弯曲度 ≤ 2 mm 且总弯曲度 ≤ 0.15%L，型钢不得对接交货。"));

            if (primaryMat.Contains("Q355", StringComparison.OrdinalIgnoreCase))
            {
                notes.Add(new(
                    "DFM-MAT-STEEL",
                    "主体钢材标准",
                    "LocalVerifiedStandard",
                    "GB/T 1591-2018",
                    $"主体承力钢构件采用 {primaryMat} 低合金高强度结构钢，入厂应核验质保书化学成分、碳当量及 20°C 冲击吸收能量。"));
            }

            // 2. Corrosion minimum closed-section wall thickness (GB/T 3811-2008 Table 34 verified)
            if (tMin < 4.0)
            {
                pending.Add(new(
                    "PEND-CORR-THK",
                    "薄壁闭口截面防腐复核",
                    $"当前最小闭口方管壁厚 {tMin:0.##} mm 低于 GB/T 3811-2008 表34 室外中等腐蚀闭口截面 4.0 mm 要求，须降级使用环境或专项加强内壁密封防腐【待工艺确认】。"));
            }
            else
            {
                notes.Add(new(
                    "DFM-CORR-MIN",
                    "闭口截面防腐壁厚",
                    "LocalVerifiedStandard",
                    "GB/T 3811-2008 表34",
                    $"承力闭口方矩管最小公称壁厚 {tMin:0.##} mm ≥ 4.0 mm（同时入厂验厚须计及负偏差与内壁密封焊闭要求）。"));
            }

            // 3. Fillet weld size bounds (GB 50661-2011 Table 5.4.2 & 5.4.3(4) verified)
            var minStaticFillet = ResolveGb50661MinStaticFilletMm(tMax);
            var minDynFillet = input.IsDynamicLoad && tMax <= 6.0 ? 5.0 : minStaticFillet;
            var maxEdgeFillet = tMin <= 6.0 ? tMin : Math.Max(3.0, tMin - 1.5);
            if (minDynFillet > maxEdgeFillet)
            {
                notes.Add(new(
                    "DFM-WELD-FILLET-CONFLICT",
                    "薄壁动载角焊脚校核",
                    "LocalVerifiedStandard",
                    "GB 50661-2011 表5.4.2(注②③) / 5.4.3(4)",
                    $"较薄母材壁厚 {tMin:0.##} mm 沿棱边最大焊脚受限于 {maxEdgeFillet:0.##} mm，低于动荷载常规最小焊脚 {minDynFillet:0.##} mm，节点处须采用全熔透/部分熔透坡口焊或按专项焊接工艺评定执行。"));
            }
            else
            {
                var filletSpan = Math.Abs(minDynFillet - maxEdgeFillet) < 0.05
                    ? $"{minDynFillet:0.##} mm"
                    : $"{minDynFillet:0.##}~{maxEdgeFillet:0.##} mm";
                notes.Add(new(
                    "DFM-WELD-FILLET",
                    "角焊缝焊脚范围与外观",
                    "LocalVerifiedStandard",
                    "GB 50661-2011 表5.4.2 / 5.4.3(4) / 表8.2.1",
                    $"钢构件角焊缝焊脚尺寸控制为 h_f = {filletSpan}（最小计算长度 ≥ max(8h_f, 40 mm)，转角连续绕焊 ≥ 2h_f）；主承力焊缝外观须冷却至室温后按表8.2.1 二级及以上验收（严禁裂纹、电弧擦伤及表面气孔）。"));
            }

            // 4. Unequal thickness transition (GB 50661-2011 Table 5.4.4 verified)
            var tDiff = Math.Abs(input.ChordTMm - input.WebTMm);
            var allowedDiff = tMin <= 9.0 ? 2.0 : (tMin <= 12.0 ? 3.0 : 4.0);
            if (tDiff > allowedDiff)
            {
                notes.Add(new(
                    "DFM-WELD-TRANSITION",
                    "不等厚对接过渡",
                    "LocalVerifiedStandard",
                    "GB 50661-2011 5.4.4 / 表5.4.4",
                    $"受拉对接母材厚度差 {tDiff:0.##} mm 超过表5.4.4 允许值 {allowedDiff:0.##} mm，焊前须加工或焊成不陡于 1:2.5 的平缓斜坡过渡。"));
            }
        }

        // 5. Aluminum / Hybrid anti-galvanic rules (GB 50429-2007 verified)
        if (isPrimaryAl || isWalkwayAl)
        {
            if (primaryMat.Contains("7075", StringComparison.OrdinalIgnoreCase) ||
                walkwayMat.Contains("7075", StringComparison.OrdinalIgnoreCase))
            {
                pending.Add(new(
                    "PEND-AL7075-BLOCK",
                    "不可焊铝合金禁令",
                    "检测到 7075 系列不可焊铝合金，禁止用于主结构熔焊连接，必须改用机械紧固或更换可焊牌号（如 6061-T6/6082-T6/5083）【阻断待确认】。"));
            }
            if (isHybrid)
            {
                notes.Add(new(
                    "DFM-HYBRID-GALVANIC",
                    "钢铝异材连接防电偶腐蚀",
                    "LocalVerifiedStandard",
                    "GB 50429-2007",
                    $"主构架（{primaryMat}）与走道板（{walkwayMat}）为钢铝异材组合，严禁钢铝直接熔焊；须采用不锈钢螺栓/铆钉机械紧固并在接触面全铺绝缘隔离垫片防电偶腐蚀。"));
            }
            else
            {
                notes.Add(new(
                    "DFM-AL-HAZ",
                    "铝合金焊接热影响区控制",
                    "LocalVerifiedStandard",
                    "GB 50429-2007",
                    $"铝合金承力构件（{primaryMat}）焊接须严格控制线能量并按规范计入热影响区强度折减；焊前彻底清除氧化膜与油污。"));
            }
        }

        // 6. OEM verified portal pin-hole tolerances (explicitly scoped to OEM portal drawing)
        notes.Add(new(
            "DFM-OEM-PORTAL",
            "门架吊挂接口专用公差",
            "OemDrawingVerified",
            "OEM《门架图(1月14改).dwg》实测核对 (B01/B04)",
            "独立门架吊孔中心至 H150 底梁下表面距离 2026±1 mm，Φ52 吊孔公差 0/-0.5 mm（仅适用于沿用原厂门架本体的接口尺寸）。"));

        // 7. 3D B-Rep actual metrology verification note (when present)
        if (input.BRepActualWidthMm.HasValue && input.BRepActualHeightMm.HasValue)
        {
            var gText = input.BRepActualGaugeMm.HasValue ? $"，门架中心距代理 {input.BRepActualGaugeMm.Value:0.0} mm" : string.Empty;
            var pText = input.BRepPlatformYMm.HasValue ? $"，16#固定平台相对中跨踏板高 {input.BRepPlatformYMm.Value:0.0} mm" : string.Empty;
            notes.Add(new(
                "DFM-BREP-VERIFIED",
                "三维原生B-Rep实测外廓复核",
                "CalculatedFromParams",
                "SolidWorks 2018 B-Rep 实测回读",
                $"关联三维模型 ({input.N1},{input.N2}) 原生实体外廓：跨桥总宽 {input.BRepActualWidthMm.Value:0.0} mm，展开总高 {input.BRepActualHeightMm.Value:0.0} mm{gText}{pText}；图样视图比例与关联尺寸须与该三维版本保持同一快照。"));
        }

        // 8. Build associative drawing sheet plan driven by information completeness (assemblies + every modified part detail)
        var sheets = new List<DfmDrawingSheetEntry>
        {
            new("D01", $"桥梁检查车总装配关联图 ({input.N1},{input.N2})", @"总装配\总装配体.SLDASM", "A0",
                "总装三视图、等轴测图、总宽/总高/门架中心距关联标注、总装BOM及工艺技术要求", false),
            new("D02", $"桁架1（中跨 N1={input.N1}）焊合装配图", @"桁架1\桁架1-2分之1.SLDASM", "A1",
                "中跨对称半段关联正交视图、节距/主弦关联标注与焊合件BOM", false),
            new("D03", $"桁架2（斜臂 N2={input.N2}）焊合装配图", @"桁架2\桁架2(3-3).SLDASM", "A1",
                "32°斜臂关联视图、斜长/踏步与末端短梯布局及焊合件BOM", false),
            new("D04", "桁架3（端塔与平台）焊合装配图", @"桁架3\桁架3.SLDASM", "A2",
                "端塔主柱3370、16#固定平台、翻盖门与出入口踏板关联视图及BOM（注明原图件9链条未建三维）", false)
        };

        var modParts = (input.ModifiedPartRelPaths ?? [])
            .Where(p => !string.IsNullOrWhiteSpace(p))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();
        var detailIdx = 1;
        foreach (var rel in modParts)
        {
            var fileName = Path.GetFileNameWithoutExtension(rel);
            sheets.Add(new(
                $"P{detailIdx:00}",
                $"变动零件详图：{fileName}",
                rel,
                "A3",
                "本次变型发生长度/截面/壁厚变化的独立零件关联详图（模型驱动实体尺寸 + 截面剖视）",
                true));
            detailIdx++;
        }

        return new DfmManufacturingPackage(
            cfg.Principle,
            cfg.Standards,
            notes,
            pending,
            sheets,
            cfg.BomSemanticsDisclaimer);
    }

    private static bool IsAluminumMaterial(string material) =>
        material.Contains("6061", StringComparison.OrdinalIgnoreCase) ||
        material.Contains("6082", StringComparison.OrdinalIgnoreCase) ||
        material.Contains("5083", StringComparison.OrdinalIgnoreCase) ||
        material.Contains("5052", StringComparison.OrdinalIgnoreCase) ||
        material.Contains("7075", StringComparison.OrdinalIgnoreCase) ||
        material.Contains("3003", StringComparison.OrdinalIgnoreCase) ||
        material.Contains("铝", StringComparison.OrdinalIgnoreCase) ||
        material.StartsWith("AL", StringComparison.OrdinalIgnoreCase);

    private static double ResolveGbt6728WallTolMm(double t) => t switch
    {
        <= 2.0 => 0.23,
        <= 2.5 => 0.28,
        <= 3.0 => 0.29,
        <= 4.0 => 0.30,
        <= 5.0 => 0.32,
        <= 6.0 => 0.34,
        <= 8.0 => 0.39,
        <= 10.0 => 0.44,
        <= 12.5 => 0.47,
        _ => 0.51
    };

    private static (double MinF, double MaxF) ResolveGbt6728CornerRadiusFactor(double t, bool isLowAlloy) => (t, isLowAlloy) switch
    {
        (<= 3.0, true) => (1.5, 2.5),
        (<= 3.0, false) => (1.0, 2.5),
        (<= 6.0, true) => (2.0, 3.0),
        (<= 6.0, false) => (1.5, 2.5),
        (<= 10.0, true) => (2.0, 3.5),
        (<= 10.0, false) => (2.0, 3.0),
        (_, true) => (2.5, 4.0),
        (_, false) => (2.0, 3.5)
    };

    private static double ResolveGb50661MinStaticFilletMm(double t) => t switch
    {
        <= 6.0 => 3.0,
        <= 12.0 => 5.0,
        <= 20.0 => 6.0,
        _ => 8.0
    };
}
