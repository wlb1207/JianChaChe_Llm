using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

public sealed class EngineeringMaterialSpec
{
    public string Code { get; set; } = "Q355B";
    public string DisplayName { get; set; } = "Q355B 低合金高强度结构钢";
    public string Family { get; set; } = "Steel";
    public string StandardRef { get; set; } = "GB/T 1591—2018";
    public double ElasticModulusMpa { get; set; } = 206000.0;
    public double PoissonRatio { get; set; } = 0.28;
    public double DensityKgPerM3 { get; set; } = 7850.0;
    public double YieldStrengthMpa { get; set; } = 355.0;
    public double TensileStrengthMpa { get; set; } = 470.0;
    public double WeldedHazStrengthMpa { get; set; } = 355.0;
    public double AllowableComboAMpa { get; set; } = 239.9;
    public double AllowableComboBMpa { get; set; } = 264.9;
    public double AllowableComboCMpa { get; set; } = 291.0;
    public double ConservativeComboAMpa { get; set; } = 231.1;
    public double ConservativeComboBMpa { get; set; } = 255.2;
    public double ConservativeComboCMpa { get; set; } = 280.3;
    public decimal MinWallMildMm { get; set; } = 2.5m;
    public decimal MinWallModerateMm { get; set; } = 4.0m;
    public decimal MinWallSevereMm { get; set; } = 6.0m;
    public decimal MinWalkwayPlateMm { get; set; } = 3.5m;
    public string FatigueCurveFamily { get; set; } = "SteelQ355";
    public string SolidWorksMaterialName { get; set; } = "Q355B";
    public bool IsWeldable { get; set; } = true;
    public bool IsCustomAiRetrieved { get; set; }
    [JsonPropertyName("custom_material_source")]
    public bool CustomMaterialSource { get; set; }
    [JsonPropertyName("native_sw_material_review_required")]
    public bool NativeSwMaterialReviewRequired { get; set; }
    public string SourceCitation { get; set; } = string.Empty;
    public List<string> AllowedZones { get; set; } = [];
    public string ProcessNote { get; set; } = string.Empty;
    public double UnitPriceRmbPerTonne { get; set; }
    public double FabricationMultiplier { get; set; }

    [JsonIgnore]
    public double EffectiveUnitPriceRmbPerTonne => UnitPriceRmbPerTonne > 100.0
        ? UnitPriceRmbPerTonne
        : (IsAluminum
            ? (Code.Contains("5083", StringComparison.OrdinalIgnoreCase) ? 34500.0
                : Code.Contains("6082", StringComparison.OrdinalIgnoreCase) ? 31500.0
                : Code.Contains("6061", StringComparison.OrdinalIgnoreCase) ? 29500.0
                : Code.Contains("5052", StringComparison.OrdinalIgnoreCase) ? 27500.0
                : 25500.0)
            : IsStainlessSteel
                ? (Code.Contains("316", StringComparison.OrdinalIgnoreCase) ? 29500.0 : 18800.0)
                : (Code.Contains("460", StringComparison.OrdinalIgnoreCase) ? 6800.0
                    : Code.Contains("420", StringComparison.OrdinalIgnoreCase) ? 6100.0
                    : Code.Contains("390", StringComparison.OrdinalIgnoreCase) ? 5600.0
                    : Code.Contains("GNH", StringComparison.OrdinalIgnoreCase) ? 6200.0
                    : Code.Contains("355D", StringComparison.OrdinalIgnoreCase) ? 5500.0
                    : Code.Contains("355C", StringComparison.OrdinalIgnoreCase) ? 5200.0
                    : Code.Contains("235", StringComparison.OrdinalIgnoreCase) ? 4400.0
                    : 4850.0));

    [JsonIgnore]
    public double EffectiveFabricationMultiplier => FabricationMultiplier > 0.5
        ? FabricationMultiplier
        : (IsAluminum ? 1.55 : IsStainlessSteel ? 1.45 : 1.25);

    [JsonIgnore]
    public bool IsAluminum => string.Equals(Family, "Aluminum", StringComparison.OrdinalIgnoreCase);

    [JsonIgnore]
    public bool IsStainlessSteel => string.Equals(Family, "StainlessSteel", StringComparison.OrdinalIgnoreCase);

    [JsonIgnore]
    public double DensityTonnePerMm3 => DensityKgPerM3 * 1e-12;

    [JsonIgnore]
    public double DensityRatioVsSteel => Math.Round(DensityKgPerM3 / 7850.0, 5);
}

public sealed class VehicleMaterialPreset
{
    public string Id { get; set; } = "ALL_STEEL_Q355B";
    public string Name { get; set; } = "全钢标准版（Q355B）";
    public string ShortLabel { get; set; } = "全钢 Q355B";
    public string Description { get; set; } = string.Empty;
    public string TrussMaterialCode { get; set; } = "Q355B";
    public string PortalMaterialCode { get; set; } = "Q355B";
    public string GuardrailMaterialCode { get; set; } = "Q355B";
    public string PlateMaterialCode { get; set; } = "Q355B";
    public decimal RecommendedPlateThicknessMm { get; set; } = 4.0m;
}

public sealed class VehicleMaterialCatalogDocument
{
    public int SchemaVersion { get; set; } = 1;
    public List<EngineeringMaterialSpec> Materials { get; set; } = [];
    public List<VehicleMaterialPreset> Presets { get; set; } = [];
}

public sealed record VehicleCostEstimateResult(
    double RawMaterialCostRmb,
    double FabricationAndCoatingRmb,
    double GalvanicHardwareRmb,
    double TotalEstimatedCostRmb,
    double DeltaCostVsBaselineRmb,
    double MarginalCostPerKgSavedRmb,
    string CompactSummary);

public sealed record MaterialValidationResult(
    bool IsValid,
    IReadOnlyList<string> Errors,
    IReadOnlyList<string> EngineeringAdvisories,
    double CantileverLiveDeflectionLimitMm,
    double CantileverTotalDeflectionLimitMm,
    double MidspanLiveDeflectionLimitMm,
    bool RequiresGalvanicIsolation);

public sealed record ParsedMaterialSwitchCommand(
    bool IsQueryOnly,
    string? PresetId,
    string? TrussMaterialCode,
    string? PortalMaterialCode,
    string? GuardrailMaterialCode,
    string? PlateMaterialCode,
    string SummaryDescription);

public sealed record ParsedUnknownMaterialLookup(
    string RequestedGrade,
    string TargetZone,
    string OriginalInput);

/// <summary>
/// Phase 1: Per-domain engineering material library (16 built-in + user-confirmed AI custom materials),
/// 3 one-click full-vehicle presets, JT/T 1430 Table 3 deflection limit auto-switching (L'/400 vs L'/250),
/// weld-compatibility guardrails, and natural-language material switching / AI lookup parser.
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "多材质分部位选材与 AI 牌号查证",
    "材料体系",
    "覆盖碳钢、高强钢、铝合金及不锈钢分部位组合与一键预设，支持自定义新材质 AI 力学查证与不可焊牌号安全拦截，并联动更新规范红线与成本估算。",
    Order = 70)]
