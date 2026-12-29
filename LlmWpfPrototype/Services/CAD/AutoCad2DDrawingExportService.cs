using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services.Cad;

public static class AutoCad2DMappingLoader
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true
    };

    private static readonly object SyncRoot = new();
    private static AutoCad2DMappingDocument? _cached;

    public static void ResetCache()
    {
        lock (SyncRoot)
        {
            _cached = null;
        }
    }

    public static string? ResolveMappingPath()
    {
        const string fileName = "dwg-2d-sheet-mapping.json";
        var candidates = new List<string>
        {
            AppPaths.GetBundledConfigPath(fileName),
            Path.Combine(AppPaths.BaseDirectory, "Config", fileName),
            Path.Combine(Path.GetDirectoryName(typeof(AutoCad2DMappingLoader).Assembly.Location) ?? string.Empty, "Config", fileName),
            Path.Combine(AppPaths.ProjectRoot, "Config", fileName)
        };

        var dir = new DirectoryInfo(AppPaths.BaseDirectory);
        for (var depth = 0; depth < 6 && dir is not null; depth++)
        {
            candidates.Add(Path.Combine(dir.FullName, "Config", fileName));
            candidates.Add(Path.Combine(dir.FullName, "LlmWpfPrototype", "Config", fileName));
            dir = dir.Parent;
        }

        foreach (var path in candidates)
        {
            if (!string.IsNullOrWhiteSpace(path) && File.Exists(path))
            {
                return path;
            }
        }

        return null;
    }

    public static AutoCad2DMappingDocument Load()
    {
        lock (SyncRoot)
        {
            if (_cached is not null)
            {
                return _cached;
            }

            var path = ResolveMappingPath();
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
            {
                throw new FileNotFoundException(
                    "Unable to locate Config\\dwg-2d-sheet-mapping.json in bundled Config, assembly directory, or project root.",
                    "dwg-2d-sheet-mapping.json");
            }

            var json = File.ReadAllText(path, Encoding.UTF8);
            var doc = JsonSerializer.Deserialize<AutoCad2DMappingDocument>(json, JsonOptions);
            if (doc is null || doc.Sheets.Count == 0 || doc.BomTables.Count == 0)
            {
                throw new InvalidDataException($"Invalid or empty AutoCAD 2D sheet mapping JSON at '{path}'.");
            }

            _cached = doc;
            return _cached;
        }
    }
}

/// <summary>
/// Task 3: Headless AutoCAD 2024 2D Production DWG + 14-Sheet Vector PDF Batch Generator.
/// Pure AutoLISP (entget/entmod/entupd/entdel/entmake; zero ActiveX vla-* calls),
/// UTF-8 with BOM for .lsp/.scr, temporary TRUSTEDPATHS guard, 200-char MTEXT code 3/1 chunking,
/// bottom-up physics BOM mass engine, cross-material anti-welding tech notes, and SHA-256 master immutability check.
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "AutoCAD 2D 工程图纸自动出图",
    "二维出图交付",
    "依据当前三维尺寸与分部位材质自动联动更新 BOM、标注与说明，调用本机 AutoCAD 自动批量生成配套 研究版 2D DWG 图纸与矢量 PDF 合订本。",
    Order = 90)]
public static class AutoCad2DDrawingExportService
{
    private static readonly UTF8Encoding Utf8WithBom = new(encoderShouldEmitUTF8Identifier: true);
    private static readonly UTF8Encoding Utf8NoBom = new(encoderShouldEmitUTF8Identifier: false);

    private static readonly JsonSerializerOptions ReadJsonOptions = new()
    {
        PropertyNameCaseInsensitive = true
    };

    private static readonly JsonSerializerOptions WriteJsonOptions = new()
    {
        WriteIndented = true
    };

    private static readonly Regex MTextWidthFactorRegex = new(@"\\W[0-9.]+;", RegexOptions.Compiled);

    private static readonly string[] LeafBomSheets = ["S08", "S09", "S12"];
    private static readonly string[] AssemblyBomSheets = ["S03", "S05", "S07", "S10", "S14"];

    public static ReleaseManifestV2Document LoadReleaseManifest(string manifestJsonPath)
    {
        if (string.IsNullOrWhiteSpace(manifestJsonPath) || !File.Exists(manifestJsonPath))
        {
            throw new FileNotFoundException("Release manifest file not found.", manifestJsonPath);
        }

        var json = File.ReadAllText(manifestJsonPath, Encoding.UTF8);
        var manifest = JsonSerializer.Deserialize<ReleaseManifestV2Document>(json, ReadJsonOptions)
            ?? throw new InvalidDataException($"Failed to parse release manifest JSON at '{manifestJsonPath}'.");
        manifest.VehicleState ??= FiveDomainStateRecord.CreateBaseline();
        manifest.Release ??= new DesignReleaseRecord();
        return manifest;
    }

    public static AutoCad2DExportPlan BuildExportPlanFromManifest(
        string manifestJsonPath,
        AutoCad2DExportOptions? optionsOverride = null,
        AutoCad2DMappingDocument? mappingOverride = null)
    {
        var manifest = LoadReleaseManifest(manifestJsonPath);
        var effectiveOptions = MergeOptions(manifest.Drawing2DOptions, optionsOverride);
        return BuildExportPlan(manifest.Release, manifest.VehicleState!, effectiveOptions, mappingOverride);
    }

    public static AutoCad2DExportPlan BuildExportPlan(
        DesignReleaseRecord? release,
        FiveDomainStateRecord state,
        AutoCad2DExportOptions? options = null,
        AutoCad2DMappingDocument? mappingOverride = null)
    {
        ArgumentNullException.ThrowIfNull(state);

        var mapping = mappingOverride ?? AutoCad2DMappingLoader.Load();
        var opts = (options ?? new AutoCad2DExportOptions()).Clone();
        var docPrefix = string.IsNullOrWhiteSpace(opts.DrawingDocPrefix) ? "JC4.2" : ResearchScope.NeutralText(opts.DrawingDocPrefix.Trim());

        const string defaultCompany = "编制单位待填写";
        var companyName = !string.IsNullOrWhiteSpace(release?.CompanyName)
            ? ResearchScope.NeutralText(release!.CompanyName.Trim())
            : defaultCompany;

        const string defaultBanner = "桥梁检查车研究方案";
        var bridgeProjectName = ResearchScope.NeutralText(ResolveBridgeProjectBanner(release?.BridgeProjectName, defaultBanner));

        // 1. Resolve 4-zone engineering materials
        var trussMat = VehicleMaterialCatalogService.GetMaterial(state.TrussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(state.PortalMaterialCode, "Q355B");
        var guardMat = VehicleMaterialCatalogService.GetMaterial(state.GuardrailMaterialCode, trussMat.Code);
        var plateMat = VehicleMaterialCatalogService.GetMaterial(state.EffectivePlateMaterialCode, "Q355B");

        var isDissimilarTrussPlate = trussMat.IsAluminum != plateMat.IsAluminum;
        var requiresGalvanic = isDissimilarTrussPlate || (trussMat.IsAluminum != portalMat.IsAluminum);

        // 2. Derived parametric dimensions (C4 / G1 / G5 linkage)
        var redTubeLen = 1280m + (70m - state.UpperB);
        var lowerRedTubeLen = 1280m + (70m - state.LowerB);
        var isBaselinePortal = state.PortalTf == 7.0m && state.PortalTw == 10.0m;
        var stiffW = isBaselinePortal ? 70.0 : Math.Round((150.0 - (double)state.PortalTw) / 2.0 - 0.5);
        var stiffH = isBaselinePortal ? 130.0 : Math.Round(150.0 - 2.0 * (double)state.PortalTf - 0.5);
        var cornerSize = isBaselinePortal ? 70.0 : Math.Min(70.0, stiffW);

        var trussMetal = trussMat.IsAluminum ? "铝" : "钢";
        var guardMetal = guardMat.IsAluminum ? "铝" : "钢";
        var plateMetal = plateMat.IsAluminum ? "铝" : "钢";

        var placeholders = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["UpperB"] = FormatDim(state.UpperB),
            ["UpperH"] = FormatDim(state.UpperH),
            ["UpperT"] = FormatDim(state.UpperT),
            ["LowerB"] = FormatDim(state.LowerB),
            ["LowerH"] = FormatDim(state.LowerH),
            ["LowerT"] = FormatDim(state.LowerT),
            ["Col70T"] = FormatDim(state.Col70T),
            ["WebT"] = FormatDim(state.WebT),
            ["TowerT"] = FormatDim(state.TowerT),
            ["GuardrailB"] = FormatDim(state.GuardrailB > 0m ? state.GuardrailB : 30.0m),
            ["GuardrailT"] = FormatDim(state.GuardrailT),
            ["PlateMidT"] = FormatDim(state.PlateMidT),
            ["PlateIncT"] = FormatDim(state.PlateIncT),
            ["PlateKickT"] = FormatDim(state.EffectivePlateKickT),
            ["PlateEndT"] = state.IsAluminumDeck ? FormatDim(state.PlateMidT) : "4",
            ["FlangeT"] = FormatDim(state.FlangeT),
            ["PortalTw"] = FormatDim(state.PortalTw),
            ["PortalTf"] = FormatDim(state.PortalTf),
            ["RedTubeLen"] = FormatDim(redTubeLen),
            ["LowerRedTubeLen"] = FormatDim(lowerRedTubeLen),
            ["StiffW"] = FormatDim(stiffW),
            ["StiffH"] = FormatDim(stiffH),
            ["CornerSize"] = FormatDim(cornerSize),
            ["TrussMetal"] = trussMetal,
            ["GuardMetal"] = guardMetal,
            ["PlateMetal"] = plateMetal
        };

        var zoneMaterials = new Dictionary<string, EngineeringMaterialSpec>(StringComparer.OrdinalIgnoreCase)
        {
            ["Truss"] = trussMat,
            ["Portal"] = portalMat,
            ["Guardrail"] = guardMat,
            ["WalkwayPlate"] = plateMat
        };

        var warnings = new List<string>();
        var ops = new List<AutoCad2DEntityOperation>();
        var bomCalcs = new List<AutoCad2DBomRowCalculation>();
        var sheetRawMass = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);

        // 3. Bottom-up BOM physics mass calculation
        // 3a. Single-part leaf S11 (吊板)
        sheetRawMass["S11"] = 4.0 * (portalMat.DensityKgPerM3 / 7850.0);

