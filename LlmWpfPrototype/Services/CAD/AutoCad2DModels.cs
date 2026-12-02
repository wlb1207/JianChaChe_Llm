using System.Text.Json;
using System.Text.Json.Serialization;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Cad;

public sealed class AutoCad2DMappingDocument
{
    public string SchemaVersion { get; set; } = string.Empty;
    public string Description { get; set; } = string.Empty;
    public AutoCad2DMasterTemplatesSpec MasterTemplates { get; set; } = new();
    public List<AutoCad2DSheetSpec> Sheets { get; set; } = [];
    public AutoCad2DTitleBlockSpec TitleBlock { get; set; } = new();
    public List<AutoCad2DS01TechParamTarget> S01TechParamTable { get; set; } = [];
    public Dictionary<string, AutoCad2DSinglePartTitleField> SinglePartTitleFields { get; set; } = new(StringComparer.OrdinalIgnoreCase);
    public Dictionary<string, List<AutoCad2DSubAssemblyBomRow>> SubAssemblyBomTables { get; set; } = new(StringComparer.OrdinalIgnoreCase);
    public Dictionary<string, List<AutoCad2DBomRowSpec>> BomTables { get; set; } = new(StringComparer.OrdinalIgnoreCase);
    public List<AutoCad2DMetalWordCallout> MetalWordCallouts { get; set; } = [];
    public List<AutoCad2DConditionalTechNote> ConditionalTechNotes { get; set; } = [];
    public List<AutoCad2DStaticTypoFix> StaticTypoFixes { get; set; } = [];
    public List<AutoCad2DParametricDimensionSpec> ParametricDimensions { get; set; } = [];
    public Dictionary<string, Dictionary<string, double>> AuditedPresetMassParity { get; set; } = new(StringComparer.OrdinalIgnoreCase);
}

public sealed class AutoCad2DMasterTemplatesSpec
{
    public string TrussMasterFileName { get; set; } = "总图及桁架.dwg";
    public string PortalMasterFileName { get; set; } = "门架图(1月14改）.dwg";
    public string DefaultSourceDirectory { get; set; } = string.Empty;
    public string AcCoreConsoleDefaultPath { get; set; } = @"E:\CAD2024\Autodesk\AutoCAD 2024\accoreconsole.exe";
    public int SheetCountTotal { get; set; } = 14;
    public double DefaultElectroMechanicalMassKg { get; set; } = 1590.0;
    public double MovablePortalGuideWheelMassKg { get; set; } = 70.0;
}

public sealed class AutoCad2DSheetSpec
{
    public string Id { get; set; } = string.Empty;
    public int PageIndex { get; set; }
    public string DwgKey { get; set; } = string.Empty;
    public string File { get; set; } = string.Empty;
    public string DocNoOriginal { get; set; } = string.Empty;
    public string Name { get; set; } = string.Empty;
    public double[] PlotWindow { get; set; } = [];
    public string PaperSize { get; set; } = "ISO full bleed A3 (420.00 x 297.00 毫米)";
    public string PlotStyle { get; set; } = "monochrome.ctb";
}

public sealed class AutoCad2DTitleBlockSpec
{
    public List<AutoCad2DCompanyNameTarget> CompanyNames { get; set; } = [];
    public List<AutoCad2DBannerTarget> BridgeProjectBanners { get; set; } = [];
    public List<AutoCad2DDrawingNumberTarget> DrawingNumbers { get; set; } = [];
    public List<AutoCad2DDrawingNumberTarget> CrossRefDrawingNumbers { get; set; } = [];
    public List<AutoCad2DPageNumberTarget> PageNumbers { get; set; } = [];
    public List<AutoCad2DSheetWeightTarget> SheetTotalWeights { get; set; } = [];
}

public sealed class AutoCad2DCompanyNameTarget
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "MTEXT";
    public string Original { get; set; } = string.Empty;
    public string UpdateMode { get; set; } = "mtext";
    public string FormatWrapper { get; set; } = "{value}";
    public double? LongNameWidthFactor { get; set; }
    public int? LongNameCharThreshold { get; set; }
    public bool StripSpacesForTag { get; set; }
}

public sealed class AutoCad2DBannerTarget
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "MTEXT";
    public string UpdateMode { get; set; } = "mtext";
    public string FormatWrapper { get; set; } = "{value}";
    public string Original { get; set; } = string.Empty;
}

public sealed class AutoCad2DDrawingNumberTarget
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "MTEXT";
    public string UpdateMode { get; set; } = "mtext";
    public string FormatWrapper { get; set; } = "{value}";
    public string Original { get; set; } = string.Empty;
    public string Suffix { get; set; } = string.Empty;
    public bool IsLegacyFix { get; set; }
}

