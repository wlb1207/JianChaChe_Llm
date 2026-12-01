using System.Globalization;
using System.IO;
using System.Security;
using System.Text;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

public sealed record SolidWorksPartZoneClassification(
    string ZoneKey,
    string ZoneDisplayName,
    EngineeringMaterialSpec MaterialSpec,
    bool IsFixedHardware,
    string MatchRule);

/// <summary>
/// Generates a SolidWorks 2018-compatible UTF-16 custom material database (.sldmat)
/// from all built-in (16) and user-confirmed AI custom materials in VehicleMaterialCatalogService,
/// so Chinese GB grades (Q355B/C/D/GNH, Q235B, Q390B, Q420B/D, Q460C, 5052-H32, 6082-T6, S355J2...)
/// can be natively assigned via IPartDoc.SetMaterialPropertyName2 with exact SI density and modulus.
/// </summary>
public static class SolidWorksMaterialLibraryBuilder
{
    public const string SubFolderName = "_sanliu_materials";
    public const string DatabaseFileName = "Sanliu_GB_Materials.sldmat";

    public static string EnsureDatabaseFile(string workingModelFolder)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(workingModelFolder);
        var dir = Path.Combine(Path.GetFullPath(workingModelFolder), SubFolderName);
        Directory.CreateDirectory(dir);
        var targetPath = Path.Combine(dir, DatabaseFileName);
        var catalog = VehicleMaterialCatalogService.Load();
        var xml = BuildXmlContent(catalog.Materials);