        // 3b. Leaf BOM sheets (S08, S09, S12) followed by Assembly BOM sheets (S03, S05, S07, S10, S14)
        foreach (var sheetId in LeafBomSheets.Concat(AssemblyBomSheets))
        {
            if (!mapping.BomTables.TryGetValue(sheetId, out var rows))
            {
                warnings.Add($"Missing BOM table for sheet {sheetId} in mapping JSON.");
                sheetRawMass[sheetId] = 0.0;
                continue;
            }

            var sheetTotal = 0.0;
            foreach (var row in rows)
            {
                var unitMass = ComputeBomRowUnitMassKg(
                    row,
                    state,
                    zoneMaterials,
                    sheetRawMass,
                    redTubeLen,
                    stiffW,
                    stiffH,
                    cornerSize);
                var totalMass = unitMass * row.QtyNumeric;
                sheetTotal += totalMass;

                var resolvedSpec = !string.IsNullOrWhiteSpace(row.SpecTemplate)
                    ? ExpandTemplate(row.SpecTemplate, placeholders)
                    : row.OriginalSpec;

                var isEditableZone = zoneMaterials.TryGetValue(row.Zone, out var zoneMat);
                var effectiveMatCode = isEditableZone ? zoneMat!.Code : row.OriginalMaterial;

                var unitFmt = FormatRowWeight(unitMass);
                var totalFmt = FormatRowWeight(totalMass);

                bomCalcs.Add(new AutoCad2DBomRowCalculation(
                    SheetId: sheetId,
                    ItemNo: row.ItemNo,
                    Domain: row.Domain,
                    Zone: row.Zone,
                    MaterialCode: effectiveMatCode,
                    Qty: row.QtyNumeric,
                    SpecText: resolvedSpec,
                    UnitMassKg: unitMass,
                    TotalMassKg: totalMass,
                    UnitMassFormatted: unitFmt,
                    TotalMassFormatted: totalFmt));

                // Spec cell operation
                if (!string.IsNullOrWhiteSpace(row.SpecTemplate) && row.SpecCell is not null && !string.IsNullOrWhiteSpace(row.SpecCell.Handle))
                {
                    ops.Add(CreateTextOrMTextOp(
                        row.DwgKey,
                        sheetId,
                        row.SpecCell.Handle,
                        row.SpecCell.EntityType,
                        row.SpecCell.FormatWrapper,
                        resolvedSpec,
                        "BomSpec",
                        $"{sheetId}#{row.ItemNo} {row.Domain}"));
                }

                // Delete duplicate stacked material handles (e.g., S07 item 20 handle 335B71)
                var deleteSet = new HashSet<string>(row.DeleteDuplicateMaterialHandles ?? [], StringComparer.OrdinalIgnoreCase);
                foreach (var delHandle in deleteSet)
                {
                    if (!string.IsNullOrWhiteSpace(delHandle))
                    {
                        ops.Add(new AutoCad2DEntityOperation(
                            DwgKey: row.DwgKey,
                            SheetId: sheetId,
                            Handle: delHandle,
                            Kind: AutoCad2DEntityOperationKind.DeleteEntity,
                            Category: "BomDuplicateDelete",
                            FormattedValue: string.Empty,
                            PlainValue: string.Empty,
                            Note: $"Delete stacked duplicate material handle on {sheetId}#{row.ItemNo}"));
                    }
                }

                // Material cell(s) — only Truss/Portal/Guardrail/WalkwayPlate; skip Hardware & SubAssembly & deleted handles
                if (isEditableZone)
                {
                    foreach (var matCell in row.MaterialCells)
                    {
                        if (string.IsNullOrWhiteSpace(matCell.Handle) || deleteSet.Contains(matCell.Handle))
                        {
                            continue;
                        }

                        ops.Add(CreateTextOrMTextOp(
                            row.DwgKey,
                            sheetId,
                            matCell.Handle,
                            matCell.EntityType,
                            matCell.FormatWrapper,
                            zoneMat!.Code,
                            "BomMaterial",
                            $"{sheetId}#{row.ItemNo} {row.Zone}"));
                    }
                }

                // Weight cells (skip fixed_hw which carries no mass cells)
                var ruleKind = GetRuleKind(row.GeometryRule);
                if (opts.RecalculateBomMassFromPhysics && !string.Equals(ruleKind, "fixed_hw", StringComparison.OrdinalIgnoreCase))
                {
                    if (row.UnitWeightCell is not null && !string.IsNullOrWhiteSpace(row.UnitWeightCell.Handle))
                    {
                        ops.Add(CreateTextOrMTextOp(
                            row.DwgKey,
                            sheetId,
                            row.UnitWeightCell.Handle,
                            row.UnitWeightCell.EntityType,
                            row.UnitWeightCell.FormatWrapper,
                            unitFmt,
                            "BomUnitWeight",
                            $"{sheetId}#{row.ItemNo} unit kg"));
                    }

                    if (row.TotalWeightCell is not null && !string.IsNullOrWhiteSpace(row.TotalWeightCell.Handle))
                    {
                        ops.Add(CreateTextOrMTextOp(
                            row.DwgKey,
                            sheetId,
                            row.TotalWeightCell.Handle,
                            row.TotalWeightCell.EntityType,
                            row.TotalWeightCell.FormatWrapper,
                            totalFmt,
                            "BomTotalWeight",
                            $"{sheetId}#{row.ItemNo} total kg"));
                    }

                    // S10 item 20 (16*150*650): emit 2 CreateText (entmake) operations for missing unit & total cells
                    if (row.EntmakeWeightSpec is { } entSpec)
                    {
                        if (entSpec.UnitPoint.Length >= 2)
                        {
                            ops.Add(new AutoCad2DEntityOperation(
                                DwgKey: row.DwgKey,
                                SheetId: sheetId,
                                Handle: string.Empty,
                                Kind: AutoCad2DEntityOperationKind.CreateText,
                                Category: "BomEntmakeWeight",
                                FormattedValue: unitFmt,
                                PlainValue: unitFmt,
                                CreateTextPayload: new AutoCad2DCreateTextPayload(
                                    entSpec.Layer,
                                    entSpec.Style,
                                    entSpec.Height,
                                    entSpec.WidthFactor,
                                    entSpec.HAlign72,
                                    entSpec.VAlign73,
                                    entSpec.UnitPoint[0],
                                    entSpec.UnitPoint[1]),
                                Note: $"{sheetId}#{row.ItemNo} entmake unit weight"));
                        }

                        if (entSpec.TotalPoint.Length >= 2)
                        {
                            ops.Add(new AutoCad2DEntityOperation(
                                DwgKey: row.DwgKey,
                                SheetId: sheetId,
                                Handle: string.Empty,
                                Kind: AutoCad2DEntityOperationKind.CreateText,
                                Category: "BomEntmakeWeight",
                                FormattedValue: totalFmt,
                                PlainValue: totalFmt,
                                CreateTextPayload: new AutoCad2DCreateTextPayload(
                                    entSpec.Layer,
                                    entSpec.Style,
                                    entSpec.Height,
                                    entSpec.WidthFactor,
                                    entSpec.HAlign72,
                                    entSpec.VAlign73,
                                    entSpec.TotalPoint[0],
                                    entSpec.TotalPoint[1]),
                                Note: $"{sheetId}#{row.ItemNo} entmake total weight"));
                        }
                    }
                }
            }

            sheetRawMass[sheetId] = sheetTotal;
        }

        // 3c. S13 movable portal assembly = S14 + 70 kg (30 bottom guide wheels + 40 side guide wheels)
        var guideWheelMassKg = mapping.MasterTemplates.MovablePortalGuideWheelMassKg;
        sheetRawMass["S13"] = sheetRawMass.GetValueOrDefault("S14") + guideWheelMassKg;

        // 3d. Pinned M3 vehicle self-weight formula:
        //     S01 = S03 + 2*S05 + 2*S07 + S10 + S13 + estimatedElectroMechanicalMassKg (NEVER double-count +70 kg!)
        var structuralOnlyMassKg =
            sheetRawMass.GetValueOrDefault("S03") +
            2.0 * sheetRawMass.GetValueOrDefault("S05") +
            2.0 * sheetRawMass.GetValueOrDefault("S07") +
            sheetRawMass.GetValueOrDefault("S10") +
            sheetRawMass.GetValueOrDefault("S14");

        var vehicleSelfWeightKg =
            sheetRawMass.GetValueOrDefault("S03") +
            2.0 * sheetRawMass.GetValueOrDefault("S05") +
            2.0 * sheetRawMass.GetValueOrDefault("S07") +
            sheetRawMass.GetValueOrDefault("S10") +
            sheetRawMass.GetValueOrDefault("S13") +
            opts.EstimatedElectroMechanicalMassKg;

        var vehicleSelfWeightRoundedKg = (int)Math.Round(vehicleSelfWeightKg, MidpointRounding.AwayFromZero);

        var sheetNameLookup = mapping.Sheets.ToDictionary(
            s => s.Id,
            s => ResolveSheetDisplayName(s, bridgeProjectName),
            StringComparer.OrdinalIgnoreCase);
        var sheetSummaries = new Dictionary<string, AutoCad2DSheetMassSummary>(StringComparer.OrdinalIgnoreCase);
        foreach (var kvp in sheetRawMass)
        {
            var dispKg = Math.Round(kvp.Value, 1, MidpointRounding.AwayFromZero);
            sheetSummaries[kvp.Key] = new AutoCad2DSheetMassSummary(
                SheetId: kvp.Key,
                Name: sheetNameLookup.GetValueOrDefault(kvp.Key, kvp.Key),
                RawTotalKg: kvp.Value,
                DisplayTotalKg: dispKg,
                DisplayText: FormatSheetTotalWeight(kvp.Value));
        }

        // 4. Title block: Company names (14 handles)
        foreach (var cn in mapping.TitleBlock.CompanyNames)
        {
            if (string.Equals(cn.UpdateMode, "attdef_tag_prompt", StringComparison.OrdinalIgnoreCase))
            {
                var tagValue = cn.StripSpacesForTag
                    ? string.Concat(companyName.Where(c => !char.IsWhiteSpace(c)))
                    : companyName;
                ops.Add(new AutoCad2DEntityOperation(
                    DwgKey: cn.DwgKey,
                    SheetId: cn.Sheet,
                    Handle: cn.Handle,
                    Kind: AutoCad2DEntityOperationKind.SetAttDefTagPrompt,
                    Category: "CompanyName",
                    FormattedValue: tagValue,
                    PlainValue: companyName,
                    SecondaryValue: companyName,
                    Note: $"{cn.Sheet} ATTDEF tag(code 2, no spaces) + prompt(code 3)"));
            }
            else
            {
                var wrapper = cn.FormatWrapper;
                if (cn.LongNameWidthFactor.HasValue &&
                    cn.LongNameCharThreshold.HasValue &&
                    companyName.Length >= cn.LongNameCharThreshold.Value)
                {
                    var wf = cn.LongNameWidthFactor.Value;
                    if (companyName.Length > 14)
                    {
                        wf = Math.Max(0.42, Math.Round(wf * 14.0 / companyName.Length, 2));
                    }

                    var wfToken = $"\\W{wf.ToString("0.##", CultureInfo.InvariantCulture)};";
                    wrapper = MTextWidthFactorRegex.IsMatch(wrapper)
                        ? MTextWidthFactorRegex.Replace(wrapper, wfToken, 1)
                        : wrapper.Replace("{value}", wfToken + "{value}", StringComparison.Ordinal);
                }

                ops.Add(CreateTextOrMTextOp(
                    cn.DwgKey,
                    cn.Sheet,
                    cn.Handle,
                    cn.EntityType,
                    wrapper,
                    companyName,
                    "CompanyName",
                    $"{cn.Sheet} company name"));
            }
        }

        // 5. Title block: S01 bridge project banners
        foreach (var banner in mapping.TitleBlock.BridgeProjectBanners)
        {
            ops.Add(CreateTextOrMTextOp(
                banner.DwgKey,
                banner.Sheet,
                banner.Handle,
                banner.EntityType,
                banner.FormatWrapper,
                bridgeProjectName,
                "BridgeBanner",
                $"{banner.Sheet} bridge project banner"));
        }

        // 6. Title block: Drawing numbers (14) + Cross-ref drawing numbers (13)
        foreach (var dn in mapping.TitleBlock.DrawingNumbers)
        {
            if (dn.IsLegacyFix && !opts.FixLegacyTyposAndCodes)
            {
                continue;
            }

            var targetCode = docPrefix + dn.Suffix;
            ops.Add(CreateTextOrMTextOp(
                dn.DwgKey,
                dn.Sheet,
                dn.Handle,
                dn.EntityType,
                dn.FormatWrapper,
                targetCode,
                "DrawingNumber",
                dn.IsLegacyFix ? $"{dn.Sheet} drawing number (legacy fix: {dn.Original} -> {targetCode})" : $"{dn.Sheet} drawing number"));
        }

        foreach (var cr in mapping.TitleBlock.CrossRefDrawingNumbers)
        {
            if (cr.IsLegacyFix && !opts.FixLegacyTyposAndCodes)
            {
                continue;
            }

            var targetCode = docPrefix + cr.Suffix;
            ops.Add(CreateTextOrMTextOp(
                cr.DwgKey,
                cr.Sheet,
                cr.Handle,
                cr.EntityType,
                cr.FormatWrapper,
                targetCode,
                "CrossRefDrawingNumber",
                cr.IsLegacyFix ? $"{cr.Sheet} cross-ref (legacy fix: {cr.Original} -> {targetCode})" : $"{cr.Sheet} cross-ref drawing number"));
        }

        // 7. Title block: Page numbers (27 handles across 14 sheets)
        foreach (var pn in mapping.TitleBlock.PageNumbers)
        {
            if (string.Equals(pn.Mode, "combined", StringComparison.OrdinalIgnoreCase))
            {
                var combined = $"共 {pn.TotalPages} 页     第 {pn.PageIndex} 页";
                ops.Add(CreateTextOrMTextOp(
                    pn.DwgKey,
                    pn.Sheet,
                    pn.TotalHandle,
                    pn.TotalEntityType,
                    pn.TotalFormatWrapper,
                    combined,
                    "PageNumber",
                    $"{pn.Sheet} combined page {pn.PageIndex}/{pn.TotalPages}"));
            }
            else
            {
                var totalText = $"共  {pn.TotalPages}  页";
                ops.Add(CreateTextOrMTextOp(
                    pn.DwgKey,
                    pn.Sheet,
                    pn.TotalHandle,
                    pn.TotalEntityType,
                    pn.TotalFormatWrapper,
                    totalText,
                    "PageNumber",
                    $"{pn.Sheet} total pages"));

                if (!string.IsNullOrWhiteSpace(pn.CurrentHandle))
                {
                    var currentText = $"第  {pn.PageIndex}  页";
                    ops.Add(CreateTextOrMTextOp(
                        pn.DwgKey,
                        pn.Sheet,
                        pn.CurrentHandle,
                        pn.CurrentEntityType ?? "TEXT",
                        pn.CurrentFormatWrapper ?? "{value}",
                        currentText,
                        "PageNumber",
                        $"{pn.Sheet} page index {pn.PageIndex}"));
                }
            }
        }

        // 8. Title block: Sheet total weights (10 handles)
        if (opts.RecalculateBomMassFromPhysics)
        {
            foreach (var sw in mapping.TitleBlock.SheetTotalWeights)
            {
                if (!sheetSummaries.TryGetValue(sw.Sheet, out var summary))
                {
                    continue;
                }

                ops.Add(CreateTextOrMTextOp(
                    sw.DwgKey,
                    sw.Sheet,
                    sw.Handle,
                    sw.EntityType,
                    sw.FormatWrapper,
                    summary.DisplayText,
                    "SheetTotalWeight",
                    $"{sw.Sheet} total weight = {summary.RawTotalKg:0.00} kg"));
            }
        }

        // 9. S01 technical parameter table (6 handles)
        var ratedL = Math.Round(state.RatedLiveLoadKg, MidpointRounding.AwayFromZero);
        var midL = Math.Round(state.RatedLiveLoadKg * 0.5, MidpointRounding.AwayFromZero);
        var endL = Math.Round(state.RatedLiveLoadKg * 0.25, MidpointRounding.AwayFromZero);

