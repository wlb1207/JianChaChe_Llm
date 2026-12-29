using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services.Database;

public sealed class EngineeringDbSummary
{
    public int TotalSamples { get; set; }
    public int Pure4DSamples { get; set; }
    public int LegacyBeamSamples { get; set; }
    public int CompliantSamples { get; set; }
    public int NonCompliantSamples { get; set; }
    public int CalibrationSamples { get; set; }
    public int BackfillSamples { get; set; }
    public int LiveSamples { get; set; }
    public int LhsSamples { get; set; }
    public int FatigueHotspotRows { get; set; }
    public int CalibrationLogCount { get; set; }
    public double MeanMassErrPct { get; set; }
    public double MeanLc2StressErrPct { get; set; }
    public double MeanLc2DeflErrPct { get; set; }
    public int CaseCount { get; set; }
    public int LegacyArchiveCaseCount { get; set; }
    public int OfficialReleaseCaseCount => 0;
    [System.Text.Json.Serialization.JsonPropertyName("engineering_release")]
    public bool EngineeringRelease => false;
    public int TrajectoryCount { get; set; }
    public int RoundCount { get; set; }
    public int CadSyncCount { get; set; }
    public int MaterialCount { get; set; }
    public int StandardSectionCount { get; set; }
    public int CadPartCount { get; set; }
    public int CacheHitCount { get; set; }
    public string DbFilePath { get; set; } = string.Empty;
    public double DbFileSizeKb { get; set; }
}

public sealed class FeaSampleRecord
{
    public long Id { get; set; }
    public string ParamFingerprint { get; set; } = string.Empty;
    public string SourceKind { get; set; } = "ansys_live";
    public string ProjectId { get; set; } = string.Empty;
    public string CaseLabel { get; set; } = string.Empty;
    public string SchemeLabel { get; set; } = string.Empty;
    public string ScenarioTag { get; set; } = string.Empty;
    public string TemplateSha256 { get; set; } = string.Empty;

    // 17 geometric parameters
    public decimal UpperB { get; set; } = 70m;
    public decimal UpperH { get; set; } = 70m;
    public decimal UpperT { get; set; } = 5m;
    public decimal LowerB { get; set; } = 70m;
    public decimal LowerH { get; set; } = 70m;
    public decimal LowerT { get; set; } = 5m;
    public decimal Col70T { get; set; } = 5m;
    public decimal WebT { get; set; } = 5m;
    public decimal TowerT { get; set; } = 5m;
    public decimal PlateMidT { get; set; } = 4m;
    public decimal PlateIncT { get; set; } = 4m;
    public decimal PlateKickT { get; set; } = 4m;
    public decimal PortalTf { get; set; } = 7m;
    public decimal PortalTw { get; set; } = 10m;
    public decimal GuardrailB { get; set; } = 30m;
    public decimal GuardrailT { get; set; } = 3m;
    public decimal FlangeT { get; set; } = 20m;

    // 4 zone materials + load / environment boundary
    public string TrussMaterialCode { get; set; } = "Q355B";
    public string PortalMaterialCode { get; set; } = "Q355B";
    public string GuardrailMaterialCode { get; set; } = "Q355B";
    public string PlateMaterialCode { get; set; } = "Q355B";
    public double PlateMatRatio { get; set; } = 1.0;
    public double RatedLiveLoadKg { get; set; } = 1600.0;
    public double WindPressurePa { get; set; } = 125.0;
    public double StandingLoadN { get; set; } = 3500.0;
    public CorrosionEnvironmentLevel CorrosionLevel { get; set; } = CorrosionEnvironmentLevel.Moderate;
    public string FatigueWorkClass { get; set; } = "E4";

    // Mass & static responses
    public double MassTotalKg { get; set; }
    public double DeltaMassKg { get; set; }
    public double DeltaMassPct { get; set; }
    public double MassSteelKg { get; set; }
    public double MassPlateKg { get; set; }
    public double MassPortalKg { get; set; }
    public double MassGuardrailKg { get; set; }
    public double MassVehicleKg { get; set; }
    public double Lc1StressMpa { get; set; }
    public double Lc1EtaPct { get; set; }
    public double Lc1DeflectionMm { get; set; }
    public double Lc2StressMpa { get; set; }
    public double Lc2EtaPct { get; set; }
    public double Lc2DeflectionMm { get; set; }
    public double Lc2WindSwayMm { get; set; }
    public double Lc3StressMpa { get; set; }
    public double Lc3DeflectionMm { get; set; }
    public double Lc4StressMpa { get; set; }
    public double Lc4EtaPct { get; set; }
    public double Lc4DeflectionMm { get; set; }
    public double Lc5LiveDeflectionMm { get; set; }

