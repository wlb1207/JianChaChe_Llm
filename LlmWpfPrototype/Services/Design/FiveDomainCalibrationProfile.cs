using System.IO;
using System.Text.Json;

namespace LlmWpfPrototype.Services.Design;

public sealed class FiveDomainCalibrationProfile
{
    public int SchemaVersion { get; set; } = 1;
    public string CalibrationVersion { get; set; } = "stage2.5-calibrated-bc3";
    public string SolverSummary { get; set; } = string.Empty;
    public ModalFrequenciesProfile ModalFrequenciesHz { get; set; } = new();
    public MassCalibrationProfile MassCalibration { get; set; } = new();
    public List<string> EngineeringModelBoundaries { get; set; } = [];
    public BaselinePerformanceProfile Baseline { get; set; } = new();
    public List<DomainHealthCalibrationItem> Domains { get; set; } = [];
    public PortalHBeamAdvisoryProfile PortalHBeamAdvisory { get; set; } = new();
    public LocalPlateGuardProfile LocalPlateGuard { get; set; } = new();
    public List<EfficiencyMatrixItem> EfficiencyMatrix { get; set; } = [];
    public List<CalibratedScenarioItem> CalibratedScenarios { get; set; } = [];
}

public sealed class ModalFrequenciesProfile
{
    public double F1 { get; set; } = 1.271;
    public double F2 { get; set; } = 1.381;
    public double F3 { get; set; } = 2.238;
}

public sealed class MassCalibrationProfile
{
    public double SwTotalQ355bRawKg { get; set; } = 6534.57;
    public double SwSuspendedTargetKg { get; set; } = 5744.90;
    public double ApdlTrussSteelKg { get; set; } = 4473.70;
    public double ApdlWalkwayPlatesKg { get; set; } = 1113.95;
    public double ApdlTotalSuspendedKg { get; set; } = 5587.65;
    public double CalibrationDeltaPct { get; set; } = -2.74;
    public double Tier1ZeroInterferenceCoveragePct { get; set; } = 65.49;
    public double Tier1PlusTier2CoveragePct { get; set; } = 72.90;
}

public sealed class BaselinePerformanceProfile
{
    public double MassTotalKg { get; set; } = 5587.65;
    public double MassSteelKg { get; set; } = 4473.70;
    public double MassPlateKg { get; set; } = 1113.95;
    public double Lc1StressMpa { get; set; } = 85.37;
    public double Lc1EtaPct { get; set; } = 35.59;
    public double Lc1DeflectionMm { get; set; } = 10.421;
    public double Lc2StressMpa { get; set; } = 111.46;
    public double Lc2EtaPct { get; set; } = 42.08;
    public double Lc2DeflectionMm { get; set; } = 15.199;
    public double Lc2WindSwayMm { get; set; } = 14.435;
    public double Lc4StaticStressMpa { get; set; } = 94.68;
    public double Lc4EtaPct { get; set; } = 32.54;
    public double Lc5LiveDeflectionMm { get; set; } = 2.343;
    public double CantileverDeflectionLimitGbt3811Mm { get; set; } = VehicleModelBaselineProfile.NominalCantileverMm / 350.0;
    public double CantileverLiveDeflectionLimitJtt1430Mm { get; set; } = VehicleModelBaselineProfile.NominalCantileverMm / 400.0;
    public double AllowableComboAMpa { get; set; } = 239.9;
    public double AllowableComboBMpa { get; set; } = 264.9;
    public double AllowableComboCMpa { get; set; } = 291.0;
}

public sealed class DomainHealthCalibrationItem
{
    public string DomainId { get; set; } = string.Empty;
    public string Name { get; set; } = string.Empty;
    public string BaselineSpec { get; set; } = string.Empty;
    public double ApdlMassKg { get; set; }
    public double SwTier1MassKg { get; set; }
    public double MassSharePct { get; set; }
    public double Lc1StressMpa { get; set; }
    public double Lc2StressMpa { get; set; }
    public double EtaLc1Pct { get; set; }
    public double EtaLc2Pct { get; set; }
    public double MaxSlenderness { get; set; }
    public string SectionClass { get; set; } = "S1";
    public string CadMode { get; set; } = string.Empty;
}

public sealed class PortalHBeamAdvisoryProfile
{
    public string DomainId { get; set; } = "G5_PORTAL_HBEAM";
    public string Name { get; set; } = "固定门架 H150×150×10×7 主梁与立柱";
    public string CadPolicy { get; set; } = "AdvisoryOnly_Tier2";
    public string Note { get; set; } = string.Empty;
}

public sealed class LocalPlateGuardProfile
{
    public string StandardRef { get; set; } = string.Empty;
    public double SteelMinSafeThicknessMm { get; set; } = 3.5;
    public double SteelBlockedThicknessMm { get; set; } = 3.0;
    public string Steel4p0mmStressRangeMpa { get; set; } = "120~175";
    public string Steel3p5mmStressRangeMpa { get; set; } = "157~229";
    public string Steel3p0mmStressRangeMpa { get; set; } = "214~311";
    public string Al5052_5p0mmStressRangeMpa { get; set; } = "77~112";
}