        foreach (var tp in mapping.S01TechParamTable)
        {
            string value = tp.Kind switch
            {
                "vehicle_self_weight" => $"{vehicleSelfWeightRoundedKg}kg",
                "rated_live_load" => $"≤{ratedL:0}kg",
                "mid_live_load" => $"≤{midL:0}kg",
                "end_live_load" => $"≤{endL:0}kg",
                "portal_material_desc" => $"龙门及驱动系统结构 {portalMat.Code}、45等",
                "truss_material_desc" => string.Equals(guardMat.Code, trussMat.Code, StringComparison.OrdinalIgnoreCase)
                    ? $"桁架系统 杆件、板：{trussMat.Code}，花纹板：{plateMat.Code}"
                    : $"桁架系统 杆件：{trussMat.Code}，护栏：{guardMat.Code}，花纹板：{plateMat.Code}",
                _ => tp.Original
            };

            if (tp.LongTextWidthFactor41.HasValue &&
                tp.LongTextCharThreshold.HasValue &&
                value.Length >= tp.LongTextCharThreshold.Value)
            {
                ops.Add(new AutoCad2DEntityOperation(
                    DwgKey: tp.DwgKey,
                    SheetId: tp.Sheet,
                    Handle: tp.Handle,
                    Kind: AutoCad2DEntityOperationKind.SetTextWithWidthFactor,
                    Category: "S01TechParam",
                    FormattedValue: value,
                    PlainValue: value,
                    WidthFactor41: tp.LongTextWidthFactor41.Value,
                    Note: $"S01 {tp.Field} (adaptive code 41={tp.LongTextWidthFactor41.Value:0.##})"));
            }
            else
            {
                ops.Add(CreateTextOrMTextOp(
                    tp.DwgKey,
                    tp.Sheet,
                    tp.Handle,
                    tp.EntityType,
                    "{value}",
                    value,
                    "S01TechParam",
                    $"S01 {tp.Field}"));
            }
        }

        // 10. Single-part title fields (S11 material 31DB62)
        foreach (var (sheetId, field) in mapping.SinglePartTitleFields)
        {
            if (zoneMaterials.TryGetValue(field.Zone, out var mat) && !string.IsNullOrWhiteSpace(field.MaterialHandle))
            {
                ops.Add(CreateTextOrMTextOp(
                    field.DwgKey,
                    sheetId,
                    field.MaterialHandle,
                    field.MaterialEntityType,
                    field.MaterialFormatWrapper,
                    mat.Code,
                    "SinglePartMaterial",
                    $"{sheetId} single-part material ({field.Zone})"));
            }
        }

        // 11. Sub-assembly BOM tables (S13 row 1 references S14 total)
        if (opts.RecalculateBomMassFromPhysics)
        {
            foreach (var (sheetId, rows) in mapping.SubAssemblyBomTables)
            {
                foreach (var row in rows)
                {
                    if (string.IsNullOrWhiteSpace(row.RefSheet) || !sheetSummaries.TryGetValue(row.RefSheet, out var refSum))
                    {
                        continue;
                    }

                    var unitStr = refSum.DisplayText;
                    var totStr = FormatSheetTotalWeight(refSum.RawTotalKg * row.Qty);
                    if (!string.IsNullOrWhiteSpace(row.UnitHandle))
                    {
                        ops.Add(CreateTextOrMTextOp(row.DwgKey, sheetId, row.UnitHandle, "TEXT", "{value}", unitStr, "SubAssemblyWeight", $"{sheetId}#{row.ItemNo} unit <- {row.RefSheet}"));
                    }
                    if (!string.IsNullOrWhiteSpace(row.TotalHandle))
                    {
                        ops.Add(CreateTextOrMTextOp(row.DwgKey, sheetId, row.TotalHandle, "TEXT", "{value}", totStr, "SubAssemblyWeight", $"{sheetId}#{row.ItemNo} total <- {row.RefSheet}"));
                    }
                }
            }
        }

        // 12. Metal word callouts (S08 335CD5, S09 335E06)
        foreach (var callout in mapping.MetalWordCallouts)
        {
            var text = ExpandTemplate(callout.Template, placeholders);
            ops.Add(CreateTextOrMTextOp(
                callout.DwgKey,
                callout.Sheet,
                callout.Handle,
                callout.EntityType,
                callout.FormatWrapper,
                text,
                "MetalWordCallout",
                $"{callout.Sheet} metal word callout ({callout.Zone})"));
        }

        // 13. Conditional technical notes (13 handles)
        foreach (var note in mapping.ConditionalTechNotes)
        {
            var noteText = BuildConditionalTechNoteText(
                note,
                state,
                trussMat,
                portalMat,
                plateMat,
                opts.FixLegacyTyposAndCodes);

            if (noteText is null)
            {
                continue;
            }

            ops.Add(CreateTextOrMTextOp(
                note.DwgKey,
                note.Sheet,
                note.Handle,
                note.EntityType,
                note.FormatWrapper,
                noteText,
                "ConditionalTechNote",
                $"{note.Sheet} {note.Kind}"));
        }

        // 14. Static typo fixes (S03 33559D)
        if (opts.FixLegacyTyposAndCodes)
        {
            foreach (var fix in mapping.StaticTypoFixes)
            {
                ops.Add(CreateTextOrMTextOp(
                    fix.DwgKey,
                    fix.Sheet,
                    fix.Handle,
                    fix.EntityType,
                    fix.FormatWrapper,
                    fix.Fixed,
                    "StaticTypoFix",
                    $"{fix.Sheet} static typo fix"));
            }
        }

        // 15. Parametric dimension overrides (28 audit-corrected DIMENSION handles)
        if (opts.SyncParametricDimensionOverrides)
        {
            foreach (var dim in mapping.ParametricDimensions)
            {
                var (targetValue, isChanged) = ResolveParametricDimension(
                    dim.ParamKey,
                    state,
                    redTubeLen,
                    lowerRedTubeLen,
                    isBaselinePortal,
                    stiffW,
                    stiffH,
                    cornerSize);

                var shouldEmit = isChanged || (dim.AlwaysWriteEvenAtBaseline && opts.FixLegacyTyposAndCodes);
                if (!shouldEmit)
                {
                    continue;
                }

                var textVal = FormatDim(targetValue);
                ops.Add(new AutoCad2DEntityOperation(
                    DwgKey: dim.DwgKey,
                    SheetId: dim.Sheet,
                    Handle: dim.Handle,
                    Kind: AutoCad2DEntityOperationKind.SetDimensionOverride,
                    Category: "ParametricDimension",
                    FormattedValue: textVal,
                    PlainValue: textVal,
                    Note: $"{dim.Sheet} {dim.ParamKey}={textVal} ({dim.Role})"));
            }
        }