        // Atomic write in UTF-16 LE with BOM (matches native SolidWorks 2018 .sldmat encoding)
        var tempPath = targetPath + ".tmp";
        File.WriteAllText(tempPath, xml, new UnicodeEncoding(bigEndian: false, byteOrderMark: true));
        File.Move(tempPath, targetPath, overwrite: true);
        return targetPath;
    }

    public static string BuildXmlContent(IReadOnlyList<EngineeringMaterialSpec> materials)
    {
        ArgumentNullException.ThrowIfNull(materials);
        var sb = new StringBuilder(16384);
        sb.AppendLine("<?xml version=\"1.0\" encoding=\"utf-16\"?>");
        sb.AppendLine("<mstns:materials xmlns:mstns=\"http://www.solidworks.com/sldmaterials\" xmlns:msdata=\"urn:schemas-microsoft-com:xml-msdata\" xmlns:xsi=\"http://www.w3.org/2001/XMLSchema-instance\" xmlns:sldcolorswatch=\"http://www.solidworks.com/sldcolorswatch\" version=\"2008.03\">");
        sb.AppendLine("  <curves id=\"curve0\">");
        sb.AppendLine("    <point x=\"1.0\" y=\"1.0\"/>");
        sb.AppendLine("    <point x=\"2.0\" y=\"1.0\"/>");
        sb.AppendLine("    <point x=\"3.0\" y=\"1.0\"/>");
        sb.AppendLine("  </curves>");

        var groups = new (string ClassificationName, Func<EngineeringMaterialSpec, bool> Predicate)[]
        {
            ("结构钢 (GB/EN)", m => !m.IsAluminum && !m.IsStainlessSteel),
            ("铝合金 (GB/EN)", m => m.IsAluminum),
            ("不锈钢 (GB/ASTM)", m => m.IsStainlessSteel)
        };

        var matId = 5001;
        foreach (var (className, predicate) in groups)
        {
            var items = materials.Where(predicate).ToList();
            if (items.Count == 0)
            {
                continue;
            }

            sb.AppendLine($"  <classification name=\"{EscapeAttr(className)}\">");
            foreach (var m in items)
            {
                AppendMaterialElement(sb, m, matId++);
            }
            sb.AppendLine("  </classification>");
        }

        sb.AppendLine("</mstns:materials>");
        return sb.ToString();
    }

    private static void AppendMaterialElement(StringBuilder sb, EngineeringMaterialSpec m, int matId)
    {
        var exPa = Math.Max(1000.0, m.ElasticModulusMpa) * 1e6;
        var nu = Math.Clamp(m.PoissonRatio, 0.10, 0.49);
        var gxyPa = exPa / (2.0 * (1.0 + nu));
        var dens = Math.Max(500.0, m.DensityKgPerM3);
        var sigXtPa = Math.Max(50.0, m.TensileStrengthMpa) * 1e6;
        var sigYldPa = Math.Max(40.0, m.YieldStrengthMpa) * 1e6;
        var (alpx, kx, cp, shaderPath, shaderName, swatchRgb, xhatchName) = m.IsAluminum
            ? (0.0000236, 167.0, 896.0, @"\metal\aluminum\satin finish aluminum.p2m", "satin finish aluminum", "E0E4EA", "ANSI38 (铝)")
            : m.IsStainlessSteel
                ? (0.0000170, 16.2, 500.0, @"\metal\steel\satin finish stainless steel.p2m", "satin finish stainless steel", "C6CFD8", "ANSI32 (钢)")
                : (0.0000120, 50.0, 460.0, @"\metal\steel\matte steel.p2m", "matte steel", "8F9BA8", "ANSI32 (钢)");

        var desc = $"{m.DisplayName} ({m.StandardRef})";
        sb.AppendLine($"    <material name=\"{EscapeAttr(m.Code)}\" matid=\"{matId}\" description=\"{EscapeAttr(desc)}\" envdata=\"0\">");
        sb.AppendLine("      <physicalproperties>");
        sb.AppendLine($"        <EX displayname=\"弹性模量\" value=\"{Fmt(exPa)}\"/>");
        sb.AppendLine($"        <NUXY displayname=\"泊松比\" value=\"{Fmt(nu)}\"/>");
        sb.AppendLine($"        <GXY displayname=\"抗剪模量\" value=\"{Fmt(gxyPa)}\"/>");
        sb.AppendLine($"        <ALPX displayname=\"热扩张系数\" value=\"{Fmt(alpx)}\"/>");
        sb.AppendLine($"        <DENS displayname=\"质量密度\" value=\"{Fmt(dens)}\"/>");
        sb.AppendLine($"        <KX displayname=\"热导率\" value=\"{Fmt(kx)}\"/>");
        sb.AppendLine($"        <C displayname=\"比热\" value=\"{Fmt(cp)}\"/>");
        sb.AppendLine($"        <SIGXT displayname=\"张力强度\" value=\"{Fmt(sigXtPa)}\"/>");
        sb.AppendLine($"        <SIGYLD displayname=\"屈服力\" value=\"{Fmt(sigYldPa)}\"/>");
        sb.AppendLine("      </physicalproperties>");
        sb.AppendLine("      <shaders>");
        sb.AppendLine($"        <pwshader2 path=\"{EscapeAttr(shaderPath)}\" name=\"{EscapeAttr(shaderName)}\" isNewShader=\"1\"/>");
        sb.AppendLine("        <cgshader2 name=\"defaultplastic\"/>");
        sb.AppendLine("      </shaders>");
        sb.AppendLine($"      <swatchcolor RGB=\"{swatchRgb}\">");
        sb.AppendLine("        <sldcolorswatch:Optical Ambient=\"1.000000\" Transparency=\"0.000000\" Diffuse=\"1.000000\" Specularity=\"0.650000\" Shininess=\"0.350000\" Emission=\"0.000000\"/>");
        sb.AppendLine("      </swatchcolor>");
        sb.AppendLine($"      <xhatch name=\"{EscapeAttr(xhatchName)}\" angle=\"0.0\" scale=\"1.0\"/>");
        sb.AppendLine("      <custom>");
        sb.AppendLine($"        <prop name=\"MaterialStandard\" description=\"执行标准\" value=\"{EscapeAttr(m.StandardRef)}\" units=\"\"/>");
        sb.AppendLine($"        <prop name=\"MaterialFamily\" description=\"材料体系\" value=\"{EscapeAttr(m.Family)}\" units=\"\"/>");
        sb.AppendLine("      </custom>");
        sb.AppendLine("    </material>");
    }

    private static string Fmt(double v) => v.ToString("0.######", CultureInfo.InvariantCulture);

    private static string EscapeAttr(string? value) =>
        SecurityElement.Escape(value ?? string.Empty) ?? string.Empty;
}