    // Per-domain stresses
    public double Lc1G1StressMpa { get; set; }
    public double Lc1G2StressMpa { get; set; }
    public double Lc1G2CStressMpa { get; set; }
    public double Lc1G3StressMpa { get; set; }
    public double Lc1G4StressMpa { get; set; }
    public double Lc2G1StressMpa { get; set; }
    public double Lc2G2StressMpa { get; set; }
    public double Lc2G2CStressMpa { get; set; }
    public double Lc2G3StressMpa { get; set; }
    public double Lc2G4StressMpa { get; set; }
    public double PortalStressLc1Mpa { get; set; }
    public double PortalStressLc2Mpa { get; set; }
    public double PortalStressLc4Mpa { get; set; }

    // SHELL181 walkway LC7 responses
    public int ShellElementCount { get; set; }
    public double ShellMassKg { get; set; }
    public double ShellAllowableMpa { get; set; }
    public double ShellLc1P35StressMpa { get; set; }
    public double ShellLc7P35StressMpa { get; set; }
    public double ShellLc7P35WrelMm { get; set; }
    public double ShellLc7P17StressMpa { get; set; }
    public double ShellLc7P17WrelMm { get; set; }
    public double ShellLc7P11StressMpa { get; set; }
    public double ShellLc7P18StressMpa { get; set; }
    public double ShellLc7P16StressMpa { get; set; }
    public bool ShellLc7Passed { get; set; } = true;

    // Modal, fatigue, safety & cost
    public double ModalF1Hz { get; set; }
    public double ModalF2Hz { get; set; }
    public double ModalF3Hz { get; set; }
    public double FatigueMinK3 { get; set; }
    public double FatigueMinK4 { get; set; }
    public double FatigueMaxDeltaSigmaMpa { get; set; }
    public string FatigueControllingDomain { get; set; } = string.Empty;
    public double OverturningK1 { get; set; }
    public double OverturningK2 { get; set; }
    public double LightRailReactionKn { get; set; }
    public double BucklingG2EtaPct { get; set; }
    public double BucklingG3EtaPct { get; set; }
    public bool WholeVehicleSafetyPassed { get; set; } = true;
    public double EstimatedVehicleCostRmb { get; set; }

    // Verdict & metadata
    public bool CompliancePassed { get; set; }
    public string ComplianceVerdict { get; set; } = string.Empty;
    public long ElapsedMs { get; set; }
    public string CaseDirectory { get; set; } = string.Empty;
    public string ContourDispPath { get; set; } = string.Empty;
    public string ContourStressPath { get; set; } = string.Empty;
    public string ContourWalkwayLc7Path { get; set; } = string.Empty;
    public DateTime CreatedAtUtc { get; set; } = DateTime.UtcNow;

    public FiveDomainParameterTarget ToParameterTarget() => new(
        UpperB: UpperB,
        UpperH: UpperH,
        UpperT: UpperT,
        LowerB: LowerB,
        LowerH: LowerH,
        LowerT: LowerT,
        Col70T: Col70T,
        WebT: WebT,
        TowerT: TowerT,
        PlateMidT: PlateMidT,
        PlateIncT: PlateIncT,
        PlateMatRatio: PlateMatRatio,
        RatedLiveLoadKg: RatedLiveLoadKg,
        PortalTf: PortalTf,
        PortalTw: PortalTw,
        GuardrailT: GuardrailT,
        FlangeT: FlangeT,
        TrussMaterialCode: TrussMaterialCode,
        PortalMaterialCode: PortalMaterialCode,
        GuardrailMaterialCode: GuardrailMaterialCode,
        PlateMaterialCode: PlateMaterialCode,
        GuardrailB: GuardrailB,
        WindPressurePa: WindPressurePa,
        PlateKickT: PlateKickT,
        StandingLoadN: StandingLoadN);

    public string CompactSpecLine =>
        $"G1 {UpperB:0.#}×{UpperH:0.#}×{UpperT:0.#} · G2 {LowerB:0.#}×{LowerH:0.#}×{LowerT:0.#} · 腹/塔 {WebT:0.#}/{TowerT:0.#} · 走道 {PlateMidT:0.#}/{PlateIncT:0.#}/{PlateKickT:0.#}({PlateMaterialCode})";

    public string CompactMetricsLine =>
        $"重 {MassTotalKg:0.0} kg · LC2 {Lc2StressMpa:0.0} MPa / {Lc2DeflectionMm:0.00} mm · 活载 {RatedLiveLoadKg:0} kg · 风 {WindPressurePa:0} Pa";
}