        return new AutoCad2DExportPlan
        {
            DocPrefix = docPrefix,
            CompanyName = companyName,
            BridgeProjectName = bridgeProjectName,
            TrussMaterialCode = trussMat.Code,
            PortalMaterialCode = portalMat.Code,
            GuardrailMaterialCode = guardMat.Code,
            PlateMaterialCode = plateMat.Code,
            IsAluminumTruss = trussMat.IsAluminum,
            IsAluminumPlate = plateMat.IsAluminum,
            IsDissimilarTrussPlate = isDissimilarTrussPlate,
            RequiresGalvanicIsolation = requiresGalvanic,
            RedTubeLenMm = redTubeLen,
            LowerRedTubeLenMm = lowerRedTubeLen,
            StiffWMm = stiffW,
            StiffHMm = stiffH,
            CornerSizeMm = cornerSize,
            StructuralOnlyMassKg = Math.Round(structuralOnlyMassKg, 2),
            MovablePortalGuideWheelMassKg = guideWheelMassKg,
            ElectroMechanicalMassKg = opts.EstimatedElectroMechanicalMassKg,
            VehicleSelfWeightKg = Math.Round(vehicleSelfWeightKg, 2),
            VehicleSelfWeightRoundedKg = vehicleSelfWeightRoundedKg,
            SheetDisplayNames = sheetNameLookup,
            SheetMasses = sheetSummaries,
            BomRows = bomCalcs,
            Operations = ops,
            Warnings = warnings
        };
    }

    public static AutoCad2DGeneratedScripts EmitScripts(
        AutoCad2DExportPlan plan,
        string outputDirectory,
        AutoCad2DExportOptions? options = null,
        AutoCad2DMappingDocument? mappingOverride = null,
        bool writeToDisk = true)
    {
        ArgumentNullException.ThrowIfNull(plan);
        if (string.IsNullOrWhiteSpace(outputDirectory))
        {
            throw new ArgumentException("Output directory must be provided.", nameof(outputDirectory));
        }

        var mapping = mappingOverride ?? AutoCad2DMappingLoader.Load();
        var opts = (options ?? new AutoCad2DExportOptions()).Clone();

        var fullOut = AppPaths.RequireWorkPath(Path.GetFullPath(outputDirectory));
        var scriptsDir = Path.Combine(fullOut, "scripts");
        var pdfDir = Path.Combine(fullOut, "pdf");

        var trussLspPath = Path.Combine(scriptsDir, "truss_patch.lsp");
        var trussScrPath = Path.Combine(scriptsDir, "truss_batch.scr");
        var portalLspPath = Path.Combine(scriptsDir, "portal_patch.lsp");
        var portalScrPath = Path.Combine(scriptsDir, "portal_batch.scr");

        var sheetPdfPaths = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        var orderedSheets = mapping.Sheets.OrderBy(s => s.PageIndex).ToList();
        foreach (var sheet in orderedSheets)
        {
            var pdfFileName = ResolveSheetPdfFileName(sheet, plan.BridgeProjectName);
            var pdfPath = Path.Combine(pdfDir, pdfFileName);
            sheetPdfPaths[sheet.Id] = pdfPath;
        }

        var trussLsp = BuildLispFileContent("JCC_APPLY_TRUSS", plan.TrussOperations);
        var portalLsp = BuildLispFileContent("JCC_APPLY_PORTAL", plan.PortalOperations);

        var trussSheets = orderedSheets
            .Where(s => string.Equals(s.DwgKey, "truss", StringComparison.OrdinalIgnoreCase))
            .ToList();
        var portalSheets = orderedSheets
            .Where(s => string.Equals(s.DwgKey, "portal", StringComparison.OrdinalIgnoreCase))
            .ToList();

        if (!opts.ExportAll14Sheets)
        {
            trussSheets = trussSheets.Take(1).ToList();
            portalSheets = portalSheets.Take(1).ToList();
        }

        var trussScr = BuildScrFileContent(scriptsDir, trussLspPath, "JCC_APPLY_TRUSS", trussSheets, sheetPdfPaths);
        var portalScr = BuildScrFileContent(scriptsDir, portalLspPath, "JCC_APPLY_PORTAL", portalSheets, sheetPdfPaths);

        if (writeToDisk)
        {
            Directory.CreateDirectory(scriptsDir);
            Directory.CreateDirectory(pdfDir);
            File.WriteAllText(trussLspPath, trussLsp, Utf8WithBom);
            File.WriteAllText(trussScrPath, trussScr, Utf8WithBom);
            File.WriteAllText(portalLspPath, portalLsp, Utf8WithBom);
            File.WriteAllText(portalScrPath, portalScr, Utf8WithBom);
        }

        return new AutoCad2DGeneratedScripts(
            TrussLspContent: trussLsp,
            TrussScrContent: trussScr,
            PortalLspContent: portalLsp,
            PortalScrContent: portalScr,
            TrussLspPath: trussLspPath,
            TrussScrPath: trussScrPath,
            PortalLspPath: portalLspPath,
            PortalScrPath: portalScrPath,
            SheetPdfPaths: sheetPdfPaths);
    }

    public static AutoCad2DEnvironmentStatus ProbeEnvironment(AutoCad2DExportOptions? options = null)
    {
        try
        {
            var mappingPath = AutoCad2DMappingLoader.ResolveMappingPath();
            if (string.IsNullOrWhiteSpace(mappingPath) || !File.Exists(mappingPath))
            {
                return new AutoCad2DEnvironmentStatus(
                    IsReady: false,
                    HasMappingConfig: false,
                    HasAcCoreConsole: false,
                    HasTrussMasterDwg: false,
                    HasPortalMasterDwg: false,
                    AcCoreConsolePath: string.Empty,
                    SourceDwgDirectory: string.Empty,
                    TrussMasterDwgPath: string.Empty,
                    PortalMasterDwgPath: string.Empty,
                    SummaryMessage: "未找到 2D 映射配置文件 dwg-2d-sheet-mapping.json");
            }

            var mapping = AutoCad2DMappingLoader.Load();
            var opts = options ?? new AutoCad2DExportOptions();

            var sourceDir = !string.IsNullOrWhiteSpace(opts.SourceDwgDirectory)
                ? opts.SourceDwgDirectory!
                : mapping.MasterTemplates.DefaultSourceDirectory;
            var trussPath = string.IsNullOrWhiteSpace(sourceDir)
                ? string.Empty
                : Path.Combine(sourceDir, mapping.MasterTemplates.TrussMasterFileName);
            var portalPath = string.IsNullOrWhiteSpace(sourceDir)
                ? string.Empty
                : Path.Combine(sourceDir, mapping.MasterTemplates.PortalMasterFileName);

            var accorePath = ResolveAcCoreConsolePath(
                !string.IsNullOrWhiteSpace(opts.AcCoreConsolePath)
                    ? opts.AcCoreConsolePath
                    : mapping.MasterTemplates.AcCoreConsoleDefaultPath,
                allowFallbackDiscovery: string.IsNullOrWhiteSpace(opts.AcCoreConsolePath));

            var hasAccore = !string.IsNullOrWhiteSpace(accorePath) && File.Exists(accorePath);
            var hasTruss = !string.IsNullOrWhiteSpace(trussPath) && File.Exists(trussPath);
            var hasPortal = !string.IsNullOrWhiteSpace(portalPath) && File.Exists(portalPath);
            var isReady = hasAccore && hasTruss && hasPortal;

            string summary;
            if (isReady)
            {
                summary = "AutoCAD 无头引擎与两份只读母版 DWG 已就绪";
            }
            else
            {
                var missing = new List<string>();
                if (!hasAccore) missing.Add("未检测到本机 AutoCAD accoreconsole.exe");
                if (!hasTruss || !hasPortal) missing.Add("未检测到客户只读母版 DWG");
                summary = string.Join("；", missing);
            }

            return new AutoCad2DEnvironmentStatus(
                IsReady: isReady,
                HasMappingConfig: true,
                HasAcCoreConsole: hasAccore,
                HasTrussMasterDwg: hasTruss,
                HasPortalMasterDwg: hasPortal,
                AcCoreConsolePath: accorePath,
                SourceDwgDirectory: sourceDir,
                TrussMasterDwgPath: trussPath,
                PortalMasterDwgPath: portalPath,
                SummaryMessage: summary);
        }
        catch (Exception ex)
        {
            return new AutoCad2DEnvironmentStatus(
                IsReady: false,
                HasMappingConfig: false,
                HasAcCoreConsole: false,
                HasTrussMasterDwg: false,
                HasPortalMasterDwg: false,
                AcCoreConsolePath: string.Empty,
                SourceDwgDirectory: string.Empty,
                TrussMasterDwgPath: string.Empty,
                PortalMasterDwgPath: string.Empty,
                SummaryMessage: $"环境检测异常：{ex.Message}");
        }
    }

    public static string ResolveAcCoreConsolePath(string? preferredPath, bool allowFallbackDiscovery = true)
    {
        if (!string.IsNullOrWhiteSpace(preferredPath) && File.Exists(preferredPath))
        {
            return preferredPath;
        }

        if (!allowFallbackDiscovery)
        {
            return preferredPath ?? string.Empty;
        }

        var envOverride = Environment.GetEnvironmentVariable("AUTOCAD_ACCORECONSOLE_PATH");
        if (!string.IsNullOrWhiteSpace(envOverride) && File.Exists(envOverride))
        {
            return envOverride;
        }

        var searchRoots = new[]
        {
            @"E:\CAD2024\Autodesk",
            @"D:\CAD2024\Autodesk",
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "Autodesk"),
            @"D:\Program Files\Autodesk",
            @"E:\Program Files\Autodesk"
        };

        foreach (var root in searchRoots)
        {
            try
            {
                if (!Directory.Exists(root)) continue;
                var matches = Directory.GetDirectories(root, "AutoCAD*")
                    .OrderByDescending(d => d, StringComparer.OrdinalIgnoreCase);
                foreach (var dir in matches)
                {
                    var candidate = Path.Combine(dir, "accoreconsole.exe");
                    if (File.Exists(candidate))
                    {
                        return candidate;
                    }
                }
            }
            catch
            {
            }
        }

        return preferredPath ?? string.Empty;
    }

    public static AutoCad2DExportResult EmitOfflineDegradedBundle(
        DesignReleaseRecord release,
        FiveDomainStateRecord state,
        string outputDirectory,
        AutoCad2DExportOptions? options,
        string degradationReason)
    {
        var sw = Stopwatch.StartNew();
        var mapping = AutoCad2DMappingLoader.Load();
        var opts = (options ?? new AutoCad2DExportOptions()).Clone();
        var plan = BuildExportPlan(release, state, opts, mapping);
        var fullOutDir = AppPaths.RequireWorkPath(Path.GetFullPath(outputDirectory));
        Directory.CreateDirectory(fullOutDir);
        EmitScripts(plan, fullOutDir, opts, mapping, writeToDisk: true);
        sw.Stop();

        var auditJsonPath = Path.Combine(fullOutDir, "drawing_2d_audit_report.json");
        var auditMdPath = Path.Combine(fullOutDir, "drawing_2d_audit_report.md");
        var warnings = new List<string>(plan.Warnings)
        {
            $"已启用无 AutoCAD 环境自动降级：{degradationReason}（离线 AutoLISP/.scr 脚本与 14 张图物理明细质量表已预生成至 {fullOutDir}，待环境就绪后可一键补打出图）。"
        };

        var degradedResult = new AutoCad2DExportResult
        {
            Succeeded = false,
            IsDegradedSkip = true,
            Message = $"未执行本机 AutoCAD 实机出图（{degradationReason}）；已自动降级预生成离线 AutoLISP 脚本与物理质量核算表，保留研究归档记录。",
            OutputDirectory = fullOutDir,
            AuditReportJsonPath = auditJsonPath,
            AuditReportMarkdownPath = auditMdPath,
            ElapsedMs = sw.ElapsedMilliseconds,
            Plan = plan,
            Errors = [],
            Warnings = warnings
        };

        WriteAuditReports(degradedResult, mapping);
        return degradedResult;
    }

    public static Task<AutoCad2DExportResult> ExportFromReleaseManifestAsync(
        string manifestJsonPath,
        string? outputDirectory = null,
        AutoCad2DExportOptions? optionsOverride = null,
        CancellationToken ct = default,
        Action<string>? onProgress = null)
    {
        var manifest = LoadReleaseManifest(manifestJsonPath);
        var effectiveOptions = MergeOptions(manifest.Drawing2DOptions, optionsOverride);
        var targetOutDir = !string.IsNullOrWhiteSpace(outputDirectory)
            ? outputDirectory
            : Path.Combine(Path.GetDirectoryName(Path.GetFullPath(manifestJsonPath)) ?? AppPaths.ReportsDirectory, "2D生产图纸");

        return ExportFromStateAsync(
            manifest.Release ?? new DesignReleaseRecord(),
            manifest.VehicleState ?? FiveDomainStateRecord.CreateBaseline(),
            targetOutDir,
            effectiveOptions,
            ct,
            onProgress);
    }

    public static async Task<AutoCad2DExportResult> ExportFromStateAsync(
        DesignReleaseRecord release,
        FiveDomainStateRecord state,
        string outputDirectory,
        AutoCad2DExportOptions? options = null,
        CancellationToken ct = default,
        Action<string>? onProgress = null)
    {
        ArgumentNullException.ThrowIfNull(release);
        ArgumentNullException.ThrowIfNull(state);
        if (string.IsNullOrWhiteSpace(outputDirectory))
        {
            throw new ArgumentException("Output directory must be provided.", nameof(outputDirectory));
        }

        var sw = Stopwatch.StartNew();
        var mapping = AutoCad2DMappingLoader.Load();
        var opts = (options ?? new AutoCad2DExportOptions()).Clone();
        var plan = BuildExportPlan(release, state, opts, mapping);

        var errors = new List<string>();
        var warnings = new List<string>(plan.Warnings);

        var fullOutDir = AppPaths.RequireWorkPath(Path.GetFullPath(outputDirectory));
        var dwgOutDir = Path.Combine(fullOutDir, "dwg");
        var pdfOutDir = Path.Combine(fullOutDir, "pdf");
        var logsOutDir = Path.Combine(fullOutDir, "logs");
        Directory.CreateDirectory(fullOutDir);
        Directory.CreateDirectory(dwgOutDir);
        Directory.CreateDirectory(pdfOutDir);
        Directory.CreateDirectory(logsOutDir);

        var sourceDir = !string.IsNullOrWhiteSpace(opts.SourceDwgDirectory)
            ? opts.SourceDwgDirectory
            : mapping.MasterTemplates.DefaultSourceDirectory;
        var trussMasterPath = Path.Combine(sourceDir, mapping.MasterTemplates.TrussMasterFileName);
        var portalMasterPath = Path.Combine(sourceDir, mapping.MasterTemplates.PortalMasterFileName);
        var accorePath = !string.IsNullOrWhiteSpace(opts.AcCoreConsolePath)
            ? opts.AcCoreConsolePath!
            : ResolveAcCoreConsolePath(mapping.MasterTemplates.AcCoreConsoleDefaultPath, allowFallbackDiscovery: true);

        if (!File.Exists(trussMasterPath))
            errors.Add($"Master truss DWG not found: {trussMasterPath}");
        if (!File.Exists(portalMasterPath))
            errors.Add($"Master portal DWG not found: {portalMasterPath}");
        if (!File.Exists(accorePath))
            errors.Add($"AutoCAD accoreconsole.exe not found: {accorePath}");

        var auditJsonPath = Path.Combine(fullOutDir, "drawing_2d_audit_report.json");
        var auditMdPath = Path.Combine(fullOutDir, "drawing_2d_audit_report.md");

        if (errors.Count > 0)
        {
            sw.Stop();
            var failedResult = new AutoCad2DExportResult
            {
                Succeeded = false,
                Message = string.Join("; ", errors),
                OutputDirectory = fullOutDir,
                AuditReportJsonPath = auditJsonPath,
                AuditReportMarkdownPath = auditMdPath,
                ElapsedMs = sw.ElapsedMilliseconds,
                Plan = plan,
                Errors = errors,
                Warnings = warnings
            };
            WriteAuditReports(failedResult, mapping);
            return failedResult;
        }

        onProgress?.Invoke($"[Progress] 正在克隆只读母版 DWG 并生成纯 AutoLISP 批处理脚本（图号前缀 {plan.DocPrefix}，共 {plan.Operations.Count} 项图元同步）...");

        // 1. Compute SHA-256 of master DWGs BEFORE cloning (never modify originals!)
        var trussShaBefore = ComputeSha256(trussMasterPath);
        var portalShaBefore = ComputeSha256(portalMasterPath);

        // 2. Clone master DWGs into isolated <outputDir>/dwg/
        var safePrefix = SanitizeFileName(plan.DocPrefix);
        var clonedTrussPath = Path.Combine(dwgOutDir, $"{safePrefix}_总图及桁架.dwg");
        var clonedPortalPath = Path.Combine(dwgOutDir, $"{safePrefix}_门架图.dwg");
        File.Copy(trussMasterPath, clonedTrussPath, overwrite: true);
        File.Copy(portalMasterPath, clonedPortalPath, overwrite: true);

        // 3. Emit UTF-8 BOM .lsp & .scr files
        var scripts = EmitScripts(plan, fullOutDir, opts, mapping, writeToDisk: true);

        // 4. Delete any pre-existing target PDFs before invoking -PLOT (prevents overwrite prompt hangs)
        var expectedSheetIds = mapping.Sheets
            .OrderBy(s => s.PageIndex)
            .Where(s => opts.ExportAll14Sheets || s.Id is "S01" or "S10")
            .Select(s => s.Id)
            .ToList();

        foreach (var sheetId in expectedSheetIds)
        {
            var pdfPath = scripts.SheetPdfPaths[sheetId];
            if (File.Exists(pdfPath))
            {
                File.Delete(pdfPath);
            }
        }

        // 5. Execute accoreconsole.exe for cloned truss DWG and cloned portal DWG
        var trussLogPath = Path.Combine(logsOutDir, "truss_accore.log");
        var portalLogPath = Path.Combine(logsOutDir, "portal_accore.log");

        onProgress?.Invoke("[Progress] 正在后台启动 AutoCAD 2024 无头引擎导出《总图及桁架》（S01~S09 矢量 A3 图纸）...");
        var (trussExit, trussErr) = await RunAcCoreConsoleAsync(
            accorePath, clonedTrussPath, scripts.TrussScrPath, trussLogPath, opts.ProcessTimeoutSeconds, ct);
        if (!string.IsNullOrWhiteSpace(trussErr))
        {
            errors.Add($"Truss DWG accoreconsole error: {trussErr}");
        }

        onProgress?.Invoke("[Progress] 正在后台启动 AutoCAD 2024 无头引擎导出《门架图》（S10~S14 矢量 A3 图纸）...");
        var (portalExit, portalErr) = await RunAcCoreConsoleAsync(
            accorePath, clonedPortalPath, scripts.PortalScrPath, portalLogPath, opts.ProcessTimeoutSeconds, ct);
        if (!string.IsNullOrWhiteSpace(portalErr))
        {
            errors.Add($"Portal DWG accoreconsole error: {portalErr}");
        }

        // 6. Verify master DWGs remain 100% untouched (SHA-256 parity)
        var trussShaAfter = ComputeSha256(trussMasterPath);
        var portalShaAfter = ComputeSha256(portalMasterPath);
        if (!string.Equals(trussShaBefore, trussShaAfter, StringComparison.OrdinalIgnoreCase) ||
            !string.Equals(portalShaBefore, portalShaAfter, StringComparison.OrdinalIgnoreCase))
        {
            errors.Add("CRITICAL: Master DWG SHA-256 changed during export!");
        }

        // 7. Verify all expected single-page vector PDFs exist & are non-empty
        var generatedPdfs = new List<string>();
        foreach (var sheetId in expectedSheetIds)
        {
            var pdfPath = scripts.SheetPdfPaths[sheetId];
            if (File.Exists(pdfPath) && new FileInfo(pdfPath).Length > 1024)
            {
                generatedPdfs.Add(pdfPath);
            }
            else
            {
                errors.Add($"Expected vector PDF missing or too small for {sheetId}: {pdfPath}");
            }
        }

        // 8. Merge all single-page vector PDFs into a bookmarked 14-sheet binder PDF via Python + PyMuPDF (fitz)
        string? mergedBinderPath = null;
        if (opts.MergeSinglePdfBinder && generatedPdfs.Count == expectedSheetIds.Count && generatedPdfs.Count > 0)
        {
            onProgress?.Invoke($"[Progress] 正在合成全套 {generatedPdfs.Count} 页带中文书签的矢量 PDF 合订本...");
            var candidateBinder = Path.Combine(fullOutDir, $"{safePrefix}_全套{generatedPdfs.Count}张生产图合订本.pdf");
            if (File.Exists(candidateBinder))
            {
                File.Delete(candidateBinder);
            }

            var sheetTitles = expectedSheetIds
                .Select(id =>
                {
                    var sp = mapping.Sheets.First(s => string.Equals(s.Id, id, StringComparison.OrdinalIgnoreCase));
                    return ResolveSheetTocTitle(sp, plan.BridgeProjectName);
                })
                .ToList();

            var (mergedOk, mergeWarn) = await TryMergePdfsWithPyMuPdfAsync(
                opts.PythonExecutable,
                generatedPdfs,
                sheetTitles,
                candidateBinder,
                Path.Combine(fullOutDir, "scripts"),
                ct);

            if (mergedOk && File.Exists(candidateBinder) && new FileInfo(candidateBinder).Length > 1024)
            {
                mergedBinderPath = candidateBinder;
            }
            else if (!string.IsNullOrWhiteSpace(mergeWarn))
            {
                warnings.Add(mergeWarn);
            }
        }

        sw.Stop();
        var succeeded = errors.Count == 0 && trussExit == 0 && portalExit == 0 && generatedPdfs.Count == expectedSheetIds.Count;
        var summaryMsg = succeeded
            ? $"成功导出 {generatedPdfs.Count}/{expectedSheetIds.Count} 张 A3 矢量生产图（整车自重 {plan.VehicleSelfWeightRoundedKg} kg，耗时 {sw.Elapsed.TotalSeconds:F1} s）"
            : $"导出存在异常：{string.Join("；", errors)}";

        var result = new AutoCad2DExportResult
        {
            Succeeded = succeeded,
            Message = summaryMsg,
            OutputDirectory = fullOutDir,
            ClonedTrussDwgPath = clonedTrussPath,
            ClonedPortalDwgPath = clonedPortalPath,
            TrussMasterSha256Before = trussShaBefore,
            TrussMasterSha256After = trussShaAfter,
            PortalMasterSha256Before = portalShaBefore,
            PortalMasterSha256After = portalShaAfter,
            GeneratedSheetPdfPaths = generatedPdfs,
            MergedBinderPdfPath = mergedBinderPath,
            AuditReportJsonPath = auditJsonPath,
            AuditReportMarkdownPath = auditMdPath,
            TrussLogPath = trussLogPath,
            PortalLogPath = portalLogPath,
            TrussExitCode = trussExit,
            PortalExitCode = portalExit,
            ElapsedMs = sw.ElapsedMilliseconds,
            Plan = plan,
            Errors = errors,
            Warnings = warnings
        };

        WriteAuditReports(result, mapping);
        return result;
    }

    private static AutoCad2DExportOptions MergeOptions(AutoCad2DExportOptions? fromManifest, AutoCad2DExportOptions? overrideOpts)
    {
        if (overrideOpts is not null)
        {
            return overrideOpts.Clone();
        }

        return (fromManifest ?? new AutoCad2DExportOptions()).Clone();
    }

    private static string ResolveBridgeProjectBanner(string? rawBridgeName, string fallbackBanner)
    {
        if (string.IsNullOrWhiteSpace(rawBridgeName))
        {
            return fallbackBanner;
        }

        var trimmed = rawBridgeName.Trim();
        return trimmed.EndsWith("检查车", StringComparison.Ordinal)
            ? trimmed
            : trimmed + "检查车";
    }

    private static string GetRuleKind(List<JsonElement> rule) =>
        rule.Count > 0 && rule[0].ValueKind == JsonValueKind.String
            ? rule[0].GetString() ?? string.Empty
            : string.Empty;

    private static double GetRuleDouble(List<JsonElement> rule, int index, double fallback = 0.0) =>
        index < rule.Count && rule[index].ValueKind == JsonValueKind.Number
            ? rule[index].GetDouble()
            : fallback;

    private static string GetRuleString(List<JsonElement> rule, int index) =>
        index < rule.Count && rule[index].ValueKind == JsonValueKind.String
            ? rule[index].GetString() ?? string.Empty
            : string.Empty;

    private static double ComputeBomRowUnitMassKg(
        AutoCad2DBomRowSpec row,
        FiveDomainStateRecord state,
        IReadOnlyDictionary<string, EngineeringMaterialSpec> zoneMaterials,
        IReadOnlyDictionary<string, double> computedSheetTotals,
        decimal redTubeLen,
        double stiffW,
        double stiffH,
        double cornerSize)
    {
        var rule = row.GeometryRule;
        var kind = GetRuleKind(rule);
        var rho = zoneMaterials.TryGetValue(row.Zone, out var mat) ? mat.DensityKgPerM3 : 7850.0;

        switch (kind)
        {
            case "sq_tube":
            {
                var b = GetRuleDouble(rule, 1);
                var h = GetRuleDouble(rule, 2);
                var t = GetRuleDouble(rule, 3);
                var len = GetRuleDouble(rule, 4);

                switch (row.Domain)
                {
                    case "G1_UPPER":
                        b = (double)state.UpperB;
                        h = (double)state.UpperH;
                        t = (double)state.UpperT;
                        break;
                    case "G1_UPPER_WALL":
                        t = (double)state.UpperT;
                        break;
                    case "G1_RED_TUBE":
                        len = (double)redTubeLen;
                        break;
                    case "G2_LOWER":
                        b = (double)state.LowerB;
                        h = (double)state.LowerH;
                        t = (double)state.LowerT;
                        break;
                    case "G2C_COL70":
                        t = (double)state.Col70T;
                        break;
                    case "G3_WEB":
                        t = (double)state.WebT;
                        break;
                    case "G4_TOWER":
                        t = (double)state.TowerT;
                        break;
                    case "G7_GUARD":
                        var gb = (double)(state.GuardrailB > 0m ? state.GuardrailB : 30.0m);
                        b = gb;
                        h = gb;
                        t = (double)state.GuardrailT;
                        break;
                }

                var innerB = Math.Max(0.0, b - 2.0 * t);
                var innerH = Math.Max(0.0, h - 2.0 * t);
                var areaM2 = (b * h - innerB * innerH) * 1e-6;
                return areaM2 * (len / 1000.0) * rho;
            }

            case "plate":
            case "plate_checker":
            {
                var t = GetRuleDouble(rule, 1);
                var w = GetRuleDouble(rule, 2);
                var len = GetRuleDouble(rule, 3);
                var k = GetRuleDouble(rule, 4, 1.0);

                switch (row.Domain)
                {
                    case "G6_PLATE_MID":
                        t = (double)state.PlateMidT;
                        break;
                    case "G6_PLATE_INC":
                        t = (double)state.PlateIncT;
                        break;
                    case "G6_PLATE_KICK":
                        t = (double)state.EffectivePlateKickT;
                        break;
                    case "G6_PLATE_END":
                        t = state.IsAluminumDeck ? (double)state.PlateMidT : 4.0;
                        break;
                    case "G8_FLANGE":
                        t = (double)state.FlangeT;
                        break;
                    case "G5_STIFF_LINK":
                        if (!string.IsNullOrWhiteSpace(row.SpecTemplate) &&
                            row.SpecTemplate.Contains("{CornerSize}", StringComparison.Ordinal))
                        {
                            w = cornerSize;
                            len = cornerSize;
                        }
                        else
                        {
                            w = stiffW;
                            len = stiffH;
                        }
                        break;
                }

                return (t * w * len * 1e-9) * k * rho;
            }

            case "hbeam_sw":
            {
                // C4 SW-consistent H150x150 cross-section area: 2*150*tf + max(0, 150-2*tf)*tw
                var tw = string.Equals(row.Domain, "G5_PORTAL_HBEAM", StringComparison.Ordinal)
                    ? (double)state.PortalTw
                    : GetRuleDouble(rule, 3, 10.0);
                var tf = string.Equals(row.Domain, "G5_PORTAL_HBEAM", StringComparison.Ordinal)
                    ? (double)state.PortalTf
                    : GetRuleDouble(rule, 4, 7.0);
                var len = GetRuleDouble(rule, 5);
                var areaMm2 = 2.0 * 150.0 * tf + Math.Max(0.0, 150.0 - 2.0 * tf) * tw;
                return (areaMm2 * 1e-6) * (len / 1000.0) * rho;
            }

            case "channel12":
            {
                var len = GetRuleDouble(rule, 1);
                return 12.059 * (len / 1000.0) * (rho / 7850.0);
            }

            case "disk":
            {
                var outerD = GetRuleDouble(rule, 1);
                var innerD = GetRuleDouble(rule, 2);
                var t = GetRuleDouble(rule, 3);
                return (Math.PI / 4.0) * (outerD * outerD - innerD * innerD) * t * 1e-9 * rho;
            }

            case "fixed_scale":
            {
                var baseKg = GetRuleDouble(rule, 1);
                var baseRho = GetRuleDouble(rule, 2, 7850.0);
                return baseRho > 0 ? baseKg * (rho / baseRho) : baseKg;
            }

            case "fixed_hw":
                return GetRuleDouble(rule, 1, 0.0);

            case "subasm":
            {
                var refSheet = GetRuleString(rule, 1);
                return computedSheetTotals.TryGetValue(refSheet, out var refMass) ? refMass : 0.0;
            }

            default:
                return 0.0;
        }
    }

    private static (double TargetValue, bool IsChanged) ResolveParametricDimension(
        string paramKey,
        FiveDomainStateRecord state,
        decimal redTubeLen,
        decimal lowerRedTubeLen,
        bool isBaselinePortal,
        double stiffW,
        double stiffH,
        double cornerSize)
    {
        return paramKey switch
        {
            "UpperH" => ((double)state.UpperH, state.UpperH != 70m),
            "UpperB" => ((double)state.UpperB, state.UpperB != 70m),
            "LowerH" => ((double)state.LowerH, state.LowerH != 70m),
            "RedTubeLen" => ((double)redTubeLen, redTubeLen != 1280m),
            "LowerRedTubeLen" => ((double)lowerRedTubeLen, lowerRedTubeLen != 1280m),
            "PlateIncT" => ((double)state.PlateIncT, state.PlateIncT != 4.0m),
            "FlangeT" => ((double)state.FlangeT, state.FlangeT != 20.0m),
            "StiffH" => (stiffH, !isBaselinePortal),
            "StiffW" => (stiffW, !isBaselinePortal),
            "CornerSize" => (cornerSize, !isBaselinePortal),
            _ => (0.0, false)
        };
    }

    private static string? BuildConditionalTechNoteText(
        AutoCad2DConditionalTechNote note,
        FiveDomainStateRecord state,
        EngineeringMaterialSpec trussMat,
        EngineeringMaterialSpec portalMat,
        EngineeringMaterialSpec plateMat,
        bool fixTypos)
    {
        var trussAl = trussMat.IsAluminum;
        var plateAl = plateMat.IsAluminum;
        var dissimilarTrussPlate = trussAl != plateAl;
        var portalTw = FormatDim(state.PortalTw);
        var portalTf = FormatDim(state.PortalTf);

        switch (note.Kind)
        {
            case "truss_main_notes":
                // CRITICAL S03 layout constraint: strictly <= 7 wrapped lines (6 concise lines, each <= 41 chars)
                // so S03 335734 NEVER collides with left-overflow BOM row 36!
                return BuildCompactTrussNotes(trussAl, plateAl, isSymmetricS05: false, fixTypos: fixTypos);

            case "truss_main_notes_sym":
                return BuildCompactTrussNotes(trussAl, plateAl, isSymmetricS05: true, fixTypos: fixTypos);

            case "truss3_general_notes":
                // Tight 5-item layout merging "注：" with item 1 (paired with {\H0.78x;...}) so S07 335FD8 never collides with BOM row 20
                if (!trussAl && !plateAl)
                {
                    return
                        "注：1、本图尺寸均以mm计。\n" +
                        "2、未标注焊缝均为5mm，焊材采用E50/ER50-6，按GB 50661检验。\n" +
                        "3、花纹踏板及脚踢板断续焊，30×3方管接触处焊，余满焊；无气孔裂纹。\n" +
                        "4、外露管端封堵；钢构件喷砂Sa2.5级并涂装防腐面漆。\n" +
                        "5、共计1+1件。";
                }
                if (!trussAl && plateAl)
                {
                    return
                        "注：1、本图尺寸均以mm计。\n" +
                        "2、未标注焊缝5mm，钢桁架采用E50/ER50-6，按GB 50661检验。\n" +
                        "3、严禁钢铝熔焊：铝踏板/脚踢板改用A4-70不锈钢螺栓+绝缘防电偶垫片连接；余同材满焊。\n" +
                        "4、外露管端封堵；钢铝接触面按JT/T 1430 5.3.3.1设绝缘垫片隔离。\n" +
                        "5、共计1+1件。";
                }
                if (trussAl && plateAl)
                {
                    return
                        "注：1、本图尺寸均以mm计。\n" +
                        "2、铝桁架未注焊缝5mm，TIG/MIG焊（ER4043/ER5356），按GB/T 19869.2及100%PT探伤。\n" +
                        "3、铝踏板与铝桁架同材断续焊；严禁与钢门架异材熔焊，接缝按JT/T 1430 5.3.3.1设绝缘垫片+A4-70螺栓。\n" +
                        "4、外露管端封堵；铝合金表面氧化/防腐处理。\n" +
                        "5、共计1+1件。";
                }
                // Aluminum truss + non-aluminum plate
                return
                    "注：1、本图尺寸均以mm计。\n" +
                    "2、铝桁架未注焊缝5mm，TIG/MIG焊（ER4043/ER5356），按GB/T 19869.2及100%PT探伤。\n" +
                    "3、严禁异材熔焊：花纹板改用A4-70不锈钢螺栓+绝缘防电偶垫片连接；余同材满焊。\n" +
                    "4、外露管端封堵；钢铝接触面按JT/T 1430 5.3.3.1设绝缘垫片隔离。\n" +
                    "5、共计1+1件。";

            case "truss3_plate_weld_note":
                if (dissimilarTrussPlate)
                {
                    return "4.严禁钢铝异材焊接！花纹板与底部支撑管须改用A4-70不锈钢螺栓+绝缘防电偶垫片机械连接，间距≤300mm，贴合严实。";
                }
                if (trussAl && plateAl)
                {
                    return "4.铝花纹板与底部铝支撑管采用TIG/MIG间断焊接（焊缝50mm、间距300mm），焊前需与管材贴实。";
                }
                return "4.花纹板与底部支撑管采用间断焊接（焊缝50mm、间距300mm），焊前需与管材贴实。";

            case "truss3_typo_note1":
                return fixTypos
                    ? "1.件4，5，12，17和件10两端两面开50°单面坡口焊接，其中两面焊接高度2mm，另两面焊接高度5mm。"
                    : null;

            case "truss3_typo_note2":
                return fixTypos
                    ? "2.件13焊接处方管一端两面开50°单面坡口焊接，其中两面焊接高度2mm，另两面焊接高度5mm。"
                    : null;

            case "flap_door_notes":
            {
                var line1 = fixTypos ? "1.本图尺寸均以毫米计；" : "1.本图尺寸均已毫米计；";
                if (dissimilarTrussPlate)
                {
                    return $"{line1}\n2.严禁钢铝熔焊！花纹板与框架采用A4-70不锈钢螺栓+绝缘防电偶垫片机械连接；同材未注焊缝为5mm角焊缝，锐角倒钝防伤人。";
                }
                if (trussAl && plateAl)
                {
                    return $"{line1}\n2.图中未示意焊缝均为5mm角焊缝（TIG/MIG ER4043/ER5356，100%PT），所有锐角部位均需倒钝防伤人。";
                }
                return $"{line1}\n2.图中未示意焊缝均为5mm角焊缝（E50/ER50-6焊材），锐角倒钝防伤人；钢件抛丸Sa2.5级防腐。";
            }

            case "access_tread_notes":
                if (dissimilarTrussPlate)
                {
                    return
                        "技术要求\n" +
                        "1.严禁钢铝熔焊！花纹板与方管框架采用A4-70不锈钢螺栓+绝缘防电偶垫片机械连接；同材框架未注焊缝为4mm连续角焊缝；\n" +
                        "2.焊接牢固可靠、成型良好，外露方管口均需封堵，钢铝贴合面按JT/T 1430 5.3.3.1设绝缘隔离；\n" +
                        "3.不锈钢合页与踏板之间采用A4-70不锈钢螺钉、绝缘垫片及双螺母连接。";
                }
                if (trussAl && plateAl)
                {
                    return
                        "技术要求\n" +
                        "1.除铝花纹板交错断续焊外，其余未注焊缝均为4mm连续角焊缝（TIG/MIG ER4043/ER5356，100%PT）；\n" +
                        "2.焊接牢固可靠、焊缝均匀、成型良好（露在外面的方管口均需封堵）；\n" +
                        "3.不锈钢合页与铝踏板之间加绝缘防电偶垫片，采用A4-70不锈钢螺钉及双螺母连接。";
                }
                return
                    "技术要求\n" +
                    "1.除花纹板采用交错断续焊外，其余未注焊缝均为4mm连续角焊缝（E50/ER50-6焊材）；\n" +
                    "2.焊接牢固可靠、焊缝均匀、成型良好（外露方管口均需封堵），钢件喷砂Sa2.5级防腐；\n" +
                    "3.不锈钢合页与踏板之间采用螺钉及双螺母连接。";

            case "portal_weld_notes":
            {
                var sb = new StringBuilder();
                sb.AppendLine("注释：");
                sb.AppendLine(" 1、本图尺寸均以mm计。");
                sb.AppendLine($" 2、型钢H150×150×{portalTw}×{portalTf}（{portalMat.Code}）对接位置按图纸要求开坡口，焊缝要求熔透。");
                sb.AppendLine(" 3、未注焊缝均为连续角焊缝，焊缝应美观、平整，不得有虚焊、漏焊、裂纹等缺陷。");
                sb.Append(" 4、支撑连接杆部件两端连接板与件12配作孔。");
                if (trussAl)
                {
                    sb.Append("\n 5、与铝合金桁架贴合连接处须加绝缘防电偶垫片并配A4-70不锈钢螺栓。");
                }
                return sb.ToString();
            }

            case "portal_coating_notes":
                if (!fixTypos)
                {
                    return null;
                }
                return
                    "说明\n" +
                    " 1、材料喷砂Sa2.5级处理，门架需热浸镀锌100um。制作时所有筋板、槽钢与H型钢焊接处及H型钢\n" +
                    " 对接端头处，必须除开焊缝留有R15mm以上通孔，满足热浸镀锌工艺要求。\n" +
                    " 2、涂装：热浸镀锌面除油除锌盐并打磨拉毛，先涂环氧合金漆，再涂连接漆TH128（40um），\n" +
                    " 面漆为氟碳面漆40um，颜色浅灰色RAL7035。";

            case "movable_portal_asm_notes":
                if (!fixTypos)
                {
                    return null;
                }
                return
                    "技术要求：\n" +
                    " 1、本图尺寸均以mm计；\n" +
                    " 2、底面导向轮组配装时要以桁架为基准配装，以减小装配误差。\n" +
                    " 4组底面导向轮安装时要打水平，确保4组轮子的顶面在一个平面上。";

            default:
                return null;
        }
    }

    private static string BuildCompactTrussNotes(bool trussAl, bool plateAl, bool isSymmetricS05, bool fixTypos)
    {
        var line1 = isSymmetricS05
            ? (fixTypos
                ? "注：1、尺寸均以mm计，未注加工公差m级；未注焊缝5mm，管端封堵。"
                : "注：1、本图尺寸均以mm计，未注焊缝5mm，外露管端封堵。")
            : "注：1、本图尺寸均以mm计，未注焊缝5mm，外露管端封堵。";

        const string line2 = "2、主弦杆50°坡口熔透焊，内衬50×50×5管错500mm，贴10×50×200加强板。";
        var line6 = isSymmetricS05 ? "6、共计2件，另一件对称制作。" : "6、共计1件。";

        if (!trussAl && !plateAl)
        {
            return string.Join("\n",
            [
                line1,
                line2,
                "3、花纹板断续焊，30×3管接触处焊，余满焊；无气孔裂纹。",
                "4、采用E50/ER50-6焊材，焊缝按GB 50661检验。",
                "5、钢结构喷砂Sa2.5级，涂装防腐面漆。",
                line6
            ]);
        }

        if (trussAl && plateAl)
        {
            return string.Join("\n",
            [
                line1,
                line2,
                "3、花纹板断续焊，30×3管接触处焊，余满焊；无气孔裂纹。",
                "4、铝材TIG/MIG焊（ER4043/ER5356），重要焊缝100%PT探伤。",
                "5、铝桁架与钢门架接触面加绝缘防电偶垫片，配A4-70不锈钢螺栓。",
                line6
            ]);
        }

        if (!trussAl && plateAl)
        {
            return string.Join("\n",
            [
                line1,
                line2,
                "3、严禁钢铝熔焊！花纹板改用A4-70不锈钢螺栓+绝缘防电偶垫片机械连接。",
                "4、钢桁架用E50/ER50-6焊材（30×3管接触处焊，余满焊，无气孔裂纹）。",
                "5、钢构件喷砂Sa2.5级防腐；钢铝贴合面按JT/T 1430 5.3.3.1绝缘隔离。",
                line6
            ]);
        }

        // Aluminum truss + non-aluminum plate
        return string.Join("\n",
        [
            line1,
            line2,
            "3、严禁异材熔焊！花纹板改用A4-70不锈钢螺栓+绝缘防电偶垫片机械连接。",
            "4、铝桁架用TIG/MIG焊（ER4043/ER5356），100%PT探伤。",
            "5、铝桁架与钢件贴合面按JT/T 1430 5.3.3.1设绝缘防电偶垫片隔离。",
            line6
        ]);
    }

    private static AutoCad2DEntityOperation CreateTextOrMTextOp(
        string dwgKey,
        string sheetId,
        string handle,
        string entityType,
        string? formatWrapper,
        string plainValue,
        string category,
        string note)
    {
        var isMText = string.Equals(entityType, "MTEXT", StringComparison.OrdinalIgnoreCase);
        var formatted = isMText
            ? FormatMTextValue(plainValue, formatWrapper)
            : ApplyPlainWrapper(plainValue, formatWrapper);

        return new AutoCad2DEntityOperation(
            DwgKey: dwgKey,
            SheetId: sheetId,
            Handle: handle,
            Kind: isMText ? AutoCad2DEntityOperationKind.SetMText : AutoCad2DEntityOperationKind.SetText,
            Category: category,
            FormattedValue: formatted,
            PlainValue: plainValue,
            Note: note);
    }

    private static string FormatMTextValue(string plainText, string? formatWrapper)
    {
        var mtextBody = plainText
            .Replace("\r\n", "\\P", StringComparison.Ordinal)
            .Replace("\n", "\\P", StringComparison.Ordinal)
            .Replace("\r", "\\P", StringComparison.Ordinal);

        if (string.IsNullOrWhiteSpace(formatWrapper) || string.Equals(formatWrapper, "{value}", StringComparison.Ordinal))
        {
            return mtextBody;
        }

        return formatWrapper.Replace("{value}", mtextBody, StringComparison.Ordinal);
    }

    private static string ApplyPlainWrapper(string plainText, string? formatWrapper)
    {
        if (string.IsNullOrWhiteSpace(formatWrapper) || string.Equals(formatWrapper, "{value}", StringComparison.Ordinal))
        {
            return plainText;
        }

        return formatWrapper.Replace("{value}", plainText, StringComparison.Ordinal);
    }

    private static string ExpandTemplate(string template, IReadOnlyDictionary<string, string> values)
    {
        var result = template;
        foreach (var (key, val) in values)
        {
            result = result.Replace("{" + key + "}", val, StringComparison.Ordinal);
        }

        return result;
    }

    private static string FormatDim(decimal value) =>
        value.ToString("0.##", CultureInfo.InvariantCulture);

    private static string FormatDim(double value) =>
        Math.Round(value, 2, MidpointRounding.AwayFromZero).ToString("0.##", CultureInfo.InvariantCulture);

    private static string FormatRowWeight(double kg)
    {
        if (kg <= 0.0001)
        {
            return "0";
        }

        if (kg < 10.0)
        {
            return Math.Round(kg, 2, MidpointRounding.AwayFromZero).ToString("0.##", CultureInfo.InvariantCulture);
        }

        return Math.Round(kg, 1, MidpointRounding.AwayFromZero).ToString("0.#", CultureInfo.InvariantCulture);
    }

    private static string FormatSheetTotalWeight(double kg)
    {
        var rounded = Math.Round(kg, 1, MidpointRounding.AwayFromZero);
        return rounded.ToString("0.#", CultureInfo.InvariantCulture);
    }

    private static string BuildLispFileContent(string commandName, IReadOnlyList<AutoCad2DEntityOperation> operations)
    {
        var sb = new StringBuilder(16384);
        sb.Append(";;; Auto-generated by Bridge Inspection Vehicle Design | engineering_release: false\r\n");
        sb.Append(";;; Pure DXF entget/entmod/entupd/entdel/entmake ONLY - zero ActiveX/vla calls.\r\n\r\n");

        sb.Append("(defun jcc-set-text (hdl txt / e d)\r\n");
        sb.Append("  (setq e (handent hdl))\r\n");
        sb.Append("  (if e\r\n");
        sb.Append("    (progn\r\n");
        sb.Append("      (setq d (entget e))\r\n");
        sb.Append("      (setq d (subst (cons 1 txt) (assoc 1 d) d))\r\n");
        sb.Append("      (entmod d)\r\n");
        sb.Append("      (entupd e)\r\n");
        sb.Append("      T\r\n");
        sb.Append("    )\r\n");
        sb.Append("    (progn (princ (strcat \"\\n[WARN] Missing TEXT handle: \" hdl)) nil)\r\n");
        sb.Append("  )\r\n");
        sb.Append(")\r\n\r\n");

        sb.Append("(defun jcc-set-text-wf (hdl txt wf / e d)\r\n");
        sb.Append("  (setq e (handent hdl))\r\n");
        sb.Append("  (if e\r\n");
        sb.Append("    (progn\r\n");
        sb.Append("      (setq d (entget e))\r\n");
        sb.Append("      (setq d (subst (cons 1 txt) (assoc 1 d) d))\r\n");
        sb.Append("      (if (assoc 41 d)\r\n");
        sb.Append("        (setq d (subst (cons 41 wf) (assoc 41 d) d))\r\n");
        sb.Append("        (setq d (append d (list (cons 41 wf))))\r\n");
        sb.Append("      )\r\n");
        sb.Append("      (entmod d)\r\n");
        sb.Append("      (entupd e)\r\n");
        sb.Append("      T\r\n");
        sb.Append("    )\r\n");
        sb.Append("    (progn (princ (strcat \"\\n[WARN] Missing TEXT(wf) handle: \" hdl)) nil)\r\n");
        sb.Append("  )\r\n");
        sb.Append(")\r\n\r\n");

        sb.Append("(defun jcc-set-mtext (hdl txt / e d cleaned pos len chunk chunks)\r\n");
        sb.Append("  (setq e (handent hdl))\r\n");
        sb.Append("  (if e\r\n");
        sb.Append("    (progn\r\n");
        sb.Append("      (setq d (entget e))\r\n");
        sb.Append("      (setq cleaned nil)\r\n");
        sb.Append("      (foreach pair d\r\n");
        sb.Append("        (if (and (/= (car pair) 1) (/= (car pair) 3))\r\n");
        sb.Append("          (setq cleaned (cons pair cleaned))\r\n");
        sb.Append("        )\r\n");
        sb.Append("      )\r\n");
        sb.Append("      (setq cleaned (reverse cleaned))\r\n");
        sb.Append("      (setq pos 1 len (strlen txt) chunks nil)\r\n");
        sb.Append("      (while (> (- len pos -1) 200)\r\n");
        sb.Append("        (setq chunk (substr txt pos 200))\r\n");
        sb.Append("        (setq chunks (cons (cons 3 chunk) chunks))\r\n");
        sb.Append("        (setq pos (+ pos 200))\r\n");
        sb.Append("      )\r\n");
        sb.Append("      (setq chunks (cons (cons 1 (substr txt pos)) chunks))\r\n");
        sb.Append("      (setq d (append cleaned (reverse chunks)))\r\n");
        sb.Append("      (entmod d)\r\n");
        sb.Append("      (entupd e)\r\n");
        sb.Append("      T\r\n");
        sb.Append("    )\r\n");
        sb.Append("    (progn (princ (strcat \"\\n[WARN] Missing MTEXT handle: \" hdl)) nil)\r\n");
        sb.Append("  )\r\n");
        sb.Append(")\r\n\r\n");

        sb.Append("(defun jcc-set-attdef-tag-prompt (hdl tagVal promptVal / e d)\r\n");
        sb.Append("  (setq e (handent hdl))\r\n");
        sb.Append("  (if e\r\n");
        sb.Append("    (progn\r\n");
        sb.Append("      (setq d (entget e))\r\n");
        sb.Append("      (if (assoc 2 d) (setq d (subst (cons 2 tagVal) (assoc 2 d) d)))\r\n");
        sb.Append("      (if (assoc 3 d) (setq d (subst (cons 3 promptVal) (assoc 3 d) d)))\r\n");
        sb.Append("      (entmod d)\r\n");
        sb.Append("      (entupd e)\r\n");
        sb.Append("      T\r\n");
        sb.Append("    )\r\n");
        sb.Append("    (progn (princ (strcat \"\\n[WARN] Missing ATTDEF handle: \" hdl)) nil)\r\n");
        sb.Append("  )\r\n");
        sb.Append(")\r\n\r\n");

        sb.Append("(defun jcc-set-dim-override (hdl txt / e d)\r\n");
        sb.Append("  (setq e (handent hdl))\r\n");
        sb.Append("  (if e\r\n");
        sb.Append("    (progn\r\n");
        sb.Append("      (setq d (entget e))\r\n");
        sb.Append("      (if (assoc 1 d)\r\n");
        sb.Append("        (setq d (subst (cons 1 txt) (assoc 1 d) d))\r\n");
        sb.Append("        (setq d (append d (list (cons 1 txt))))\r\n");
        sb.Append("      )\r\n");
        sb.Append("      (entmod d)\r\n");
        sb.Append("      (entupd e)\r\n");
        sb.Append("      T\r\n");
        sb.Append("    )\r\n");
        sb.Append("    (progn (princ (strcat \"\\n[WARN] Missing DIM handle: \" hdl)) nil)\r\n");
        sb.Append("  )\r\n");
        sb.Append(")\r\n\r\n");

        sb.Append("(defun jcc-del-entity (hdl / e)\r\n");
        sb.Append("  (setq e (handent hdl))\r\n");
        sb.Append("  (if e\r\n");
        sb.Append("    (progn (entdel e) T)\r\n");
        sb.Append("    (progn (princ (strcat \"\\n[WARN] Missing DEL handle: \" hdl)) nil)\r\n");
        sb.Append("  )\r\n");
        sb.Append(")\r\n\r\n");

        sb.Append("(defun jcc-make-text (layer style height wf h72 v73 x y txt / pt ent)\r\n");
        sb.Append("  (setq pt (list x y 0.0))\r\n");
        sb.Append("  (setq ent\r\n");
        sb.Append("    (entmake\r\n");
        sb.Append("      (list\r\n");
        sb.Append("        (cons 0 \"TEXT\")\r\n");
        sb.Append("        (cons 8 layer)\r\n");
        sb.Append("        (cons 7 style)\r\n");
        sb.Append("        (cons 40 height)\r\n");
        sb.Append("        (cons 41 wf)\r\n");
        sb.Append("        (cons 1 txt)\r\n");
        sb.Append("        (cons 10 pt)\r\n");
        sb.Append("        (cons 11 pt)\r\n");
        sb.Append("        (cons 72 h72)\r\n");
        sb.Append("        (cons 73 v73)\r\n");
        sb.Append("      )\r\n");
        sb.Append("    )\r\n");
        sb.Append("  )\r\n");
        sb.Append("  (if ent T (progn (princ (strcat \"\\n[WARN] entmake TEXT failed for: \" txt)) nil))\r\n");
        sb.Append(")\r\n\r\n");

        sb.Append($"(defun c:{commandName} ( / okCnt warnCnt)\r\n");
        sb.Append("  (setq okCnt 0 warnCnt 0)\r\n");

        foreach (var op in operations)
        {
            var callExpr = op.Kind switch
            {
                AutoCad2DEntityOperationKind.SetText =>
                    $"(jcc-set-text \"{EscapeLispString(op.Handle)}\" \"{EscapeLispString(op.FormattedValue)}\")",
                AutoCad2DEntityOperationKind.SetTextWithWidthFactor =>
                    $"(jcc-set-text-wf \"{EscapeLispString(op.Handle)}\" \"{EscapeLispString(op.FormattedValue)}\" {(op.WidthFactor41 ?? 0.6).ToString("0.###", CultureInfo.InvariantCulture)})",
                AutoCad2DEntityOperationKind.SetMText =>
                    $"(jcc-set-mtext \"{EscapeLispString(op.Handle)}\" \"{EscapeLispString(op.FormattedValue)}\")",
                AutoCad2DEntityOperationKind.SetAttDefTagPrompt =>
                    $"(jcc-set-attdef-tag-prompt \"{EscapeLispString(op.Handle)}\" \"{EscapeLispString(op.FormattedValue)}\" \"{EscapeLispString(op.SecondaryValue ?? op.PlainValue)}\")",
                AutoCad2DEntityOperationKind.SetDimensionOverride =>
                    $"(jcc-set-dim-override \"{EscapeLispString(op.Handle)}\" \"{EscapeLispString(op.FormattedValue)}\")",
                AutoCad2DEntityOperationKind.DeleteEntity =>
                    $"(jcc-del-entity \"{EscapeLispString(op.Handle)}\")",
                AutoCad2DEntityOperationKind.CreateText when op.CreateTextPayload is { } p =>
                    $"(jcc-make-text \"{EscapeLispString(p.Layer)}\" \"{EscapeLispString(p.Style)}\" {p.Height.ToString("0.###", CultureInfo.InvariantCulture)} {p.WidthFactor.ToString("0.###", CultureInfo.InvariantCulture)} {p.HAlign72} {p.VAlign73} {p.X.ToString("0.###", CultureInfo.InvariantCulture)} {p.Y.ToString("0.###", CultureInfo.InvariantCulture)} \"{EscapeLispString(op.FormattedValue)}\")",
                _ => null
            };

            if (callExpr is not null)
            {
                sb.Append($"  (if {callExpr} (setq okCnt (1+ okCnt)) (setq warnCnt (1+ warnCnt)))\r\n");
            }
        }

        sb.Append($"  (princ (strcat \"\\n[JCC-2D] {commandName} finished: \" (itoa okCnt) \" ok, \" (itoa warnCnt) \" warnings.\\n\"))\r\n");
        sb.Append("  (princ)\r\n");
        sb.Append(")\r\n");
        return sb.ToString();
    }

    private static string BuildScrFileContent(
        string scriptsDir,
        string lspPath,
        string commandName,
        IReadOnlyList<AutoCad2DSheetSpec> sheetsToPlot,
        IReadOnlyDictionary<string, string> sheetPdfPaths)
    {
        var scriptsDirFwd = EscapeLispString(scriptsDir.Replace('\\', '/'));
        var lspPathFwd = EscapeLispString(lspPath.Replace('\\', '/'));

        var sb = new StringBuilder(4096);
        // Temporary TRUSTEDPATHS append & restore around (load ...) so SECURELOAD=1 never blocks
        sb.Append("(setq _jcc_old_tp (getvar \"TRUSTEDPATHS\"))\r\n");
        sb.Append($"(setvar \"TRUSTEDPATHS\" (if (> (strlen _jcc_old_tp) 0) (strcat _jcc_old_tp \";{scriptsDirFwd}\") \"{scriptsDirFwd}\"))\r\n");
        sb.Append($"(load \"{lspPathFwd}\")\r\n");
        sb.Append("(setvar \"TRUSTEDPATHS\" _jcc_old_tp)\r\n");
        sb.Append($"{commandName}\r\n");
        sb.Append("_REGEN\r\n");
        sb.Append("(setvar \"TILEMODE\" 1)\r\n");
        sb.Append("(setvar \"BACKGROUNDPLOT\" 0)\r\n");

        foreach (var sheet in sheetsToPlot)
        {
            if (sheet.PlotWindow.Length < 4 || !sheetPdfPaths.TryGetValue(sheet.Id, out var pdfPath))
            {
                continue;
            }

            var x1 = sheet.PlotWindow[0].ToString("0.###", CultureInfo.InvariantCulture);
            var y1 = sheet.PlotWindow[1].ToString("0.###", CultureInfo.InvariantCulture);
            var x2 = sheet.PlotWindow[2].ToString("0.###", CultureInfo.InvariantCulture);
            var y2 = sheet.PlotWindow[3].ToString("0.###", CultureInfo.InvariantCulture);
            var pdfFwd = pdfPath.Replace('\\', '/');
            var paperSize = string.IsNullOrWhiteSpace(sheet.PaperSize)
                ? "ISO full bleed A3 (420.00 x 297.00 毫米)"
                : sheet.PaperSize;
            var plotStyle = string.IsNullOrWhiteSpace(sheet.PlotStyle)
                ? "monochrome.ctb"
                : sheet.PlotStyle;

            sb.Append("_.-PLOT\r\n");
            sb.Append("Y\r\n");
            sb.Append("\r\n");
            sb.Append("DWG To PDF.pc3\r\n");
            sb.Append($"{paperSize}\r\n");
            sb.Append("M\r\n");
            sb.Append("L\r\n");
            sb.Append("N\r\n");
            sb.Append("W\r\n");
            sb.Append($"{x1},{y1}\r\n");
            sb.Append($"{x2},{y2}\r\n");
            sb.Append("F\r\n");
            sb.Append("C\r\n");
            sb.Append("Y\r\n");
            sb.Append($"{plotStyle}\r\n");
            sb.Append("Y\r\n");
            sb.Append("A\r\n");
            sb.Append($"\"{pdfFwd}\"\r\n");
            sb.Append("N\r\n");
            sb.Append("Y\r\n");
        }

        sb.Append("_QSAVE\r\n");
        sb.Append("_QUIT\r\n");
        return sb.ToString();
    }

    private static string EscapeLispString(string s)
    {
        return s
            .Replace("\\", "\\\\", StringComparison.Ordinal)
            .Replace("\"", "\\\"", StringComparison.Ordinal)
            .Replace("\r\n", "\\P", StringComparison.Ordinal)
            .Replace("\n", "\\P", StringComparison.Ordinal)
            .Replace("\r", "\\P", StringComparison.Ordinal);
    }

    private static async Task<(int ExitCode, string? ErrorMessage)> RunAcCoreConsoleAsync(
        string accorePath,
        string clonedDwgPath,
        string scrPath,
        string logPath,
        int timeoutSeconds,
        CancellationToken ct)
    {
        var psi = new ProcessStartInfo
        {
            FileName = accorePath,
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.Unicode, // AutoCAD accoreconsole.exe outputs UTF-16LE
            StandardErrorEncoding = Encoding.Unicode,
            WorkingDirectory = Path.GetDirectoryName(clonedDwgPath) ?? Environment.CurrentDirectory
        };
        psi.ArgumentList.Add("/i");
        psi.ArgumentList.Add(clonedDwgPath);
        psi.ArgumentList.Add("/s");
        psi.ArgumentList.Add(scrPath);
        psi.ArgumentList.Add("/l");
        psi.ArgumentList.Add("zh-CN");

        using var proc = new Process { StartInfo = psi };
        var stdout = new StringBuilder();
        var stderr = new StringBuilder();
        proc.OutputDataReceived += (_, e) => { if (e.Data is not null) lock (stdout) stdout.AppendLine(e.Data); };
        proc.ErrorDataReceived += (_, e) => { if (e.Data is not null) lock (stderr) stderr.AppendLine(e.Data); };

        proc.Start();
        proc.BeginOutputReadLine();
        proc.BeginErrorReadLine();

        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeoutCts.CancelAfter(TimeSpan.FromSeconds(Math.Max(30, timeoutSeconds)));

        string? error = null;
        var exitCode = -1;
        try
        {
            await proc.WaitForExitAsync(timeoutCts.Token);
            exitCode = proc.ExitCode;
            if (exitCode != 0)
            {
                error = $"accoreconsole exited with code {exitCode}";
            }
        }
        catch (OperationCanceledException)
        {
            try
            {
                if (!proc.HasExited)
                {
                    proc.Kill(entireProcessTree: true);
                }
            }
            catch
            {
            }

            error = ct.IsCancellationRequested
                ? "Cancelled by caller."
                : $"Timed out after {timeoutSeconds}s.";
        }

        var logContent = new StringBuilder();
        logContent.AppendLine($"=== accoreconsole.exe /i \"{clonedDwgPath}\" /s \"{scrPath}\" /l zh-CN ===");
        logContent.AppendLine($"ExitCode: {exitCode}");
        if (!string.IsNullOrWhiteSpace(error))
        {
            logContent.AppendLine($"Error: {error}");
        }
        logContent.AppendLine("--- STDOUT ---");
        lock (stdout) logContent.Append(stdout);
        lock (stderr)
        {
            if (stderr.Length > 0)
            {
                logContent.AppendLine("--- STDERR ---");
                logContent.Append(stderr);
            }
        }

        File.WriteAllText(logPath, logContent.ToString(), Utf8NoBom);
        return (exitCode, error);
    }

    private static async Task<(bool Succeeded, string? Warning)> TryMergePdfsWithPyMuPdfAsync(
        string pythonExe,
        IReadOnlyList<string> inputPdfPaths,
        IReadOnlyList<string> titles,
        string outputBinderPath,
        string scriptsDir,
        CancellationToken ct)
    {
        Directory.CreateDirectory(scriptsDir);
        var manifestPath = Path.Combine(scriptsDir, "merge_pdf_manifest.json");
        var pyPath = Path.Combine(scriptsDir, "merge_14_pdfs.py");

        var mergeSpec = new
        {
            output = outputBinderPath,
            items = inputPdfPaths.Zip(titles, (p, t) => new { path = p, title = t }).ToArray()
        };
        File.WriteAllText(manifestPath, JsonSerializer.Serialize(mergeSpec, WriteJsonOptions), Utf8NoBom);

        const string pyScript = """
import json, sys
import fitz

manifest_path = sys.argv[1]
with open(manifest_path, "r", encoding="utf-8") as f:
    spec = json.load(f)

out_doc = fitz.open()
toc = []
page_cursor = 1
for item in spec["items"]:
    src = fitz.open(item["path"])
    out_doc.insert_pdf(src)
    toc.append([1, item["title"], page_cursor])
    page_cursor += len(src)
    src.close()

out_doc.set_toc(toc)
out_doc.save(spec["output"], garbage=3, deflate=True)
out_doc.close()
print(f"MERGED_OK:{page_cursor - 1}")
""";
        File.WriteAllText(pyPath, pyScript, Utf8NoBom);

        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = string.IsNullOrWhiteSpace(pythonExe) ? "python" : pythonExe,
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            psi.ArgumentList.Add(pyPath);
            psi.ArgumentList.Add(manifestPath);

            using var proc = new Process { StartInfo = psi };
            proc.Start();
            var stdOutTask = proc.StandardOutput.ReadToEndAsync(ct);
            var stdErrTask = proc.StandardError.ReadToEndAsync(ct);
            using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
            timeoutCts.CancelAfter(TimeSpan.FromSeconds(60));
            await proc.WaitForExitAsync(timeoutCts.Token);
            var stdOut = await stdOutTask;
            var stdErr = await stdErrTask;

            if (proc.ExitCode == 0 && stdOut.Contains("MERGED_OK:", StringComparison.Ordinal))
            {
                return (true, null);
            }

            return (false, $"PDF 合订本合并未完成（单页 14 张 PDF 均已正常导出）：python exit={proc.ExitCode}, stderr={stdErr.Trim()}");
        }
        catch (Exception ex)
        {
            return (false, $"未检测到可用的 Python/PyMuPDF 环境，已保留全套单页矢量 PDF：{ex.Message}");
        }
    }

    private static void WriteAuditReports(AutoCad2DExportResult result, AutoCad2DMappingDocument mapping)
    {
        // Keep machine paths in the live result. Reports travel with the output folder.
        string? Artifact(string? value) => string.IsNullOrWhiteSpace(value) ? value
            : Path.GetRelativePath(result.OutputDirectory, value).Replace('\\', '/');
        var plan = result.Plan;
        var jsonPayload = new
        {
            schemaVersion = "2.1-task3-audit",
            engineering_release = false,
            generatedAt = DateTime.Now.ToString("O"),
            result.Succeeded,
            Message = ResearchScope.NeutralText(result.Message),
            OutputDirectory = ".",
            pathBase = "audit report directory",
            result.ElapsedMs,
            masterImmutability = new
            {
                result.MasterFilesUnchanged,
                result.TrussMasterSha256Before,
                result.TrussMasterSha256After,
                result.PortalMasterSha256Before,
                result.PortalMasterSha256After
            },
            dwgClones = new
            {
                ClonedTrussDwgPath = Artifact(result.ClonedTrussDwgPath),
                ClonedPortalDwgPath = Artifact(result.ClonedPortalDwgPath),
                result.TrussExitCode,
                result.PortalExitCode,
                TrussLogPath = Artifact(result.TrussLogPath),
                PortalLogPath = Artifact(result.PortalLogPath)
            },
            pdfs = new
            {
                sheetCount = result.GeneratedSheetPdfPaths.Count,
                sheets = result.GeneratedSheetPdfPaths.Select(p => new
                {
                    fileName = Path.GetFileName(p),
                    relativePath = Artifact(p),
                    sizeBytes = File.Exists(p) ? new FileInfo(p).Length : 0
                }),
                MergedBinderPdfPath = Artifact(result.MergedBinderPdfPath),
                mergedBinderSizeBytes = !string.IsNullOrEmpty(result.MergedBinderPdfPath) && File.Exists(result.MergedBinderPdfPath)
                    ? new FileInfo(result.MergedBinderPdfPath).Length
                    : 0
            },
            planSummary = plan is null ? null : new
            {
                plan.DocPrefix,
                plan.CompanyName,
                plan.BridgeProjectName,
                materials = new
                {
                    plan.TrussMaterialCode,
                    plan.PortalMaterialCode,
                    plan.GuardrailMaterialCode,
                    plan.PlateMaterialCode,
                    plan.IsAluminumTruss,
                    plan.IsAluminumPlate,
                    plan.IsDissimilarTrussPlate,
                    plan.RequiresGalvanicIsolation
                },
                linkedDimensions = new
                {
                    plan.RedTubeLenMm,
                    plan.LowerRedTubeLenMm,
                    plan.StiffWMm,
                    plan.StiffHMm,
                    plan.CornerSizeMm
                },
                massSummaryKg = new
                {
                    plan.StructuralOnlyMassKg,
                    plan.MovablePortalGuideWheelMassKg,
                    plan.ElectroMechanicalMassKg,
                    plan.VehicleSelfWeightKg,
                    plan.VehicleSelfWeightRoundedKg,
                    perSheet = plan.SheetMasses.Values.OrderBy(v => v.SheetId)
                },
                operationCounts = new
                {
                    total = plan.Operations.Count,
                    truss = plan.TrussOperations.Count,
                    portal = plan.PortalOperations.Count,
                    byCategory = plan.Operations
                        .GroupBy(o => o.Category)
                        .OrderBy(g => g.Key)
                        .ToDictionary(g => g.Key, g => g.Count())
                },
                bomRowCount = plan.BomRows.Count,
                sheetCatalog = mapping.Sheets.OrderBy(s => s.PageIndex).Select(s => new
                {
                    id = s.Id,
                    pageIndex = s.PageIndex,
                    displayName = ResolveSheetDisplayName(s, plan.BridgeProjectName),
                    tocTitle = ResolveSheetTocTitle(s, plan.BridgeProjectName),
                    pdfFileName = ResolveSheetPdfFileName(s, plan.BridgeProjectName)
                }),
                mappingSchemaVersion = mapping.SchemaVersion
            },
            Errors = result.Errors.Select(ResearchScope.NeutralText),
            Warnings = result.Warnings.Select(ResearchScope.NeutralText)
        };

        File.WriteAllText(result.AuditReportJsonPath, JsonSerializer.Serialize(jsonPayload, WriteJsonOptions), Utf8NoBom);
        File.WriteAllText(result.AuditReportMarkdownPath, ResearchScope.NeutralText(BuildAuditReportMarkdown(result)), Utf8NoBom);
    }

    public static string BuildAuditReportMarkdown(AutoCad2DExportResult result)
    {
        ArgumentNullException.ThrowIfNull(result);
        var plan = result.Plan;
        var md = new StringBuilder();
        md.AppendLine($"# AutoCAD 2024 2D 图纸批量导出审计报告（{plan?.DocPrefix ?? "JC4.2"}）");
        md.AppendLine();
        md.AppendLine(ResearchScope.Notice);
        var statusText = result.Succeeded
            ? "✅ 成功"
            : (result.IsDegradedSkip ? "ℹ️ 环境自动降级（已生成离线脚本）" : "❌ 失败");
        md.AppendLine($"- **导出状态**：{statusText} — {result.Message}");
        md.AppendLine("- 文件路径均以本报告所在目录为基准。");
        md.AppendLine($"- **原母版 DWG SHA-256 只读保护**：{(result.MasterFilesUnchanged ? "✅ 100% 未修改" : (result.IsDegradedSkip ? "ℹ️ 未调用实机（原图未触碰）" : "⚠️ 未校验或异常"))}");
        if (plan is not null)
        {
            md.AppendLine($"- **编制单位**：{plan.CompanyName}");
            md.AppendLine($"- **依托工程**：{plan.BridgeProjectName}");
            md.AppendLine($"- **分部位材质**：主桁架 `{plan.TrussMaterialCode}` · 门架 `{plan.PortalMaterialCode}` · 护栏 `{plan.GuardrailMaterialCode}` · 走道板 `{plan.PlateMaterialCode}`");
            md.AppendLine($"- **整车质量汇总**：结构主体 `{plan.StructuralOnlyMassKg:F1} kg` + 导向轮 `{plan.MovablePortalGuideWheelMassKg:F1} kg` + 机电驱动 `{plan.ElectroMechanicalMassKg:F1} kg` = 整车自重 **`{plan.VehicleSelfWeightRoundedKg} kg`**（精确 `{plan.VehicleSelfWeightKg:F1} kg`）");
            md.AppendLine();
            md.AppendLine("## 各图纸物理计算重量表");
            md.AppendLine("| 图号 | 图名 | 精确计算 (kg) | 图面标注 (kg) |");
            md.AppendLine("| :--- | :--- | ---: | ---: |");
            foreach (var sm in plan.SheetMasses.Values.OrderBy(v => v.SheetId))
            {
                md.AppendLine($"| `{sm.SheetId}` | {sm.Name} | {sm.RawTotalKg:F2} | {sm.DisplayText} |");
            }
            md.AppendLine();
            md.AppendLine($"## 图元更新统计（共 {plan.Operations.Count} 项：桁架 DWG {plan.TrussOperations.Count} 项 / 门架 DWG {plan.PortalOperations.Count} 项）");
            foreach (var g in plan.Operations.GroupBy(o => o.Category).OrderBy(g => g.Key))
            {
                md.AppendLine($"- `{g.Key}`：{g.Count()} 项");
            }
        }
        md.AppendLine();
        md.AppendLine($"## 矢量 PDF 交付清单（{result.GeneratedSheetPdfPaths.Count} 张）");
        foreach (var p in result.GeneratedSheetPdfPaths)
        {
            var sz = File.Exists(p) ? new FileInfo(p).Length : 0;
            md.AppendLine($"- `{Path.GetFileName(p)}` ({sz / 1024.0:F1} KB)");
        }
        if (!string.IsNullOrWhiteSpace(result.MergedBinderPdfPath))
        {
            var sz = File.Exists(result.MergedBinderPdfPath) ? new FileInfo(result.MergedBinderPdfPath).Length : 0;
            md.AppendLine($"- **合订本**：`{Path.GetFileName(result.MergedBinderPdfPath)}` ({sz / 1024.0:F1} KB)");
        }
        if (result.Warnings.Count > 0)
        {
            md.AppendLine();
            md.AppendLine("## 非阻塞提醒");
            foreach (var w in result.Warnings)
            {
                md.AppendLine($"- {w}");
            }
        }
        if (result.Errors.Count > 0)
        {
            md.AppendLine();
            md.AppendLine("## 错误信息");
            foreach (var e in result.Errors)
            {
                md.AppendLine($"- {e}");
            }
        }

        return md.ToString();
    }

    public static string ResolveSheetDisplayName(AutoCad2DSheetSpec sheet, string? bridgeProjectName)
    {
        ArgumentNullException.ThrowIfNull(sheet);
        if (string.Equals(sheet.Id, "S01", StringComparison.OrdinalIgnoreCase) &&
            !string.IsNullOrWhiteSpace(bridgeProjectName))
        {
            return $"总图（{bridgeProjectName.Trim()}）";
        }

        return sheet.Name;
    }

    public static string ResolveSheetPdfFileName(AutoCad2DSheetSpec sheet, string? bridgeProjectName)
    {
        ArgumentNullException.ThrowIfNull(sheet);
        if (string.Equals(sheet.Id, "S01", StringComparison.OrdinalIgnoreCase) &&
            !string.IsNullOrWhiteSpace(bridgeProjectName))
        {
            return $"S01_总图_{SanitizeFileName(bridgeProjectName)}.pdf";
        }

        return $"{sheet.Id}_{SanitizeFileName(sheet.Name)}.pdf";
    }

    public static string ResolveSheetTocTitle(AutoCad2DSheetSpec sheet, string? bridgeProjectName)
    {
        ArgumentNullException.ThrowIfNull(sheet);
        return $"{sheet.Id} {ResolveSheetDisplayName(sheet, bridgeProjectName)}";
    }

    private static string ComputeSha256(string filePath)
    {
        using var stream = File.OpenRead(filePath);
        var hash = SHA256.HashData(stream);
        return Convert.ToHexString(hash);
    }

    private static string SanitizeFileName(string name)
    {
        var invalid = Path.GetInvalidFileNameChars();
        var cleaned = string.Concat(name.Select(ch =>
            invalid.Contains(ch) || char.IsWhiteSpace(ch) ||
            ch is '/' or '\\' or ':' or '*' or '?' or '"' or '<' or '>' or '|' or '(' or ')' or '（' or '）'
                ? '_'
                : ch));
        while (cleaned.Contains("__", StringComparison.Ordinal))
        {
            cleaned = cleaned.Replace("__", "_", StringComparison.Ordinal);
        }

        return cleaned.Trim('_');
    }
}