/// <summary>
/// Deterministic mapping from every .SLDPRT inside the inspection-vehicle assembly
/// to one of the 4 structural material zones (Truss, Portal, Guardrail, WalkwayPlate)
/// plus standard fixed hardware (stainless hinges, steel lifting eye bolts).
/// </summary>
public static class SolidWorksMaterialZoneClassifier
{
    public const string ZoneTruss = "Truss";
    public const string ZonePortal = "Portal";
    public const string ZoneGuardrail = "Guardrail";
    public const string ZoneWalkwayPlate = "WalkwayPlate";
    public const string ZoneHardware = "Hardware";

    public static string ComputeMaterialSignature(FiveDomainStateRecord? state)
    {
        var s = state ?? FiveDomainStateRecord.CreateBaseline();
        var truss = string.IsNullOrWhiteSpace(s.TrussMaterialCode) ? "Q355B" : s.TrussMaterialCode.Trim();
        var portal = string.IsNullOrWhiteSpace(s.PortalMaterialCode) ? "Q355B" : s.PortalMaterialCode.Trim();
        var guard = string.IsNullOrWhiteSpace(s.GuardrailMaterialCode) ? truss : s.GuardrailMaterialCode.Trim();
        var plate = string.IsNullOrWhiteSpace(s.EffectivePlateMaterialCode) ? "Q355B" : s.EffectivePlateMaterialCode.Trim();
        return $"T={truss}|P={portal}|G={guard}|W={plate}";
    }