public sealed class EfficiencyMatrixItem
{
    public string Tag { get; set; } = string.Empty;
    public string DomainId { get; set; } = string.Empty;
    public string ActionLabel { get; set; } = string.Empty;
    public string ParamDescription { get; set; } = string.Empty;
    public double DeltaMassKg { get; set; }
    public double? SwVerifiedDeltaMassKg { get; set; }
    public double EfLc1MmPer100Kg { get; set; }
    public double EfLc2MmPer100Kg { get; set; }
    public double EuzLc2MmPer100Kg { get; set; }
    public double EsLc1MpaPer100Kg { get; set; }
    public double EsLc2MpaPer100Kg { get; set; }
    public double Lc1StressMpa { get; set; }
    public double Lc1DeflectionMm { get; set; }
    public double Lc2StressMpa { get; set; }
    public double Lc2DeflectionMm { get; set; }
    public double Lc2WindSwayMm { get; set; }
}

public sealed class CalibratedScenarioItem
{
    public string Tag { get; set; } = string.Empty;
    public string Title { get; set; } = string.Empty;
    public string SpecSummary { get; set; } = string.Empty;
    public Dictionary<string, string> DomainSpecs { get; set; } = new(StringComparer.OrdinalIgnoreCase);
    public string CadTierBadge { get; set; } = string.Empty;
    public string MinCorrosionCompliance { get; set; } = "Moderate";
    public bool LocalPlateCheckPassed { get; set; } = true;
    public double MassTotalKg { get; set; }
    public double DeltaMassKg { get; set; }
    public double DeltaMassPct { get; set; }
    public double Lc1StressMpa { get; set; }
    public double Lc1EtaPct { get; set; }
    public double Lc1DeflectionMm { get; set; }
    public double Lc2StressMpa { get; set; }
    public double Lc2EtaPct { get; set; }
    public double Lc2DeflectionMm { get; set; }
    public double Lc2WindSwayMm { get; set; }
    public double Lc4StaticStressMpa { get; set; }
    public double Lc4EtaPct { get; set; }
    public double Lc5LiveDeflectionMm { get; set; }
    public string EngineeringNotes { get; set; } = string.Empty;
}

/// <summary>
/// Timestamp-cached loader for Config/five-domain-design-calibration.json.
/// </summary>
public static class FiveDomainCalibrationProfileLoader
{
    private const string ConfigFileName = "five-domain-design-calibration.json";

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNameCaseInsensitive = true,
        ReadCommentHandling = JsonCommentHandling.Skip,
        AllowTrailingCommas = true
    };

    private static readonly object Sync = new();
    private static string? _cachedPath;
    private static DateTime _cachedWriteTimeUtc;
    private static FiveDomainCalibrationProfile? _cachedProfile;

    public static FiveDomainCalibrationProfile Load(string? explicitPath = null)
    {
        var path = ResolveProfilePath(explicitPath);
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            return new FiveDomainCalibrationProfile();
        }

        try
        {
            var writeTime = File.GetLastWriteTimeUtc(path);
            lock (Sync)
            {
                if (_cachedProfile is not null &&
                    string.Equals(_cachedPath, path, StringComparison.OrdinalIgnoreCase) &&
                    _cachedWriteTimeUtc == writeTime)
                {
                    return _cachedProfile;
                }

                var raw = File.ReadAllText(path);
                var parsed = JsonSerializer.Deserialize<FiveDomainCalibrationProfile>(raw, JsonOptions)
                             ?? new FiveDomainCalibrationProfile();
                parsed.ModalFrequenciesHz ??= new();
                parsed.MassCalibration ??= new();
                parsed.Baseline ??= new();
                parsed.Domains ??= [];
                parsed.PortalHBeamAdvisory ??= new();
                parsed.LocalPlateGuard ??= new();
                parsed.EfficiencyMatrix ??= [];
                parsed.CalibratedScenarios ??= [];
                parsed.EngineeringModelBoundaries ??= [];

                _cachedPath = path;
                _cachedWriteTimeUtc = writeTime;
                _cachedProfile = parsed;
                return parsed;
            }
        }
        catch
        {
            return new FiveDomainCalibrationProfile();
        }
    }

    public static string? ResolveProfilePath(string? explicitPath = null)
    {
        if (!string.IsNullOrWhiteSpace(explicitPath))
        {
            return explicitPath;
        }

        var appBaseCandidate = Path.Combine(AppContext.BaseDirectory, "Config", ConfigFileName);
        if (File.Exists(appBaseCandidate))
        {
            return appBaseCandidate;
        }

        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        for (var i = 0; i < 6 && dir is not null; i++, dir = dir.Parent)
        {
            var direct = Path.Combine(dir.FullName, "Config", ConfigFileName);
            if (File.Exists(direct))
            {
                return direct;
            }

            var nested = Path.Combine(dir.FullName, "LlmWpfPrototype", "Config", ConfigFileName);
            if (File.Exists(nested))
            {
                return nested;
            }
        }

        return null;
    }
}