public static class VehicleMaterialCatalogService
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true,
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        WriteIndented = true
    };

    private static readonly Regex ExplicitGradeTokenRegex = new(
        @"(?<![A-Za-z0-9\-])(Q\d{3}[A-Z0-9]{0,4}|S\d{3,5}[A-Z0-9]{0,4}|A\d{2,3}[A-Z0-9]{0,3}|304L?|316L?|201|2205|60\d{2}(?:-T\d+)?|50\d{2}(?:-H\d+)?|70\d{2}(?:-T\d+)?|20(?:14|17|24)-T\d+|3003(?:-H\d+)?|TC\d+|SUS\d{3}[A-Z]*|EN-?AW-?\d{4})(?![A-Za-z0-9])",
        RegexOptions.IgnoreCase | RegexOptions.Compiled);

    private static VehicleMaterialCatalogDocument? _cached;

    /// <summary>
    /// Optional test seam to isolate custom AI-retrieved materials from real user AppData.
    /// </summary>
    public static string? CustomMaterialsFilePathOverride { get; set; }

    public static string ResolveCustomMaterialsFilePath()
    {
        if (!string.IsNullOrWhiteSpace(CustomMaterialsFilePathOverride))
        {
            return CustomMaterialsFilePathOverride;
        }

        var path = Environment.GetEnvironmentVariable("JC_CUSTOM_MATERIALS_PATH");
        if (!string.IsNullOrWhiteSpace(path)) return path.Trim();
        var localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        return Path.Combine(localApp, "SanliuIntelligentDesign", "custom-materials.json");
    }

    public static void ResetCache() => _cached = null;

    public static void ApplyPriceOverrideInMemory(string code, double unitPriceRmbPerTonne, double? fabricationMultiplier = null)
    {
        if (string.IsNullOrWhiteSpace(code) || unitPriceRmbPerTonne <= 0) return;
        var catalog = Load();
        var hit = catalog.Materials.FirstOrDefault(m =>
            string.Equals(m.Code, code.Trim(), StringComparison.OrdinalIgnoreCase));
        if (hit is null) return;
        hit.UnitPriceRmbPerTonne = Math.Round(unitPriceRmbPerTonne, 2);
        if (fabricationMultiplier.HasValue && fabricationMultiplier.Value > 0.5)
        {
            hit.FabricationMultiplier = Math.Round(fabricationMultiplier.Value, 3);
        }
    }

    public static void SaveCustomMaterial(EngineeringMaterialSpec spec)
    {
        ArgumentNullException.ThrowIfNull(spec);
        var builtInCodes = LoadBuiltInCatalog().Materials.Select(m => m.Code).ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (!IsValidCustomMaterial(spec, builtInCodes))
        {
            throw new ArgumentException("自定义材料字段不完整或数值不满足工程约束。", nameof(spec));
        }
        spec.Code = spec.Code.Trim();
        spec.IsCustomAiRetrieved = true;
        spec.CustomMaterialSource = true;
        spec.NativeSwMaterialReviewRequired = true;
        var path = ResolveCustomMaterialsFilePath();
        var dir = Path.GetDirectoryName(path);
        if (!string.IsNullOrWhiteSpace(dir))
        {
            Directory.CreateDirectory(dir);
        }

        var existing = LoadCustomMaterialsList(path)
            .Where(item => IsValidCustomMaterial(item, builtInCodes))
            .ToList();
        existing.RemoveAll(m => string.Equals(m.Code, spec.Code, StringComparison.OrdinalIgnoreCase));
        existing.Add(spec);
        var temp = path + ".tmp";
        File.WriteAllText(temp, JsonSerializer.Serialize(existing, JsonOptions), new UTF8Encoding(false));
        File.Move(temp, path, overwrite: true);
        ResetCache();
        try
        {
            var db = Database.EngineeringDatabaseService.AmbientOverrideForTests;
            if (db is null && File.Exists(Database.EngineeringDatabaseService.ResolveDefaultDatabasePath()))
            {
                db = Database.EngineeringDatabaseService.Default;
            }
            db?.UpsertMaterial(spec, "ai_lookup");
        }
        catch { }
    }

    private static readonly string[] RequiredCustomFields =
    [
        "code", "family", "elasticModulusMpa", "poissonRatio", "densityKgPerM3",
        "yieldStrengthMpa", "tensileStrengthMpa", "weldedHazStrengthMpa",
        "allowableComboAMpa", "allowableComboBMpa", "allowableComboCMpa", "allowedZones", "isWeldable"
    ];

    private static List<EngineeringMaterialSpec> LoadCustomMaterialsList(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            return [];
        }

        try
        {
            using var document = JsonDocument.Parse(File.ReadAllText(path, Encoding.UTF8));
            var element = document.RootElement;
            if (element.ValueKind == JsonValueKind.Object &&
                (element.TryGetProperty("materials", out var materials) || element.TryGetProperty("Materials", out materials)))
                element = materials;
            if (element.ValueKind != JsonValueKind.Array) return [];
            var valid = new List<EngineeringMaterialSpec>();
            foreach (var row in element.EnumerateArray())
            {
                if (row.ValueKind != JsonValueKind.Object) continue;
                // Missing input must not inherit EngineeringMaterialSpec's Q355B defaults.
                var keys = row.EnumerateObject().Select(property => property.Name).ToArray();
                var names = keys.ToHashSet(StringComparer.OrdinalIgnoreCase);
                if (names.Count != keys.Length || names.Contains("") || !RequiredCustomFields.All(names.Contains)) continue;
                try
                {
                    var item = row.Deserialize<EngineeringMaterialSpec>(JsonOptions);
                    if (item is not null && IsValidCustomMaterial(item, []))
                    {
                        item.Code = item.Code.Trim();
                        item.Family = item.Family.Trim();
                        item.AllowedZones = item.AllowedZones.Select(z => z.Trim()).ToList();
                        valid.Add(item);
                    }
                }
                catch (JsonException) { /* A malformed row cannot hide other valid cards. */ }
            }
            return valid;
        }
        catch
        {
            return [];
        }
    }

    private static VehicleMaterialCatalogDocument LoadBuiltInCatalog()
    {
        var candidates = new[]
        {
            Path.Combine(AppPaths.BundledConfigDirectory, "material-catalog.json"),
            Path.Combine(AppPaths.BaseDirectory, "Config", "material-catalog.json"),
            Path.Combine(Path.GetDirectoryName(typeof(VehicleMaterialCatalogService).Assembly.Location) ?? string.Empty, "Config", "material-catalog.json"),
            Path.Combine(AppPaths.ProjectRoot, "Config", "material-catalog.json")
        };

        VehicleMaterialCatalogDocument? doc = null;
        foreach (var path in candidates)
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path)) continue;
            try
            {
                var parsed = JsonSerializer.Deserialize<VehicleMaterialCatalogDocument>(File.ReadAllText(path, Encoding.UTF8), JsonOptions);
                if (parsed is { Materials.Count: > 0 })
                {
                    doc = parsed;
                    break;
                }
            }
            catch
            {
            }
        }

        return doc ?? CreateFallbackCatalog();
    }

    public static VehicleMaterialCatalogDocument Load()
    {
        if (_cached is not null) return _cached;
        return _cached = WithCustomMaterials(LoadBuiltInCatalog());
    }

    internal static VehicleMaterialCatalogDocument ReadForKnowledge(string path)
    {
        var catalog = JsonSerializer.Deserialize<VehicleMaterialCatalogDocument>(File.ReadAllText(path), JsonOptions);
        if (catalog is not { Materials.Count: > 0 }) throw new InvalidDataException("空材料目录");
        return WithCustomMaterials(catalog);
    }

    private static VehicleMaterialCatalogDocument WithCustomMaterials(VehicleMaterialCatalogDocument doc)
    {
        // Merge user-confirmed custom AI-retrieved materials from persistent custom-materials.json
        var customList = LoadCustomMaterialsList(ResolveCustomMaterialsFilePath());
        foreach (var cm in customList)
        {
            if (!IsValidCustomMaterial(cm, doc.Materials.Select(m => m.Code))) continue;
            cm.IsCustomAiRetrieved = true;
            cm.CustomMaterialSource = true;
            cm.NativeSwMaterialReviewRequired = true;
            doc.Materials.Add(cm);
        }

        return doc;
    }

    private static bool IsValidCustomMaterial(EngineeringMaterialSpec material, IEnumerable<string> builtInCodes)
    {
        if (material is null || string.IsNullOrWhiteSpace(material.Code) || material.Code.Trim().Length > 64 ||
            material.Code.Any(char.IsControl) || string.IsNullOrWhiteSpace(material.Family)) return false;
        if (material.Code.Trim().Equals("Q460D", StringComparison.OrdinalIgnoreCase) ||
            material.MinWallMildMm <= 0 || material.MinWallModerateMm <= 0 ||
            material.MinWallSevereMm <= 0 || material.MinWalkwayPlateMm <= 0) return false;
        if (builtInCodes.Any(code => string.Equals(code, material.Code.Trim(), StringComparison.OrdinalIgnoreCase))) return false;
        if (material.ElasticModulusMpa <= 0 || material.DensityKgPerM3 <= 0 || material.YieldStrengthMpa <= 0 ||
            material.TensileStrengthMpa < material.YieldStrengthMpa || material.WeldedHazStrengthMpa <= 0 ||
            material.AllowableComboAMpa <= 0 || material.AllowableComboBMpa <= 0 || material.AllowableComboCMpa <= 0 ||
            material.PoissonRatio < 0 || material.PoissonRatio >= 0.5 || !double.IsFinite(material.PoissonRatio) ||
            !double.IsFinite(material.ElasticModulusMpa) || !double.IsFinite(material.DensityKgPerM3) ||
            !double.IsFinite(material.YieldStrengthMpa) || !double.IsFinite(material.TensileStrengthMpa) ||
            !double.IsFinite(material.WeldedHazStrengthMpa) || !double.IsFinite(material.AllowableComboAMpa) ||
            !double.IsFinite(material.AllowableComboBMpa) || !double.IsFinite(material.AllowableComboCMpa)) return false;
        return material.AllowedZones is { Count: > 0 } && material.AllowedZones.All(z => !string.IsNullOrWhiteSpace(z));
    }

    /// <summary>Use the supplied grade and temper for catalog lookup and cache identity.</summary>
    public static string NormalizeMaterialCodeAlias(string? code) => code?.Trim() ?? string.Empty;

    /// <summary>
    /// Strict catalog lookup (exact code or registered temper alias).
    /// Returns false without silent Q355B fallback when the grade is unregistered.
    /// </summary>
    public static bool TryGetMaterial(string? code, out EngineeringMaterialSpec? spec)
    {
        spec = null;
        if (string.IsNullOrWhiteSpace(code))
        {
            return false;
        }

        var catalog = Load();
        var trimmed = code.Trim();
        var hit = catalog.Materials.FirstOrDefault(m =>
            string.Equals(m.Code, trimmed, StringComparison.OrdinalIgnoreCase));
        if (hit is not null)
        {
            spec = hit;
            return true;
        }

        var canonical = NormalizeMaterialCodeAlias(trimmed);
        if (!string.Equals(canonical, trimmed, StringComparison.OrdinalIgnoreCase))
        {
            hit = catalog.Materials.FirstOrDefault(m =>
                string.Equals(m.Code, canonical, StringComparison.OrdinalIgnoreCase));
            if (hit is not null)
            {
                spec = hit;
                return true;
            }
        }

        return false;
    }

    public static EngineeringMaterialSpec GetMaterial(string? code, string fallbackCode = "Q355B")
    {
        if (TryGetMaterial(code, out var hit) && hit is not null)
        {
            return hit;
        }

        var catalog = Load();
        var fallbackCanonical = NormalizeMaterialCodeAlias(fallbackCode);
        return catalog.Materials.FirstOrDefault(m =>
                   string.Equals(m.Code, fallbackCanonical, StringComparison.OrdinalIgnoreCase))
               ?? catalog.Materials[0];
    }

    public static VehicleMaterialPreset? GetPreset(string? presetId)
    {
        if (string.IsNullOrWhiteSpace(presetId)) return null;
        return Load().Presets.FirstOrDefault(p =>
            string.Equals(p.Id, presetId.Trim(), StringComparison.OrdinalIgnoreCase));
    }

    public static IReadOnlyList<EngineeringMaterialSpec> GetMaterialsForZone(string zoneName) =>
        Load().Materials
            .Where(m => m.AllowedZones.Any(z => string.Equals(z, zoneName, StringComparison.OrdinalIgnoreCase)))
            .ToArray();

    /// <summary>
    /// Validates per-domain material assignments against JT/T 1430-2022 5.3.1/5.3.2 &amp; weldability rules,
    /// and computes exact JT/T 1430 Table 3 deflection limits (Steel L'/400 vs Aluminum L'/250).
    /// </summary>
    public static MaterialValidationResult ValidateAndResolveLimits(
        string? trussCode,
        string? portalCode,
        string? guardrailCode,
        string? plateCode)
    {
        var errors = new List<string>();
        var advisories = new List<string>();

        if (!string.IsNullOrWhiteSpace(trussCode) && !TryGetMaterial(trussCode, out _))
        {
            errors.Add($"主桁架材料牌号「{trussCode.Trim()}」未在工程材料库中注册（拒绝静默回退 Q355B，请选用已入库牌号或先执行 AI 查材入库）。");
        }
        if (!string.IsNullOrWhiteSpace(portalCode) && !TryGetMaterial(portalCode, out _))
        {
            errors.Add($"上部门架材料牌号「{portalCode.Trim()}」未在工程材料库中注册（拒绝静默回退 Q355B）。");
        }
        if (!string.IsNullOrWhiteSpace(guardrailCode) && !TryGetMaterial(guardrailCode, out _))
        {
            errors.Add($"安全护栏材料牌号「{guardrailCode.Trim()}」未在工程材料库中注册（拒绝静默回退）。");
        }
        if (!string.IsNullOrWhiteSpace(plateCode) && !TryGetMaterial(plateCode, out _))
        {
            errors.Add($"走道花纹板材料牌号「{plateCode.Trim()}」未在工程材料库中注册（拒绝静默回退 Q355B）。");
        }

        var truss = GetMaterial(trussCode, "Q355B");
        var portal = GetMaterial(portalCode, "Q355B");
        var guard = GetMaterial(guardrailCode, truss.Code);
        var plate = GetMaterial(plateCode, "Q355B");

        if (!truss.IsWeldable)
        {
            errors.Add($"材料 {truss.Code} 不可熔焊（焊接极易热裂），严禁用于焊接主桁架承重体系。");
        }
        else if (!truss.AllowedZones.Contains("Truss", StringComparer.OrdinalIgnoreCase))
        {
            errors.Add($"材料 {truss.Code} 不适用于主桁架承重体系（可选：Q355B/C/D/GNH、Q235B、Q390B、Q420B/D、Q460C、6061-T6、6082-T6 等）。");
        }

        if (!portal.AllowedZones.Contains("Portal", StringComparer.OrdinalIgnoreCase) || portal.IsAluminum || portal.IsStainlessSteel)
        {
            errors.Add($"上部固定/活动门架 H150 按 JT/T 1430—2022 5.3.1.2 必须采用结构钢材（Q355B/C/D/GNH、Q235B、Q390B、Q420B/D、Q460C），不允许设为 {portal.Code}。");
        }

        if (!guard.IsWeldable)
        {
            errors.Add($"材料 {guard.Code} 不可熔焊，不能用于焊接安全护栏。");
        }
        else if (!guard.AllowedZones.Contains("Guardrail", StringComparer.OrdinalIgnoreCase))
        {
            errors.Add($"材料 {guard.Code} 不适用于 30×30 安全护栏。");
        }
        else if (guard.IsAluminum != truss.IsAluminum)
        {
            errors.Add($"安全护栏（{guard.Code}）与主桁架（{truss.Code}）为钢/铝异种金属，无法直接熔焊连接；请保持护栏与主桁架同属钢系或同属铝系。");
        }
        else if (guard.IsStainlessSteel && !truss.IsStainlessSteel && !truss.IsAluminum)
        {
            advisories.Add($"安全护栏采用 {guard.Code} 不锈钢、主桁架采用 {truss.Code} 碳钢/低合金钢：异种钢焊接须配套 E309L/ER309L 过渡焊材。");
        }

        if (!plate.AllowedZones.Contains("WalkwayPlate", StringComparer.OrdinalIgnoreCase))
        {
            errors.Add($"材料 {plate.Code} 不适用于走道花纹板（可选：Q355B/GNH、Q235B、5052-H32、3003、5083-H116、304、316L）。");
        }

        if (truss.IsAluminum && !plate.IsAluminum)
        {
            advisories.Add($"当前为铝合金主桁架（{truss.Code}）搭配非铝走道板（{plate.Code}），不利于轻量化且须做螺栓绝缘隔离；建议走道板同步选用 3003 / 5052-H32 / 5083-H116 铝花纹板。");
        }

        var galvanic = (truss.IsAluminum != plate.IsAluminum) || (truss.IsAluminum != portal.IsAluminum);
        if (galvanic)
        {
            advisories.Add("检测到钢/铝异材贴合界面（如铝走道板与钢桁架、或铝桁架与钢门架支座）：制造装配须全覆盖绝缘防电偶腐蚀垫片并采用 A4-70 不锈钢螺栓（JT/T 1430 5.3.3.1）。");
        }

        var boundary = DesignBoundaryProfileLoader.Load();
        var nominal = boundary.Vehicle;
        var liveCantileverLimit = (double)nominal.CantileverLengthMm / (truss.IsAluminum ? 250 : boundary.JtT1430.SteelCantileverDeflectionDivisor);
        var totalCantileverLimit = truss.IsAluminum ? liveCantileverLimit : (double)nominal.CantileverLengthMm / boundary.GbT3811.CantileverDeflectionDivisor;
        var midspanLimit = (double)nominal.GantryRailCenterSpacingMm / (truss.IsAluminum ? 500 : boundary.JtT1430.SteelMidspanDeflectionDivisor);

        if (truss.IsAluminum)
        {
            advisories.Add($"主桁架采用 {truss.Code} 铝合金：已按 JT/T 1430—2022 表 3 自动切换挠度限值为悬臂 L'/250 = {liveCantileverLimit:0.00} mm、跨中 L/500 = {midspanLimit:0.00} mm；焊接节点已计入热影响区 HAZ 强度折减（焊态许用 {truss.AllowableComboAMpa:0.0} / {truss.AllowableComboBMpa:0.0} / {truss.AllowableComboCMpa:0.0} MPa）。");
        }

        return new MaterialValidationResult(
            IsValid: errors.Count == 0,
            Errors: errors,
            EngineeringAdvisories: advisories,
            CantileverLiveDeflectionLimitMm: liveCantileverLimit,
            CantileverTotalDeflectionLimitMm: totalCantileverLimit,
            MidspanLiveDeflectionLimitMm: midspanLimit,
            RequiresGalvanicIsolation: galvanic);
    }

    public static string InferPresetId(string trussCode, string portalCode, string guardrailCode, string plateCode)
    {
        foreach (var preset in Load().Presets)
        {
            if (string.Equals(preset.TrussMaterialCode, trussCode, StringComparison.OrdinalIgnoreCase) &&
                string.Equals(preset.PortalMaterialCode, portalCode, StringComparison.OrdinalIgnoreCase) &&
                string.Equals(preset.GuardrailMaterialCode, guardrailCode, StringComparison.OrdinalIgnoreCase) &&
                string.Equals(preset.PlateMaterialCode, plateCode, StringComparison.OrdinalIgnoreCase))
            {
                return preset.Id;
            }
        }

        return "CUSTOM_MATERIAL";
    }

    public static string FormatMaterialProfileCompact(FiveDomainStateRecord state)
    {
        var truss = GetMaterial(state.TrussMaterialCode, "Q355B");
        var portal = GetMaterial(state.PortalMaterialCode, "Q355B");
        var guard = GetMaterial(state.GuardrailMaterialCode, truss.Code);
        var plate = GetMaterial(state.PlateMaterialCode, state.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var preset = GetPreset(InferPresetId(truss.Code, portal.Code, guard.Code, plate.Code));
        var prefix = preset is not null ? $"【{preset.ShortLabel}】" : "【自定义分域材料】";
        return $"{prefix} 主桁架/法兰 {truss.Code} · 门架 {portal.Code} · 护栏 {guard.Code} · 走道板 {plate.Code}";
    }

    public static string FormatMaterialShortButtonLabel(FiveDomainStateRecord state)
    {
        var truss = GetMaterial(state.TrussMaterialCode, "Q355B");
        var portal = GetMaterial(state.PortalMaterialCode, "Q355B");
        var guard = GetMaterial(state.GuardrailMaterialCode, truss.Code);
        var plate = GetMaterial(state.PlateMaterialCode, state.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var preset = GetPreset(InferPresetId(truss.Code, portal.Code, guard.Code, plate.Code));
        if (preset is not null)
        {
            return $"选材：{preset.ShortLabel}";
        }

        if (string.Equals(truss.Code, portal.Code, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(truss.Code, plate.Code, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(truss.Code, guard.Code, StringComparison.OrdinalIgnoreCase))
        {
            return $"选材：全车 {truss.Code}";
        }

        return $"选材：{truss.Code}架 / {portal.Code}门 / {plate.Code}板";
    }

    public static string BuildMaterialCatalogOverviewMarkdown(FiveDomainStateRecord state)
    {
        var catalog = Load();
        var val = ValidateAndResolveLimits(state.TrussMaterialCode, state.PortalMaterialCode, state.GuardrailMaterialCode, state.PlateMaterialCode);
        var sb = new StringBuilder();
        sb.AppendLine("### 🧪 整车分部位可选材料配置与预设方案");
        sb.AppendLine();
        sb.AppendLine($"- **当前生效配置**：{FormatMaterialProfileCompact(state)}");
        sb.AppendLine($"- **当前自动匹配挠度限值（JT/T 1430—2022 表 3）**：纯活载悬臂 ≤ **{val.CantileverLiveDeflectionLimitMm:0.00} mm**，满载总悬臂 ≤ **{val.CantileverTotalDeflectionLimitMm:0.00} mm**，跨中 ≤ **{val.MidspanLiveDeflectionLimitMm:0.00} mm**。");
        sb.AppendLine();
        sb.AppendLine("#### 1. 三套一键整车材料预设");
        sb.AppendLine("| 预设名称 | 主桁架/端塔/护栏/法兰 | 上部 H150 门架 | 走道花纹板 | 工程定位 |");
        sb.AppendLine("| :--- | :---: | :---: | :---: | :--- |");
        foreach (var p in catalog.Presets)
        {
            sb.AppendLine($"| **{p.Name}** | `{p.TrussMaterialCode}` | `{p.PortalMaterialCode}` | `{p.PlateMaterialCode}` (≥{p.RecommendedPlateThicknessMm:0.#}mm) | {p.Description} |");
        }
        sb.AppendLine();
        sb.AppendLine($"#### 2. 支持单独选材的 {catalog.Materials.Count} 种国标与自定义材料库");
        sb.AppendLine("| 牌号 | 弹性模量 E (MPa) | 密度 (kg/m³) | 组合 A / B / C 许用应力 (MPa) | 可用结构部位 |");
        sb.AppendLine("| :--- | :---: | :---: | :---: | :--- |");
        foreach (var m in catalog.Materials)
        {
            var zones = string.Join(" / ", m.AllowedZones.Select(TranslateZone));
            var customTag = m.IsCustomAiRetrieved ? " [自建]" : string.Empty;
            sb.AppendLine($"| **{m.Code}**{customTag}（{m.StandardRef}） | {m.ElasticModulusMpa:0} | {m.DensityKgPerM3:0} | {m.AllowableComboAMpa:0.0} / {m.AllowableComboBMpa:0.0} / {m.AllowableComboCMpa:0.0} | {zones} |");
        }
        sb.AppendLine();
        sb.Append("您可以直接点击上方工具栏的 **「🧪 选材」** 按钮按零部件逐项点选，或点击下方预设一键切换；若想用库外牌号（如 `S355J2`、`Q295NH`），直接说 `把主桁架换成 S355J2` 即可触发大模型自动检索参数并经您复核后永久入库。");
        return sb.ToString();
    }

    public static bool TryParseMaterialCommand(string? userInput, out ParsedMaterialSwitchCommand? command)
    {
        command = null;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        // Do not hijack pure simulation, export, release, or normative standard-lookup questions
        if (text.Contains("实算", StringComparison.Ordinal) ||
            text.Contains("ANSYS", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("APDL", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("导出", StringComparison.Ordinal) ||
            text.Contains("定型", StringComparison.Ordinal) ||
            text.Contains("规范", StringComparison.Ordinal) ||
            text.Contains("国标", StringComparison.Ordinal) ||
            text.Contains("行标", StringComparison.Ordinal) ||
            text.Contains("标准规定", StringComparison.Ordinal) ||
            text.Contains("标准要求", StringComparison.Ordinal) ||
            text.Contains("许用应力", StringComparison.Ordinal) ||
            text.Contains("屈服强度", StringComparison.Ordinal) ||
            text.Contains("区别", StringComparison.Ordinal) ||
            text.Contains("对比", StringComparison.Ordinal))
        {
            return false;
        }

        // 1. Explicit one-click preset switches
        if (text.Contains("全钢标准", StringComparison.Ordinal) ||
            text.Contains("全钢预设", StringComparison.Ordinal) ||
            text.Contains("全钢方案", StringComparison.Ordinal) ||
            text.Contains("全车Q355B", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("全车 Q355B", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("恢复全钢", StringComparison.Ordinal) ||
            text.Contains("切回全钢", StringComparison.Ordinal))
        {
            command = new ParsedMaterialSwitchCommand(false, "ALL_STEEL_Q355B", "Q355B", "Q355B", "Q355B", "Q355B", "切换为【全钢标准版（Q355B）】预设");
            return true;
        }

        if (text.Contains("钢桁架+铝走道", StringComparison.Ordinal) ||
            text.Contains("钢架+5052", StringComparison.Ordinal) ||
            text.Contains("钢铝混", StringComparison.Ordinal) ||
            text.Contains("钢桁架 + 铝走道", StringComparison.Ordinal))
        {
            command = new ParsedMaterialSwitchCommand(false, "STEEL_TRUSS_AL_DECK", "Q355B", "Q355B", "Q355B", "5052-H32", "切换为【钢桁架 + 铝走道板轻量化版】预设");
            return true;
        }

        if (text.Contains("全铝桁架", StringComparison.Ordinal) ||
            text.Contains("6061铝架", StringComparison.Ordinal) ||
            text.Contains("超轻版", StringComparison.Ordinal) ||
            text.Contains("铝桁架+钢门架", StringComparison.Ordinal) ||
            text.Contains("铝桁架 + 钢门架", StringComparison.Ordinal))
        {
            command = new ParsedMaterialSwitchCommand(false, "AL_TRUSS_STEEL_PORTAL", "6061-T6", "Q355B", "6061-T6", "3003", "切换为【全铝桁架 + 钢门架超轻版】预设");
            return true;
        }

        // 2. Per-domain / multi-clause natural-language material switch
        // Supports single or multiple zones in one sentence, e.g.:
        //   "主桁架用 6061-T6" / "把走道板换成 5052 铝板" / "把主桁架改成 6061-T6，走道板用 3003，门架用 Q235B"
        var hasStrongSwitchVerb =
            text.Contains("切换", StringComparison.Ordinal) ||
            text.Contains("改成", StringComparison.Ordinal) ||
            text.Contains("改为", StringComparison.Ordinal) ||
            text.Contains("改用", StringComparison.Ordinal) ||
            text.Contains("换成", StringComparison.Ordinal) ||
            text.Contains("换用", StringComparison.Ordinal) ||
            text.Contains("换为", StringComparison.Ordinal) ||
            text.Contains("换回", StringComparison.Ordinal) ||
            text.Contains("替换", StringComparison.Ordinal) ||
            text.Contains("选用", StringComparison.Ordinal) ||
            text.Contains("采用", StringComparison.Ordinal) ||
            text.Contains("设为", StringComparison.Ordinal) ||
            text.Contains("改成", StringComparison.Ordinal) ||
            text.Contains("更改", StringComparison.Ordinal) ||
            text.Contains("修改", StringComparison.Ordinal) ||
            text.Contains("调整为", StringComparison.Ordinal) ||
            text.Contains("用", StringComparison.Ordinal) ||
            text.Contains("换", StringComparison.Ordinal) ||
            text.Contains("改", StringComparison.Ordinal);

        var isPureQuestion =
            text.Contains("行不行", StringComparison.Ordinal) ||
            text.Contains("怎么样", StringComparison.Ordinal) ||
            text.Contains("可行吗", StringComparison.Ordinal) ||
            text.Contains("能行吗", StringComparison.Ordinal) ||
            text.Contains("怎么改", StringComparison.Ordinal) ||
            text.Contains("如何", StringComparison.Ordinal) ||
            ((text.Contains('?') || text.Contains('？')) &&
             !text.Contains("改成", StringComparison.Ordinal) &&
             !text.Contains("换成", StringComparison.Ordinal) &&
             !text.Contains("切换", StringComparison.Ordinal) &&
             !text.Contains("改为", StringComparison.Ordinal) &&
             !text.Contains("设为", StringComparison.Ordinal) &&
             !text.Contains("材料", StringComparison.Ordinal) &&
             !text.Contains("材质", StringComparison.Ordinal));

        if (hasStrongSwitchVerb && !isPureQuestion)
        {
            var hasExplicitMatAnywhere = !string.IsNullOrWhiteSpace(DetectMaterialCode(text));
            if (hasExplicitMatAnywhere)
            {
                string? trussMat = null, portalMat = null, guardMat = null, plateMat = null;
                var guardExplicitlySet = false;
                var descParts = new List<string>();

                // Split multi-part sentences by Chinese/ASCII punctuation & conjunctions so each clause binds its own zone -> material
                var clauses = text.Split(['，', ',', '；', ';', '。', '\n', '\r'], StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
                foreach (var rawClause in clauses)
                {
                    if (string.IsNullOrWhiteSpace(rawClause)) continue;
                    // Ignore pure "保持/不变" clauses (e.g., "门架保持Q355B" still safely sets Q355B or skips)
                    var clauseMat = DetectMaterialCode(rawClause);
                    if (string.IsNullOrWhiteSpace(clauseMat)) continue;

                    var mTruss = MentionsTrussZone(rawClause);
                    var mPortal = MentionsPortalZone(rawClause);
                    var mGuard = MentionsGuardrailZone(rawClause);
                    var mPlate = MentionsPlateZone(rawClause);
                    var mAll = rawClause.Contains("整车", StringComparison.Ordinal) || rawClause.Contains("全车", StringComparison.Ordinal);

                    if (mAll && !mTruss && !mPortal && !mGuard && !mPlate)
                    {
                        var matObj = GetMaterial(clauseMat);
                        trussMat = clauseMat;
                        guardMat = clauseMat;
                        if (!matObj.IsAluminum)
                        {
                            portalMat = clauseMat;
                            plateMat = clauseMat;
                            descParts.Add($"整车全部位 → {clauseMat}");
                        }
                        else
                        {
                            plateMat = "3003";
                            descParts.Add($"主桁架/护栏/法兰 → {clauseMat}，走道板 → 3003（门架按规范保留钢材）");
                        }
                        continue;
                    }

                    if (mTruss)
                    {
                        trussMat = clauseMat;
                        descParts.Add($"主桁架/端塔/法兰 → {clauseMat}");
                        if (!guardExplicitlySet && !mGuard)
                        {
                            // Auto-sync welded guardrail family with truss unless user explicitly set guardrail separately
                            guardMat = clauseMat;
                        }
                    }
                    if (mPortal)
                    {
                        portalMat = clauseMat;
                        descParts.Add($"上部门架 H150 → {clauseMat}");
                    }
                    if (mGuard)
                    {
                        guardMat = clauseMat;
                        guardExplicitlySet = true;
                        descParts.Add($"安全护栏 → {clauseMat}");
                    }
                    if (mPlate)
                    {
                        plateMat = clauseMat;
                        descParts.Add($"走道花纹板 → {clauseMat}");
                    }
                }

                // Fallback: single-clause sentence where zone & material appeared across a soft conjunction
                if (trussMat is null && portalMat is null && guardMat is null && plateMat is null)
                {
                    var fallbackMat = DetectMaterialCode(text)!;
                    if (MentionsPortalZone(text) && !MentionsTrussZone(text))
                    {
                        portalMat = fallbackMat;
                        descParts.Add($"上部门架 H150 → {fallbackMat}");
                    }
                    else if (MentionsPlateZone(text) && !MentionsTrussZone(text))
                    {
                        plateMat = fallbackMat;
                        descParts.Add($"走道花纹板 → {fallbackMat}");
                    }
                    else if (MentionsGuardrailZone(text) && !MentionsTrussZone(text))
                    {
                        guardMat = fallbackMat;
                        descParts.Add($"安全护栏 → {fallbackMat}");
                    }
                    else if (MentionsTrussZone(text))
                    {
                        trussMat = fallbackMat;
                        guardMat = fallbackMat;
                        descParts.Add($"主桁架/端塔/护栏/法兰 → {fallbackMat}");
                    }
                }

                if (trussMat is not null || portalMat is not null || guardMat is not null || plateMat is not null)
                {
                    command = new ParsedMaterialSwitchCommand(
                        IsQueryOnly: false,
                        PresetId: null,
                        TrussMaterialCode: trussMat,
                        PortalMaterialCode: portalMat,
                        GuardrailMaterialCode: guardMat,
                        PlateMaterialCode: plateMat,
                        SummaryDescription: string.Join("；", descParts.Distinct()));
                    return true;
                }
            }
        }

        // 3. Material catalog / preset / "how to change material" query (strictly avoid hijacking multi-objective structural optimization questions!)
        var isStructuralOptimizationOrAnalysisQuery =
            text.Contains("优化方案", StringComparison.Ordinal) ||
            text.Contains("提载", StringComparison.Ordinal) ||
            text.Contains("提刚", StringComparison.Ordinal) ||
            text.Contains("抗风", StringComparison.Ordinal) ||
            text.Contains("减重", StringComparison.Ordinal) ||
            text.Contains("轻量化", StringComparison.Ordinal) ||
            text.Contains("结构方案", StringComparison.Ordinal) ||
            text.Contains("三个角度", StringComparison.Ordinal) ||
            text.Contains("寻优", StringComparison.Ordinal) ||
            text.Contains("迭代", StringComparison.Ordinal) ||
            text.Contains("怎么优化", StringComparison.Ordinal) ||
            text.Contains("如何优化", StringComparison.Ordinal);

        var mentionsMaterialCatalog =
            !isStructuralOptimizationOrAnalysisQuery &&
            (text.Contains("材料库", StringComparison.Ordinal) ||
             text.Contains("材质库", StringComparison.Ordinal) ||
             text.Contains("可选材料", StringComparison.Ordinal) ||
             text.Contains("可选材质", StringComparison.Ordinal) ||
             text.Contains("材料预设", StringComparison.Ordinal) ||
             text.Contains("选材预设", StringComparison.Ordinal) ||
             text.Contains("分部位材料", StringComparison.Ordinal) ||
             text.Contains("当前材料配置", StringComparison.Ordinal) ||
             text.Contains("有哪些材料", StringComparison.Ordinal) ||
             text.Contains("有哪些材质", StringComparison.Ordinal) ||
             text.Contains("支持哪些材料", StringComparison.Ordinal) ||
             text.Contains("支持什么材料", StringComparison.Ordinal) ||
             text.Contains("能换什么材料", StringComparison.Ordinal) ||
             text.Contains("可以换哪些材料", StringComparison.Ordinal) ||
             text.Contains("查看材料", StringComparison.Ordinal) ||
             text.Contains("查看材质", StringComparison.Ordinal) ||
             text.Contains("怎么换材料", StringComparison.Ordinal) ||
             text.Contains("如何换材料", StringComparison.Ordinal) ||
             text.Contains("怎么选材", StringComparison.Ordinal) ||
             text.Contains("切换材料", StringComparison.Ordinal) ||
             text.Contains("更换材料", StringComparison.Ordinal) ||
             text.Contains("更改材料", StringComparison.Ordinal));
        if (mentionsMaterialCatalog &&
            string.IsNullOrWhiteSpace(DetectMaterialCode(text)) &&
            !ExplicitGradeTokenRegex.IsMatch(text))
        {
            command = new ParsedMaterialSwitchCommand(true, null, null, null, null, null, "查看当前材料配置与预设");
            return true;
        }

        return false;
    }

    /// <summary>
    /// Detects when the user asks to apply or look up an out-of-catalog material grade (e.g. "把主桁架换成 S355J2" or "检索材料 Q295NH"),
    /// so the app can invoke LlmMaterialLookupService -> deterministic formula audit -> engineer confirmation card.
    /// </summary>
    public static bool TryParseUnknownMaterialRequest(string? userInput, out ParsedUnknownMaterialLookup? lookup)
    {
        lookup = null;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();

        // Direct explicit UI trigger format from the Material Studio drawer: "检索新材料 <grade>（用于<zone>）"
        if (text.StartsWith("检索新材料", StringComparison.Ordinal))
        {
            var body = text["检索新材料".Length..].Trim();
            var parenIdx = body.IndexOfAny(['（', '(']);
            var gradeRaw = (parenIdx > 0 ? body[..parenIdx] : body).Trim();
            if (!string.IsNullOrWhiteSpace(gradeRaw))
            {
                var explicitZone = MentionsPortalZone(text) && !MentionsTrussZone(text) ? "Portal"
                    : MentionsPlateZone(text) && !MentionsTrussZone(text) ? "WalkwayPlate"
                    : MentionsGuardrailZone(text) && !MentionsTrussZone(text) ? "Guardrail"
                    : MentionsTrussZone(text) ? "Truss"
                    : "CatalogOnly";
                lookup = new ParsedUnknownMaterialLookup(gradeRaw.ToUpperInvariant(), explicitZone, text);
                return true;
            }
        }

        if (text.Contains("实算", StringComparison.Ordinal) ||
            text.Contains("ANSYS", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("APDL", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("导出", StringComparison.Ordinal) ||
            text.Contains("定型", StringComparison.Ordinal) ||
            text.Contains("规范", StringComparison.Ordinal) ||
            text.Contains("GB/T", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("GB 50", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("JT/T", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("许用应力", StringComparison.Ordinal) ||
            text.Contains("区别", StringComparison.Ordinal) ||
            text.Contains("对比", StringComparison.Ordinal) ||
            text.Contains("行不行", StringComparison.Ordinal) ||
            text.Contains("怎么样", StringComparison.Ordinal) ||
            text.Contains('?') ||
            text.Contains('？'))
        {
            return false;
        }

        var hasLookupOrSwitchCue =
            text.Contains("检索", StringComparison.Ordinal) ||
            text.Contains("搜索材料", StringComparison.Ordinal) ||
            text.Contains("查材料", StringComparison.Ordinal) ||
            text.Contains("新材料", StringComparison.Ordinal) ||
            text.Contains("添加材料", StringComparison.Ordinal) ||
            text.Contains("改成", StringComparison.Ordinal) ||
            text.Contains("改为", StringComparison.Ordinal) ||
            text.Contains("改用", StringComparison.Ordinal) ||
            text.Contains("换成", StringComparison.Ordinal) ||
            text.Contains("换用", StringComparison.Ordinal) ||
            text.Contains("换为", StringComparison.Ordinal) ||
            text.Contains("切换", StringComparison.Ordinal) ||
            text.Contains("选用", StringComparison.Ordinal) ||
            text.Contains("采用", StringComparison.Ordinal) ||
            text.Contains("用", StringComparison.Ordinal);

        if (!hasLookupOrSwitchCue)
        {
            return false;
        }

        var m = ExplicitGradeTokenRegex.Match(text);
        if (!m.Success)
        {
            return false;
        }

        var token = m.Groups[1].Value.Trim().ToUpperInvariant();
        // Skip tokens that are already in the catalog
        if (Load().Materials.Any(mat => string.Equals(mat.Code, token, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }
        // Skip dimension/section/standard false positives like S1/S2/S3/S4 or A4
        if (token.Length <= 2 || token.StartsWith("A4", StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        var targetZone = MentionsPortalZone(text) && !MentionsTrussZone(text) ? "Portal"
            : MentionsPlateZone(text) && !MentionsTrussZone(text) ? "WalkwayPlate"
            : MentionsGuardrailZone(text) && !MentionsTrussZone(text) ? "Guardrail"
            : MentionsTrussZone(text) ? "Truss"
            : "CatalogOnly";

        lookup = new ParsedUnknownMaterialLookup(token, targetZone, text);
        return true;
    }

    private static bool MentionsTrussZone(string s) =>
        s.Contains("桁架", StringComparison.Ordinal) ||
        s.Contains("主结构", StringComparison.Ordinal) ||
        s.Contains("主体", StringComparison.Ordinal) ||
        s.Contains("弦杆", StringComparison.Ordinal) ||
        s.Contains("腹杆", StringComparison.Ordinal) ||
        s.Contains("端塔", StringComparison.Ordinal) ||
        s.Contains("端柱", StringComparison.Ordinal) ||
        s.Contains("爬梯", StringComparison.Ordinal) ||
        s.Contains("法兰", StringComparison.Ordinal);

    private static bool MentionsPortalZone(string s) =>
        s.Contains("门架", StringComparison.Ordinal) ||
        s.Contains("H150", StringComparison.OrdinalIgnoreCase);

    private static bool MentionsGuardrailZone(string s) =>
        s.Contains("护栏", StringComparison.Ordinal) ||
        s.Contains("栏杆", StringComparison.Ordinal);

    private static bool MentionsPlateZone(string s) =>
        s.Contains("走道", StringComparison.Ordinal) ||
        s.Contains("花纹板", StringComparison.Ordinal) ||
        s.Contains("踏板", StringComparison.Ordinal) ||
        s.Contains("铺板", StringComparison.Ordinal) ||
        s.Contains("底板", StringComparison.Ordinal) ||
        s.Contains("平台板", StringComparison.Ordinal);

    private static string? DetectMaterialCode(string text)
    {
        var catalog = Load();
        // Preserve an explicit alloy temper even when a shorter base grade is registered.
        var alloy = Regex.Match(text, @"(?<![A-Za-z0-9])(?:3003|5052|5083|6061|6082)(?:-[HT]\d+)?(?![A-Za-z0-9-])",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        if (alloy.Success) return alloy.Value.ToUpperInvariant();
        foreach (var mat in catalog.Materials.OrderByDescending(m => m.Code.Length))
        {
            if (text.Contains(mat.Code, StringComparison.OrdinalIgnoreCase))
            {
                return mat.Code;
            }
        }

        // 2. Common short grade prefixes for built-in catalog grades
        if (text.Contains("耐候钢", StringComparison.Ordinal)) return "Q355GNH";
        if (text.Contains("Q355", StringComparison.OrdinalIgnoreCase)) return "Q355B";
        if (text.Contains("Q235", StringComparison.OrdinalIgnoreCase)) return "Q235B";
        if (text.Contains("Q390", StringComparison.OrdinalIgnoreCase)) return "Q390B";
        if (text.Contains("Q420", StringComparison.OrdinalIgnoreCase)) return "Q420B";
        if (text.Contains("Q460", StringComparison.OrdinalIgnoreCase)) return "Q460C";
        if (text.Contains("S31603", StringComparison.OrdinalIgnoreCase)) return "316L";
        if (text.Contains("S30408", StringComparison.OrdinalIgnoreCase)) return "304";

        // 3. If the text contains an explicit unknown alloy/steel grade token (like 7075-T6 / S355J2 / Q295NH),
        //    do NOT swallow it into generic "铝合金/钢材" so TryParseUnknownMaterialRequest can hand it to AI lookup!
        var explicitToken = ExplicitGradeTokenRegex.Match(text);
        if (explicitToken.Success && explicitToken.Groups[1].Value.Length > 2)
        {
            return null;
        }

        // 4. Generic Chinese material words (only when no specific grade code was given)
        if (text.Contains("不锈钢", StringComparison.Ordinal)) return "304";
        if (text.Contains("铝板", StringComparison.Ordinal) || text.Contains("铝花纹板", StringComparison.Ordinal) || text.Contains("铝合金板", StringComparison.Ordinal)) return "5052-H32";
        if (text.Contains("铝合金", StringComparison.Ordinal) || (MentionsPlateZone(text) && text.Contains("铝", StringComparison.Ordinal)))
            return MentionsPlateZone(text) && !MentionsTrussZone(text) ? "5052-H32" : "6061-T6";
        if (text.Contains("钢板", StringComparison.Ordinal) || text.Contains("钢花纹板", StringComparison.Ordinal) || text.Contains("碳钢", StringComparison.Ordinal) || text.Contains("钢材", StringComparison.Ordinal)) return "Q355B";
        return null;
    }

    private static string TranslateZone(string z) => z switch
    {
        "Truss" => "主桁架/端塔",
        "Portal" => "上部门架 H150",
        "Guardrail" => "安全护栏",
        "WalkwayPlate" => "走道花纹板",
        "Flange" => "对接法兰",
        _ => z
    };

    /// <summary>
    /// Estimates full-vehicle structural material, fabrication/coating, and steel-aluminum galvanic isolation cost (RMB)
    /// along with marginal lightweighting cost (RMB/kg saved vs Q355B baseline ~6086 kg / ~41,500 RMB).
    /// </summary>
    public static VehicleCostEstimateResult EstimateVehicleCost(
        FiveDomainParameterTarget target,
        double massSteelInclGuardKg,
        double massGuardrailKg,
        double massPlateKg,
        double massPortalKg,
        double massTotalSuspendedKg)
    {
        ArgumentNullException.ThrowIfNull(target);
        var trussMat = GetMaterial(target.TrussMaterialCode, "Q355B");
        var portalMat = GetMaterial(target.PortalMaterialCode, "Q355B");
        var guardMat = GetMaterial(string.IsNullOrWhiteSpace(target.GuardrailMaterialCode) ? trussMat.Code : target.GuardrailMaterialCode, trussMat.Code);
        var plateMat = GetMaterial(target.EffectivePlateMaterialCode, target.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var matVal = ValidateAndResolveLimits(trussMat.Code, portalMat.Code, guardMat.Code, plateMat.Code);

        var trussOnlyKg = Math.Max(0.0, massSteelInclGuardKg - massGuardrailKg);
        var effGuardKg = Math.Max(0.0, massGuardrailKg);
        var effPlateKg = Math.Max(0.0, massPlateKg);
        var effPortalKg = massPortalKg > 1.0 ? massPortalKg : 498.8;

        var rawTruss = trussOnlyKg / 1000.0 * trussMat.EffectiveUnitPriceRmbPerTonne;
        var rawGuard = effGuardKg / 1000.0 * guardMat.EffectiveUnitPriceRmbPerTonne;
        var rawPlate = effPlateKg / 1000.0 * plateMat.EffectiveUnitPriceRmbPerTonne;
        var rawPortal = effPortalKg / 1000.0 * portalMat.EffectiveUnitPriceRmbPerTonne;
        var rawTotal = rawTruss + rawGuard + rawPlate + rawPortal;

        // Fabrication + welding/NDT + Sa2.5 heavy-duty coating (steel) or TIG/PT (aluminum)
        var fabCost =
            rawTruss * (trussMat.EffectiveFabricationMultiplier - 1.0) +
            rawGuard * (guardMat.EffectiveFabricationMultiplier - 1.0) +
            rawPlate * (plateMat.EffectiveFabricationMultiplier - 1.0) +
            rawPortal * (portalMat.EffectiveFabricationMultiplier - 1.0) +
            (trussMat.IsAluminum ? 5500.0 : 4200.0); // fixed assembly/coating overhead

        var galvanicCost = matVal.RequiresGalvanicIsolation ? 3600.0 : 0.0; // A4-70 stainless bolts + insulating pads
        var totalCost = rawTotal + fabCost + galvanicCost;

        // Dynamic Q355B baseline structural cost (5587.65 kg suspended + 498.8 kg H150 portal),
        // always synchronized with the active catalog/DB Q355B unit price and fabrication multiplier
        // so baseline delta is 0 and marginal lightweighting cost (RMB/kg) remains strictly self-consistent.
        const double baselineSuspKg = 5587.65;
        const double baselinePortalKg = 498.8;
        var q355Baseline = GetMaterial("Q355B");
        var baselineRaw = (baselineSuspKg + baselinePortalKg) / 1000.0 * q355Baseline.EffectiveUnitPriceRmbPerTonne;
        var baselineCostRmb = baselineRaw * q355Baseline.EffectiveFabricationMultiplier + 4200.0;
        var deltaCost = totalCost - baselineCostRmb;
        var savedKg = baselineSuspKg - massTotalSuspendedKg;
        var marginalRmbPerKg = savedKg > 10.0 ? deltaCost / savedKg : 0.0;

        var summary = savedKg > 10.0
            ? $"结构估价 ¥{totalCost / 10000.0:0.00} 万（较母型 {(deltaCost >= 0 ? "+" : "")}¥{deltaCost / 10000.0:0.00} 万，边际减重成本 {marginalRmbPerKg:0.0} 元/kg；仅含金属结构材料与制造涂装）"
            : $"结构估价 ¥{totalCost / 10000.0:0.00} 万（较母型 {(deltaCost >= 0 ? "+" : "")}¥{deltaCost / 10000.0:0.00} 万；仅含金属结构材料与制造涂装）";

        return new VehicleCostEstimateResult(
            RawMaterialCostRmb: Math.Round(rawTotal, 0),
            FabricationAndCoatingRmb: Math.Round(fabCost, 0),
            GalvanicHardwareRmb: galvanicCost,
            TotalEstimatedCostRmb: Math.Round(totalCost, 0),
            DeltaCostVsBaselineRmb: Math.Round(deltaCost, 0),
            MarginalCostPerKgSavedRmb: Math.Round(marginalRmbPerKg, 1),
            CompactSummary: summary);
    }

    private static VehicleMaterialCatalogDocument CreateFallbackCatalog() => new()
    {
        Materials = [new EngineeringMaterialSpec()],
        Presets = [new VehicleMaterialPreset()]
    };
}