public sealed class AutoCad2DPageNumberTarget
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public int PageIndex { get; set; }
    public int TotalPages { get; set; } = 14;
    public string Mode { get; set; } = "split";
    public string TotalHandle { get; set; } = string.Empty;
    public string TotalEntityType { get; set; } = "TEXT";
    public string TotalFormatWrapper { get; set; } = "{value}";
    public string? CurrentHandle { get; set; }
    public string? CurrentEntityType { get; set; }
    public string? CurrentFormatWrapper { get; set; }
}

public sealed class AutoCad2DSheetWeightTarget
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "TEXT";
    public string UpdateMode { get; set; } = "text";
    public string FormatWrapper { get; set; } = "{value}";
    public string Original { get; set; } = string.Empty;
    public string Rule { get; set; } = string.Empty;
}

public sealed class AutoCad2DS01TechParamTarget
{
    public string Field { get; set; } = string.Empty;
    public string Sheet { get; set; } = "S01";
    public string DwgKey { get; set; } = "truss";
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "TEXT";
    public string Kind { get; set; } = string.Empty;
    public string Original { get; set; } = string.Empty;
    public double? LongTextWidthFactor41 { get; set; }
    public int? LongTextCharThreshold { get; set; }
}

public sealed class AutoCad2DSinglePartTitleField
{
    public string DwgKey { get; set; } = string.Empty;
    public string MaterialHandle { get; set; } = string.Empty;
    public string MaterialEntityType { get; set; } = "MTEXT";
    public string MaterialFormatWrapper { get; set; } = "{value}";
    public string Zone { get; set; } = "Portal";
    public string UnitWeightRefSheet { get; set; } = string.Empty;
}

public sealed class AutoCad2DSubAssemblyBomRow
{
    public int ItemNo { get; set; }
    public string DwgKey { get; set; } = string.Empty;
    public string UnitHandle { get; set; } = string.Empty;
    public string TotalHandle { get; set; } = string.Empty;
    public string? RefSheet { get; set; }
    public double? StaticUnitKg { get; set; }
    public int Qty { get; set; } = 1;
}

public sealed class AutoCad2DCellHandle
{
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "TEXT";
    public string FormatWrapper { get; set; } = "{value}";
}

public sealed class AutoCad2DEntmakeWeightSpec
{
    public string Layer { get; set; } = "6文字层";
    public string Style { get; set; } = "PC_TEXTSTYLE";
    public double Height { get; set; } = 69.825;
    public double WidthFactor { get; set; } = 0.667;
    public int HAlign72 { get; set; } = 4;
    public int VAlign73 { get; set; }
    public double[] UnitPoint { get; set; } = [];
    public double[] TotalPoint { get; set; } = [];
}

public sealed class AutoCad2DBomRowSpec
{
    public int ItemNo { get; set; }
    public string DwgKey { get; set; } = string.Empty;
    public string Domain { get; set; } = string.Empty;
    public string Zone { get; set; } = string.Empty;
    public string QtyStr { get; set; } = string.Empty;
    public double QtyNumeric { get; set; } = 1.0;
    public string OriginalSpec { get; set; } = string.Empty;
    public string OriginalMaterial { get; set; } = string.Empty;
    public string? SpecTemplate { get; set; }
    public AutoCad2DCellHandle? SpecCell { get; set; }
    public List<AutoCad2DCellHandle> MaterialCells { get; set; } = [];
    public List<string> DeleteDuplicateMaterialHandles { get; set; } = [];
    public AutoCad2DCellHandle? UnitWeightCell { get; set; }
    public AutoCad2DCellHandle? TotalWeightCell { get; set; }
    public List<JsonElement> GeometryRule { get; set; } = [];
    public AutoCad2DEntmakeWeightSpec? EntmakeWeightSpec { get; set; }
}

public sealed class AutoCad2DMetalWordCallout
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "MTEXT";
    public string FormatWrapper { get; set; } = "{value}";
    public string Template { get; set; } = string.Empty;
    public string Zone { get; set; } = string.Empty;
    public string Original { get; set; } = string.Empty;
}

public sealed class AutoCad2DConditionalTechNote
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "MTEXT";
    public string Kind { get; set; } = string.Empty;
    public bool HasCode3InOriginal { get; set; }
    public string FormatWrapper { get; set; } = "{value}";
    public string OriginalClean { get; set; } = string.Empty;
}

public sealed class AutoCad2DStaticTypoFix
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string EntityType { get; set; } = "MTEXT";
    public string FormatWrapper { get; set; } = "{value}";
    public string Original { get; set; } = string.Empty;
    public string Fixed { get; set; } = string.Empty;
}