public sealed class FeaFatigueHotspotRecord
{
    public long Id { get; set; }
    public long SampleId { get; set; }
    public string DomainId { get; set; } = string.Empty;
    public string DomainName { get; set; } = string.Empty;
    public int ControllingElementId { get; set; }
    public string ControllingLocationMm { get; set; } = string.Empty;
    public double SigmaMinMpa { get; set; }
    public double SigmaMaxMpa { get; set; }
    public double DeltaSigmaMpa { get; set; }
    public double StressRatioR { get; set; }
    public double SafetyFactorK3 { get; set; }
    public double SafetyFactorK4 { get; set; }
    public string LifeTextK4 { get; set; } = string.Empty;
}

public sealed class DesignCaseRecord
{
    public long Id { get; set; }
    public string CaseCode { get; set; } = string.Empty;
    public string Title { get; set; } = string.Empty;
    public string SceneTags { get; set; } = string.Empty;
    public string ProjectId { get; set; } = string.Empty;
    public string ReleaseTag { get; set; } = string.Empty;
    public long? FeaSampleId { get; set; }
    // Historical SQLite metadata is retained for traceability, never as current approval.
    public bool HasLegacyArchiveFlag { get; internal set; }
    public bool IsOfficialRelease => false;
    [System.Text.Json.Serialization.JsonPropertyName("engineering_release")]
    public bool EngineeringRelease => false;
    public int GatesPassedCount { get; set; }
    public double SwMassDeltaPct { get; set; }
    public string WordReportPath { get; set; } = string.Empty;
    public string DwgBinderPath { get; set; } = string.Empty;
    public string Notes { get; set; } = string.Empty;
    public DateTime CreatedAtUtc { get; set; } = DateTime.UtcNow;
}

public sealed class SurrogateCalibrationLogRecord
{
    public long Id { get; set; }
    public long SampleId { get; set; }
    public int TrainingSampleCount { get; set; }
    public string TrussMaterialCode { get; set; } = "Q355B";
    public double PredMassKg { get; set; }
    public double ActualMassKg { get; set; }
    public double PredLc2StressMpa { get; set; }
    public double ActualLc2StressMpa { get; set; }
    public double PredLc2DeflMm { get; set; }
    public double ActualLc2DeflMm { get; set; }
    public double PredLc7StressMpa { get; set; }
    public double ActualLc7StressMpa { get; set; }
    public double ErrMassPct { get; set; }
    public double ErrLc2StressPct { get; set; }
    public double ErrLc2DeflPct { get; set; }
    public double ErrLc7Pct { get; set; }
    public DateTime CreatedAtUtc { get; set; } = DateTime.UtcNow;
}

public sealed class CadSyncAuditRecord
{
    public long Id { get; set; }
    public string ProjectId { get; set; } = string.Empty;
    public string SchemeLabel { get; set; } = string.Empty;
    public int AffectedParts { get; set; }
    public int AffectedDims { get; set; }
    public bool Succeeded { get; set; }
    public bool RolledBack { get; set; }
    public double SwMassKg { get; set; }
    public double ApdlMassKg { get; set; }
    public double MassDeltaPct { get; set; }
    public int RebuildErrors { get; set; }
    public int RebuildWarnings { get; set; }
    public long ElapsedMs { get; set; }
    public DateTime CreatedAtUtc { get; set; } = DateTime.UtcNow;
}

public sealed class FeaSampleQueryFilter
{
    public string MaterialFilter { get; set; } = "全部";
    public string SourceKindFilter { get; set; } = "全部";
    public bool CompliantOnly { get; set; }
    public bool Pure4DOnly { get; set; }
    public double? MinLiveLoadKg { get; set; }
    public double? MaxLiveLoadKg { get; set; }
    public double? MinWindPa { get; set; }
    public string SearchKeyword { get; set; } = string.Empty;
    public int Limit { get; set; } = 80;
}

public sealed record CbrCaseMatch(
    FeaSampleRecord Sample,
    DesignCaseRecord? CaseMeta,
    double SimilarityPct,
    string MatchRationale);

public sealed record ReActExperienceMemoryResult(
    IReadOnlyList<CbrCaseMatch> PositiveBenchmarks,
    IReadOnlyList<string> NegativeLessons,
    string PromptBlock);

public sealed record BackfillSummaryResult(
    int CalibrationAdded,
    int LocalRunsAdded,
    int SkippedExisting,
    int TotalSamplesAfter,
    string Message);

public sealed record ResearchCsvExportResult(
    string OutputDirectory,
    IReadOnlyList<string> ExportedFiles,
    int TotalRowsExported)
{
    [System.Text.Json.Serialization.JsonPropertyName("engineering_release")]
    public bool EngineeringRelease => false;
}