    public static SolidWorksPartZoneClassification ClassifyPart(
        string partPath,
        string? workingModelFolder,
        FiveDomainStateRecord? state)
    {
        var effectiveState = state ?? FiveDomainStateRecord.CreateBaseline();
        var normalized = (partPath ?? string.Empty).Replace('/', '\\');
        var relative = !string.IsNullOrWhiteSpace(workingModelFolder) &&
                       normalized.StartsWith(workingModelFolder.Replace('/', '\\').TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase)
            ? normalized[(workingModelFolder.TrimEnd('\\', '/').Length + 1)..]
            : normalized;
        var fileName = Path.GetFileNameWithoutExtension(normalized);

        // 1. Standard hardware & stainless sub-components (never downgraded to aluminum)
        if (fileName.Contains("不锈钢", StringComparison.Ordinal))
        {
            return new SolidWorksPartZoneClassification(
                ZoneHardware,
                "标准五金与不锈钢件",
                VehicleMaterialCatalogService.GetMaterial("304", "304"),
                IsFixedHardware: true,
                MatchRule: "FixedStainlessHardware");
        }

        if (fileName.Contains("吊环螺栓", StringComparison.Ordinal) ||
            fileName.Contains("高强螺栓", StringComparison.Ordinal) ||
            fileName.Contains("螺栓", StringComparison.Ordinal) ||
            fileName.Contains("螺母", StringComparison.Ordinal) ||
            fileName.Contains("垫圈", StringComparison.Ordinal))
        {
            return new SolidWorksPartZoneClassification(
                ZoneHardware,
                "标准五金与不锈钢件",
                VehicleMaterialCatalogService.GetMaterial("Q355B", "Q355B"),
                IsFixedHardware: true,
                MatchRule: "FixedSteelFastener");
        }

        // 2. Upper Fixed & Movable Portal Frames (门架图\固定门架 & 门架图\活动门架) -> JT/T 1430 mandatory structural steel
        if (relative.Contains("门架图\\", StringComparison.OrdinalIgnoreCase) ||
            relative.Contains("固定门架\\", StringComparison.OrdinalIgnoreCase) ||
            relative.Contains("活动门架\\", StringComparison.OrdinalIgnoreCase))
        {
            return new SolidWorksPartZoneClassification(
                ZonePortal,
                "顶部轨道门架",
                VehicleMaterialCatalogService.GetMaterial(effectiveState.PortalMaterialCode, "Q355B"),
                IsFixedHardware: false,
                MatchRule: "PortalFolder");
        }

        // 3. Safety Guardrails (30x30 tubes + inclined 24-斜 / 25-斜)
        if (fileName.Contains("方管30×30", StringComparison.OrdinalIgnoreCase) ||
            fileName.Contains("方管30x30", StringComparison.OrdinalIgnoreCase) ||
            fileName.Contains("方管30*30", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(fileName, "24-斜", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(fileName, "25-斜", StringComparison.OrdinalIgnoreCase) ||
            fileName.Contains("护栏", StringComparison.Ordinal) ||
            fileName.Contains("栏杆", StringComparison.Ordinal))
        {
            var guardCode = string.IsNullOrWhiteSpace(effectiveState.GuardrailMaterialCode)
                ? effectiveState.TrussMaterialCode
                : effectiveState.GuardrailMaterialCode;
            return new SolidWorksPartZoneClassification(
                ZoneGuardrail,
                "安全防护栏杆",
                VehicleMaterialCatalogService.GetMaterial(guardCode, effectiveState.TrussMaterialCode),
                IsFixedHardware: false,
                MatchRule: "GuardrailName");
        }

        // 4. Walkway Checkered Plates (花纹板 / 花纹铝板 across 桁架1/2/3 & 上下爬梯/翻盖门)
        // Note: 踏板上/下 & 中间板 in 上下爬梯 are verified 50x50x5 tubular ladder frame bars (G4), kept in Truss.
        if (fileName.Contains("花纹", StringComparison.Ordinal))
        {
            return new SolidWorksPartZoneClassification(
                ZoneWalkwayPlate,
                "走道踩踏花纹板",
                VehicleMaterialCatalogService.GetMaterial(effectiveState.EffectivePlateMaterialCode, "Q355B"),
                IsFixedHardware: false,
                MatchRule: "CheckeredPlateName");
        }

        // 5. Primary Structural Truss, End Tower, Ladder Frame, Flanges & Gussets
        return new SolidWorksPartZoneClassification(
            ZoneTruss,
            "主承重桁架与端塔",
            VehicleMaterialCatalogService.GetMaterial(effectiveState.TrussMaterialCode, "Q355B"),
            IsFixedHardware: false,
            MatchRule: "PrimaryTrussDefault");
    }

    public static bool IsSolidWorksMaterialSyncCommand(string? userInput)
    {
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (text.Contains('?') || text.Contains('？') ||
            text.Contains("不要", StringComparison.Ordinal) ||
            text.Contains("取消", StringComparison.Ordinal) ||
            text.Contains("怎么", StringComparison.Ordinal) ||
            text.Contains("如何", StringComparison.Ordinal) ||
            text.Contains("为什么", StringComparison.Ordinal) ||
            text.Contains("ANSYS", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("APDL", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("定型", StringComparison.Ordinal) ||
            text.Contains("导出", StringComparison.Ordinal))
        {
            return false;
        }

        var mentionsSwOr3D =
            text.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("SW", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("三维", StringComparison.Ordinal) ||
            text.Contains("3D", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("零件", StringComparison.Ordinal) ||
            text.Contains("模型", StringComparison.Ordinal);

        var mentionsMaterialOrMass =
            text.Contains("材质", StringComparison.Ordinal) ||
            text.Contains("材料", StringComparison.Ordinal) ||
            text.Contains("总重", StringComparison.Ordinal) ||
            text.Contains("质心", StringComparison.Ordinal) ||
            text.Contains("质量属性", StringComparison.Ordinal);

        var hasSyncVerb =
            text.Contains("同步", StringComparison.Ordinal) ||
            text.Contains("回写", StringComparison.Ordinal) ||
            text.Contains("写入", StringComparison.Ordinal) ||
            text.Contains("更新", StringComparison.Ordinal) ||
            text.Contains("刷新", StringComparison.Ordinal) ||
            text.Contains("重算", StringComparison.Ordinal) ||
            text.Contains("读取", StringComparison.Ordinal);

        return mentionsSwOr3D && mentionsMaterialOrMass && hasSyncVerb;
    }
}