public sealed class AutoCad2DParametricDimensionSpec
{
    public string Sheet { get; set; } = string.Empty;
    public string DwgKey { get; set; } = string.Empty;
    public string Handle { get; set; } = string.Empty;
    public string ParamKey { get; set; } = string.Empty;
    public string Role { get; set; } = string.Empty;
    public string OriginalRaw1 { get; set; } = string.Empty;
    public double MeasuredValue { get; set; }
    public bool AlwaysWriteEvenAtBaseline { get; set; }
}

public sealed class AutoCad2DExportOptions
{
    public string DrawingDocPrefix { get; set; } = "JC4.2";
    public bool FixLegacyTyposAndCodes { get; set; } = true;
    public bool RecalculateBomMassFromPhysics { get; set; } = true;
    public bool SyncParametricDimensionOverrides { get; set; } = true;
    public double EstimatedElectroMechanicalMassKg { get; set; } = 1590.0;
    public bool ExportAll14Sheets { get; set; } = true;
    public string? SourceDwgDirectory { get; set; }
    public string? AcCoreConsolePath { get; set; }
    public int ProcessTimeoutSeconds { get; set; } = 180;
    public bool MergeSinglePdfBinder { get; set; } = true;
    public string PythonExecutable { get; set; } = "python";

    public AutoCad2DExportOptions Clone() => new()
    {
        DrawingDocPrefix = DrawingDocPrefix,
        FixLegacyTyposAndCodes = FixLegacyTyposAndCodes,
        RecalculateBomMassFromPhysics = RecalculateBomMassFromPhysics,
        SyncParametricDimensionOverrides = SyncParametricDimensionOverrides,
        EstimatedElectroMechanicalMassKg = EstimatedElectroMechanicalMassKg,
        ExportAll14Sheets = ExportAll14Sheets,
        SourceDwgDirectory = SourceDwgDirectory,
        AcCoreConsolePath = AcCoreConsolePath,
        ProcessTimeoutSeconds = ProcessTimeoutSeconds,
        MergeSinglePdfBinder = MergeSinglePdfBinder,
        PythonExecutable = PythonExecutable
    };
}

public sealed class ReleaseManifestV2Document
{
    public int SchemaVersion { get; set; } = 1;
    public DesignReleaseRecord? Release { get; set; }
    public FiveDomainStateRecord? VehicleState { get; set; }
    public AutoCad2DExportOptions? Drawing2DOptions { get; set; }
    public JsonElement? SimulationSummary { get; set; }
    public JsonElement? Deliverables { get; set; }
}

public enum AutoCad2DEntityOperationKind
{
    SetText,
    SetTextWithWidthFactor,
    SetMText,
    SetAttDefTagPrompt,
    SetDimensionOverride,
    DeleteEntity,
    CreateText
}

public sealed record AutoCad2DCreateTextPayload(
    string Layer,
    string Style,
    double Height,
    double WidthFactor,
    int HAlign72,
    int VAlign73,
    double X,
    double Y);

public sealed record AutoCad2DEntityOperation(
    string DwgKey,
    string SheetId,
    string Handle,
    AutoCad2DEntityOperationKind Kind,
    string Category,
    string FormattedValue,
    string PlainValue,
    string? SecondaryValue = null,
    double? WidthFactor41 = null,
    AutoCad2DCreateTextPayload? CreateTextPayload = null,
    string Note = "");

public sealed record AutoCad2DBomRowCalculation(
    string SheetId,
    int ItemNo,
    string Domain,
    string Zone,
    string MaterialCode,
    double Qty,
    string SpecText,
    double UnitMassKg,
    double TotalMassKg,
    string UnitMassFormatted,
    string TotalMassFormatted);

public sealed record AutoCad2DSheetMassSummary(
    string SheetId,
    string Name,
    double RawTotalKg,
    double DisplayTotalKg,
    string DisplayText);

public sealed class AutoCad2DExportPlan
{
    public string DocPrefix { get; init; } = "JC4.2";
    public string CompanyName { get; init; } = string.Empty;
    public string BridgeProjectName { get; init; } = string.Empty;
    public string TrussMaterialCode { get; init; } = "Q355B";
    public string PortalMaterialCode { get; init; } = "Q355B";
    public string GuardrailMaterialCode { get; init; } = "Q355B";
    public string PlateMaterialCode { get; init; } = "Q355B";
    public bool IsAluminumTruss { get; init; }
    public bool IsAluminumPlate { get; init; }
    public bool IsDissimilarTrussPlate { get; init; }
    public bool RequiresGalvanicIsolation { get; init; }
    public decimal RedTubeLenMm { get; init; } = 1280m;
    public decimal LowerRedTubeLenMm { get; init; } = 1280m;
    public double StiffWMm { get; init; } = 70.0;
    public double StiffHMm { get; init; } = 130.0;
    public double CornerSizeMm { get; init; } = 70.0;
    public double StructuralOnlyMassKg { get; init; }
    public double MovablePortalGuideWheelMassKg { get; init; } = 70.0;
    public double ElectroMechanicalMassKg { get; init; } = 1590.0;
    public double VehicleSelfWeightKg { get; init; }
    public int VehicleSelfWeightRoundedKg { get; init; }
    public IReadOnlyDictionary<string, string> SheetDisplayNames { get; init; } = new Dictionary<string, string>();
    public IReadOnlyDictionary<string, AutoCad2DSheetMassSummary> SheetMasses { get; init; } = new Dictionary<string, AutoCad2DSheetMassSummary>();
    public IReadOnlyList<AutoCad2DBomRowCalculation> BomRows { get; init; } = [];
    public IReadOnlyList<AutoCad2DEntityOperation> Operations { get; init; } = [];
    public IReadOnlyList<string> Warnings { get; init; } = [];

    [JsonIgnore]
    public IReadOnlyList<AutoCad2DEntityOperation> TrussOperations =>
        Operations.Where(o => string.Equals(o.DwgKey, "truss", StringComparison.OrdinalIgnoreCase)).ToArray();

    [JsonIgnore]
    public IReadOnlyList<AutoCad2DEntityOperation> PortalOperations =>
        Operations.Where(o => string.Equals(o.DwgKey, "portal", StringComparison.OrdinalIgnoreCase)).ToArray();

    public AutoCad2DEntityOperation? FindOperationByHandle(string handle, string? category = null) =>
        Operations.FirstOrDefault(o =>
            string.Equals(o.Handle, handle, StringComparison.OrdinalIgnoreCase) &&
            (string.IsNullOrWhiteSpace(category) || string.Equals(o.Category, category, StringComparison.OrdinalIgnoreCase)));
}

public sealed record AutoCad2DGeneratedScripts(
    string TrussLspContent,
    string TrussScrContent,
    string PortalLspContent,
    string PortalScrContent,
    string TrussLspPath,
    string TrussScrPath,
    string PortalLspPath,
    string PortalScrPath,
    IReadOnlyDictionary<string, string> SheetPdfPaths);

public sealed record AutoCad2DEnvironmentStatus(
    bool IsReady,
    bool HasMappingConfig,
    bool HasAcCoreConsole,
    bool HasTrussMasterDwg,
    bool HasPortalMasterDwg,
    string AcCoreConsolePath,
    string SourceDwgDirectory,
    string TrussMasterDwgPath,
    string PortalMasterDwgPath,
    string SummaryMessage);

public sealed class AutoCad2DExportResult
{
    public bool Succeeded { get; init; }
    public bool IsDegradedSkip { get; init; }
    public string Message { get; init; } = string.Empty;
    public string OutputDirectory { get; init; } = string.Empty;
    public string ClonedTrussDwgPath { get; init; } = string.Empty;
    public string ClonedPortalDwgPath { get; init; } = string.Empty;
    public string TrussMasterSha256Before { get; init; } = string.Empty;
    public string TrussMasterSha256After { get; init; } = string.Empty;
    public string PortalMasterSha256Before { get; init; } = string.Empty;
    public string PortalMasterSha256After { get; init; } = string.Empty;
    public bool MasterFilesUnchanged =>
        !string.IsNullOrEmpty(TrussMasterSha256Before) &&
        string.Equals(TrussMasterSha256Before, TrussMasterSha256After, StringComparison.OrdinalIgnoreCase) &&
        !string.IsNullOrEmpty(PortalMasterSha256Before) &&
        string.Equals(PortalMasterSha256Before, PortalMasterSha256After, StringComparison.OrdinalIgnoreCase);
    public IReadOnlyList<string> GeneratedSheetPdfPaths { get; init; } = [];
    public string? MergedBinderPdfPath { get; init; }
    public string AuditReportJsonPath { get; init; } = string.Empty;
    public string AuditReportMarkdownPath { get; init; } = string.Empty;
    public string TrussLogPath { get; init; } = string.Empty;
    public string PortalLogPath { get; init; } = string.Empty;
    public int TrussExitCode { get; init; }
    public int PortalExitCode { get; init; }
    public long ElapsedMs { get; init; }
    public AutoCad2DExportPlan? Plan { get; init; }
    public IReadOnlyList<string> Errors { get; init; } = [];
    public IReadOnlyList<string> Warnings { get; init; } = [];
}
