using System.Text.Json;
using System.Text.Json.Serialization;

namespace LlmWpfPrototype.Models;

public sealed record M4DesignRequest(double SpanM, int RailCount)
{
    public string Name { get; init; } = "桥梁检查车";
    public string Section { get; init; } = "box";
    public string? DxfPath { get; init; }
    public string? PdfPath { get; init; }
    public double? SoffitClearanceMm { get; init; }
    public int? SearchBudget { get; init; }
    [JsonIgnore] internal bool RequiresConfirmation { get; init; }
    public double[][]? Polyline { get; init; }
    public double[][][]? Obstacles { get; init; }
    public double[]? RailSeatsMm { get; init; }
    public JsonElement? Envelope { get; init; }
    public IReadOnlyDictionary<string, double>? Weights { get; init; }
    public string? SteeringText { get; init; }
    public string? SurrogateEventsPath { get; init; }
    // Omit the disabled switch so legacy UniversalDesignRequest constructors still work.
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)]
    public bool BlindIsolation { get; init; }
    public string? PersistentStorePath { get; init; }
    // Omitting both event sources makes the facade load the historical default stream.
    public JsonElement[]? EvolutionEvents => BlindIsolation ? [] : null;
    public string? BraceTopology { get; init; }
    public string? FramingMode { get; init; }
    public string? PortalStays { get; init; }
    public IReadOnlyDictionary<string, string>? MaterialZones { get; init; }
    public bool CustomAngleMode { get; init; }
    public double RatedKn { get; init; } = 15;
    public double? OperatingLoadKn { get; init; }
    public double WindPa { get; init; } = 200;
    public double ParkPa { get; init; } = 800;
    public double WheelLimitKn { get; init; } = 38;
    public double SlopePct { get; init; }
    public bool InterfaceLock => true;
    [JsonPropertyName("engineering_release")] public bool EngineeringRelease => false;
}

public abstract record M4Response
{
    [JsonRequired, JsonPropertyName("engineering_release")]
    public bool EngineeringRelease
    {
        get => false;
        init { if (value) throw new JsonException("研究级记录不允许工程放行。"); }
    }
    // The original JSON, including numbers and unknown future fields, must survive a round trip.
    [JsonIgnore] public JsonElement Raw { get; internal set; }
}

public sealed record CadSupportDomainVerdict : M4Response
{
    public required bool SupportedBySwCompiler { get; init; }
    public required bool RequiresLiveSwReadback { get; init; }
    public required string Reason { get; init; }
    public required string FramingMode { get; init; }
    public required string PortalStays { get; init; }
    public required Dictionary<string, string> WebTopology { get; init; }
    public required Dictionary<string, string> MaterialZones { get; init; }
    public required string[] UnsupportedFeatures { get; init; }
    public string? StructuralGraphSha256 { get; init; }
    [JsonIgnore] public string Explanation => SupportedBySwCompiler
        ? "支持编译 CAD 清单，原生装配仍须关闭重开回读。"
        : UnsupportedFeatures.Any(s => s.StartsWith("custom_angle_mode:", StringComparison.Ordinal))
            ? "连续自定义倾角尚无受控节点映射。请恢复锁定倾角后再编译 CAD 或导出。"
            : "当前编译器不支持 " + Services.ResearchScope.NeutralText(string.Join("、", UnsupportedFeatures));
}

public sealed record M4SectionPreview(JsonElement Envelope, string? Svg,
    IReadOnlyDictionary<string, string>? Paths) : M4Response
{
    public string? ParseMode { get; init; }
    public M4SectionDraft? PdfSectionDraft { get; init; }
    public M4SectionDraft? DxfSectionDraft { get; init; }
}

// A recognition result carries no authority to start design, even if loaded from a saved file.
public sealed record M4SectionDraft
{
    public string? ParseMode { get; init; }
    public string? Status { get; init; }
    public string? ErrorCode { get; init; }
    public bool RequiresManualPolygon { get; init; }
    public double? SpanM { get; init; }
    public double? SoffitClearanceMm { get; init; }
    public int? RailCount { get; init; }
    public double[]? RailSeatsMm { get; init; }
    public double[][]? Polyline { get; init; }
    [JsonConverter(typeof(M4ObstaclePolygonsConverter))]
    public double[][][]? Obstacles { get; init; }
    public int? ObstacleCount { get; init; }
    [JsonIgnore] public bool UsesClearanceMinimum { get; init; }
}

// Survey files may attach labels to individual polygons. Only the reviewed vertices enter the request.
internal sealed class M4ObstaclePolygonsConverter : JsonConverter<double[][][]>
{
    internal static double[][][] FromElement(JsonElement obstacles)
    {
        if (obstacles.ValueKind != JsonValueKind.Array) throw new JsonException("障碍物需按多边形数组填写。");
        return obstacles.EnumerateArray().Select(item =>
        {
            var polygon = item;
            if (item.ValueKind == JsonValueKind.Object && !item.TryGetProperty("vertices_mm", out polygon) &&
                !item.TryGetProperty("vertices", out polygon) && !item.TryGetProperty("polyline", out polygon))
                throw new JsonException("障碍物缺少多边形坐标。");
            return polygon.Deserialize<double[][]>() ?? throw new JsonException("障碍物坐标不能为空。");
        }).ToArray();
    }

    public override double[][][] Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options)
    {
        using var doc = JsonDocument.ParseValue(ref reader);
        return FromElement(doc.RootElement);
    }

    public override void Write(Utf8JsonWriter writer, double[][][] value, JsonSerializerOptions options)
        => JsonSerializer.Serialize(writer, value, options);
}

public sealed record M4DualAssemblyPaths
{
    public bool? PlannedOnly { get; init; }
    public bool? BomExcludedRef { get; init; }
    public string? PureSldasm { get; init; }
    public string? BridgeSceneSldasm { get; init; }
    public string? InspectionHtml { get; init; }
    public double? PureSelfInterferenceMm3 { get; init; }
    public double? VehicleBridgeInterferenceMm3 { get; init; }
    public double? VehicleVsBridgeInterferenceMm3 { get; init; }
    public int? AddMate5Count { get; init; }
    public JsonElement? FixedPerDoc { get; init; }
}

public abstract record M4ArtifactResponse : M4Response
{
    public M4DualAssemblyPaths? DualAssemblyPaths { get; init; }
    // Some receipts report verification counts alongside the path block.
    public double? PureSelfInterferenceMm3 { get; init; }
    public double? VehicleBridgeInterferenceMm3 { get; init; }
    public double? VehicleVsBridgeInterferenceMm3 { get; init; }
    public int? AddMate5Count { get; init; }
    public JsonElement? FixedPerDoc { get; init; }

    [JsonIgnore] public M4DualAssemblyPaths? AssemblyEvidence
    {
        get
        {
            if (DualAssemblyPaths is null && PureSelfInterferenceMm3 is null && VehicleBridgeInterferenceMm3 is null && VehicleVsBridgeInterferenceMm3 is null &&
                AddMate5Count is null && FixedPerDoc is null) return null;
            var paths = DualAssemblyPaths ?? new M4DualAssemblyPaths();
            return paths with
            {
                PureSelfInterferenceMm3 = paths.PureSelfInterferenceMm3 ?? PureSelfInterferenceMm3,
                VehicleBridgeInterferenceMm3 = paths.VehicleBridgeInterferenceMm3 ?? paths.VehicleVsBridgeInterferenceMm3 ??
                    VehicleBridgeInterferenceMm3 ?? VehicleVsBridgeInterferenceMm3,
                AddMate5Count = paths.AddMate5Count ?? AddMate5Count,
                FixedPerDoc = paths.FixedPerDoc ?? FixedPerDoc
            };
        }
    }
}

public sealed record M4SearchMetrics(double? BroadbandPeak, double? StressMpa, double? LambdaCr, double? MassKg)
{
    [JsonPropertyName("broadband_acc_2pct")] public double? BroadbandAcc2pct { get; init; }
    [JsonPropertyName("broadband_z_acc_2pct")] public double? BroadbandZAcc2pct { get; init; }
    public double? MaxStressMpa { get; init; }
    public double? BucklingLambda { get; init; }
}

public sealed record M4SkillQuery(int? AvailableCards, int? SuppressedBoundaries);

public sealed record M4SearchRound
{
    public M4SkillQuery? SkillQuery { get; init; }
    public int? RoundIndex { get; init; }
    public int? Round { get; init; }
    public string? FailureRegime { get; init; }
    public string? PhysicalFailureRegime { get; init; }
    public string? Regime { get; init; }
    public JsonElement? TopologicalRewrite { get; init; }
    public JsonElement? AppliedRewrite { get; init; }
    public JsonElement? Rewrite { get; init; }
    public string? OperatorApplied { get; init; }
    public JsonElement? CausalSkill { get; init; }
    public string? SkillId { get; init; }
    public string? SurrogateAction { get; init; }
    public M4SearchMetrics? BeforeMetrics { get; init; }
    public M4SearchMetrics? AfterMetrics { get; init; }
    public M4SearchMetrics? MetricsBefore { get; init; }
    public M4SearchMetrics? MetricsAfter { get; init; }
    public M4SearchMetrics? Before { get; init; }
    public M4SearchMetrics? After { get; init; }
}

public sealed record M4TelemetryPoint(string EventId, double Before, double After);
public sealed record EvolutionPanelState : M4Response
{
    public int? PersistentSampleCount { get; init; }
    public int? CausalSkillCardCount { get; init; }
    public int? BreakerBoundaryCount { get; init; }
    public required string OverallStatus { get; init; }
    public required string Source { get; init; }
    public required string EventsSha256 { get; init; }
    public required int AcceptedCount { get; init; }
    public required int RejectedCount { get; init; }
    public double? MeanSigmaBefore { get; init; }
    public double? MeanSigmaAfter { get; init; }
    public double? MeanSigmaReductionPct { get; init; }
    public double? MeanMaeBefore { get; init; }
    public double? MeanMaeAfter { get; init; }
    public double? MeanMaeReductionPct { get; init; }
    public required M4TelemetryPoint[] HeldoutMaeCurve { get; init; }
    public required M4TelemetryPoint[] SigmaCurve { get; init; }
}

public sealed record SteeringDiffCard : M4Response
{
    public string[]? UnrecognizedClauses { get; init; }
    public bool HasUnrecognizedClauses { get; init; }
    public string? Status { get; init; }
    public bool? AutoRedesignedOnSteer { get; init; }
    public required string DecisionStatus { get; init; }
    public string? SelectedDesignId { get; init; }
    public required string BaselineDesignId { get; init; }
    public required int EvaluatedCandidateCount { get; init; }
    public required int CompliantCandidateCount { get; init; }
    public required string[] ChangedZones { get; init; }
    public required string[] PreservedLockedZones { get; init; }
    public required Dictionary<string, double> MetricDeltas { get; init; }
    public required Dictionary<string, string[]> RejectedCandidateReasons { get; init; }
    public required Dictionary<string, double> ObjectiveWeights { get; init; }
    public required JsonElement[] Conflicts { get; init; }
    public required JsonElement ZoneDiff { get; init; }
}

public sealed record M4Screen(string Action, double PSafe, double NormalizedSigma, int BankSize) : M4Response
{
    public bool? BlindIsolation { get; init; }
    public bool? PersistenceEnabled { get; init; }
    public int? RestoredObservations { get; init; }
}
public sealed record M4ReactionCase(string Label, string Boundary, double SettlementMm,
    double[] RailKn, double[] SeatKn, string? OverturningGroup, double? OverturningFactor,
    double MaxResidualErrorKn);

public sealed record M4ReactionGate(bool Passed, int States, Dictionary<string, double> Values,
    Dictionary<string, double> Limits, M4ReactionCase[] Cases, int RailCount,
    bool EquilibriumChecked, double MaxResidualErrorKn) : M4Response
{
    // Fail closed even if a damaged transport retains a true aggregate flag.
    [JsonIgnore] public bool Complete
    {
        get
        {
            if (!Passed || !EquilibriumChecked || RailCount is < 2 or > 4 || States < 1 ||
                Cases is null || Cases.Length != States || MaxResidualErrorKn is < 0 or > 1e-5 ||
                Limits is null || Values is null) return false;
            var labels = new HashSet<string>(StringComparer.Ordinal);
            var counts = new Dictionary<double, int>();
            var largestResidual = 0.0;
            var minima = new Dictionary<string, double>
            {
                ["rail_kn"] = double.PositiveInfinity, ["seat_kn"] = double.PositiveInfinity,
                ["k_nom"] = double.PositiveInfinity, ["k_105"] = double.PositiveInfinity,
                ["k_park"] = double.PositiveInfinity
            };
            foreach (var row in Cases)
            {
                if (row is null || string.IsNullOrEmpty(row.Label) || !labels.Add(row.Label) ||
                    row.RailKn?.Length != RailCount || row.SeatKn?.Length != 2 * RailCount ||
                    row.MaxResidualErrorKn < 0 || row.MaxResidualErrorKn > MaxResidualErrorKn)
                    return false;
                if (row.SettlementMm is not (0 or -0.4 or 0.4) || row.Boundary is not ("walking" or "braking") ||
                    !double.IsFinite(row.MaxResidualErrorKn)) return false;
                counts[row.SettlementMm] = counts.GetValueOrDefault(row.SettlementMm) + 1;
                largestResidual = Math.Max(largestResidual, row.MaxResidualErrorKn);
                for (var i = 0; i < RailCount; i++)
                {
                    var left = row.SeatKn[2 * i];
                    var right = row.SeatKn[2 * i + 1];
                    var rail = row.RailKn[i];
                    if (!(left > 0 && right > 0 && rail >= 6 && Math.Abs(rail - left - right) <= 1e-6))
                        return false;
                    minima["rail_kn"] = Math.Min(minima["rail_kn"], rail);
                    minima["seat_kn"] = Math.Min(minima["seat_kn"], Math.Min(left, right));
                }
                if (row.OverturningGroup is not { } group) continue;
                if (group is not ("k_nom" or "k_105" or "k_park") ||
                    row.OverturningFactor is not double factor || !Limits.TryGetValue(group, out var limit) ||
                    !double.IsFinite(factor) || !(limit >= (group == "k_park" ? 1.25 : 1.5)) ||
                    factor < limit) return false;
                minima[group] = Math.Min(minima[group], factor);
            }
            return counts.Count == 3 && counts.Values.All(count => count * 3 == States) &&
                largestResidual == MaxResidualErrorKn && Limits.GetValueOrDefault("rail_kn") == 6 &&
                Limits.TryGetValue("seat_kn", out var seatLimit) && seatLimit == 0 && minima.All(kv =>
                Values.TryGetValue(kv.Key, out var value) && Math.Abs(kv.Value - value) <= 1e-5);
        }
    }
}
public sealed record M4Candidate(string DesignId, bool HardGatesPassed,
    Dictionary<string, double?> Metrics, string[] Failures, M4Screen SurrogateScreen,
    M4ReactionGate ReactionGate, JsonElement Zones, Dictionary<string, bool> HardGates) : M4Response
{
    [JsonIgnore] public bool Verified => HardGatesPassed && Failures is { Length: 0 } &&
        HardGates is { Count: > 0 } && HardGates.Values.All(passed => passed) &&
        HardGates.ContainsKey("reactions_and_overturning") && HardGates.ContainsKey("full_physics") &&
        HardGates.ContainsKey("signed_buckling") && HardGates.ContainsKey("broadband") &&
        HardGates.ContainsKey("cad_preflight") && HardGates.ContainsKey("dfm") &&
        HardGates.ContainsKey("zero_clash") && HardGates.ContainsKey("strength") &&
        HardGates.ContainsKey("solver_converged") && ReactionGate is { Complete: true } &&
        Metrics.GetValueOrDefault("states") == ReactionGate.States;
}

public sealed record M4UniversalDesign : M4ArtifactResponse
{
    [JsonIgnore] internal bool LegacyBudgetIgnored { get; init; }
    public M4SearchRound[]? SearchRounds { get; init; } = [];
    public bool? AutoRedesignedOnSteer { get; init; }
    public M4SectionDraft? PdfSectionDraft { get; init; }
    public required string DecisionStatus { get; init; }
    public required string ResponseSha256 { get; init; }
    public required CadSupportDomainVerdict CadSupportDomain { get; init; }
    public required EvolutionPanelState EvolutionPanel { get; init; }
    public required M4Candidate[] Candidates { get; init; }
    public required JsonElement[] CompilationFailures { get; init; }
    public required JsonElement Envelope { get; init; }
    public string? SelectedDesignId { get; init; }
    public M4Candidate? Selected { get; init; }
    public M4ReactionGate? ReactionGate { get; init; }
    public M4Screen? SurrogateScreen { get; init; }
    public SteeringDiffCard? SteeringDiffCard { get; init; }
    public JsonElement? Provenance { get; init; }
    public string? Reason { get; init; }
    public string? StructuralGraphSha256 { get; init; }
    public string? GeometrySha256 { get; init; }
    public string? PhysicsSha256 { get; init; }
    public string? EvidenceSha256 { get; init; }
    [JsonIgnore] public bool Ready => DecisionStatus == "READY" &&
        CadSupportDomain.SupportedBySwCompiler && Selected is { Verified: true } &&
        SelectedDesignId == Selected.DesignId && ReactionGate is { Complete: true } gate &&
        gate.States == Selected.ReactionGate.States && gate.RailCount == Selected.ReactionGate.RailCount &&
        SurrogateScreen is { BankSize: > 0 } && Selected.SurrogateScreen == SurrogateScreen &&
        Candidates.Any(c => c.DesignId == SelectedDesignId && c.Verified) &&
        Envelope.TryGetProperty("rails", out var rails) && rails.GetInt32() == gate.RailCount &&
        Matches("structural_graph_sha256", StructuralGraphSha256) && Matches("geometry_sha256", GeometrySha256) &&
        Matches("physics_sha256", PhysicsSha256) && Matches("evidence_sha256", EvidenceSha256);

    private bool Matches(string key, string? hash) => hash is { Length: 64 } && hash.All(Uri.IsHexDigit) &&
        Provenance is { ValueKind: JsonValueKind.Object } p && p.TryGetProperty(key, out var field) &&
        field.GetString() == hash;
}

public sealed record M4SteeringResult(SteeringDiffCard? SteeringDiffCard,
    JsonElement FacadeRequestPatch, M4UniversalDesign? Design) : M4ArtifactResponse
{
    public string[]? UnrecognizedClauses { get; init; }
    public bool HasUnrecognizedClauses { get; init; }
    public string? Status { get; init; }
    public string? DecisionStatus { get; init; }
    public bool? AutoRedesignedOnSteer { get; init; }
    public M4SearchRound[]? SearchRounds { get; init; }
}

internal sealed record M4ClauseWarning(bool Present, string[] Clauses, bool Rejected)
{
    // Read only the current turn. Earlier warnings in steering_history must not be replayed.
    internal static M4ClauseWarning Read(JsonElement turn)
    {
        var flagged = false;
        var rejected = false;
        var clauses = new List<string>();
        void Inspect(JsonElement node)
        {
            if (node.ValueKind != JsonValueKind.Object) return;
            foreach (var field in node.EnumerateObject())
            {
                var value = field.Value;
                switch (field.Name)
                {
                    case "unrecognized_clauses" when value.ValueKind == JsonValueKind.Array:
                        foreach (var clause in value.EnumerateArray())
                            if (clause.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(clause.GetString()))
                                clauses.Add(clause.GetString()!.Trim());
                        break;
                    case "has_unrecognized_clauses":
                        flagged |= value.ValueKind == JsonValueKind.True;
                        break;
                    case "status" or "decision_status" or "error_code" or "error_type" or "error":
                        rejected |= value.ValueKind == JsonValueKind.String && value.ValueEquals("UNRECOGNIZED_CLAUSES");
                        break;
                    case "steering_contract" or "steering_diff_card" or "design":
                        Inspect(value);
                        break;
                }
            }
        }
        Inspect(turn);
        return new(rejected || flagged || clauses.Count > 0, clauses.Distinct(StringComparer.Ordinal).ToArray(), rejected);
    }
}
public sealed record M4ReplayVerdict(bool Verified, bool ProvenanceChainValid, bool ManifestSealValid,
    bool NonReleaseValid, int FilesChecked, int FilesValid, string[] Errors) : M4Response;
public sealed record M4DeliveryBundle(string DesignId, int BomLines, Dictionary<string, string> Paths,
    M4ReplayVerdict Replay) : M4ArtifactResponse
{
    public M4NormContractResponse? NormContract { get; init; }
    public M4FactoryChecksSummary? FactoryChecks { get; init; }
    public M4ManufacturingPackSummary? ManufacturingPack { get; init; }
}

// Wind speed and the target headroom belong to adjudication only. The design
// request carries pressures and a separately reviewed section envelope.
public sealed record M4NormAdjudicationRequest([property: JsonRequired] double SpanM = 35.4,
    [property: JsonRequired] int RailCount = 3)
{
    [JsonRequired, JsonPropertyName("work_wind_m_s")] public double WorkWindMS { get; init; } = 13.8;
    [JsonRequired, JsonPropertyName("park_wind_m_s")] public double ParkWindMS { get; init; } = 30;
    [JsonRequired] public string CorrosionEnv { get; init; } = "inland";
    // Newer V4 receipts retain the selected ISO class alongside the project profile.
    public string? IsoClass { get; init; }
    internal static string? CorrosionProfile(string? isoClass) => isoClass switch
    {
        "C2" or "C3" => "inland",
        "C4" => "industrial",
        "C5" or "CX" => "coastal",
        _ => null
    };
    [JsonRequired] public double HeadroomMm { get; init; } = 2180;
    [JsonRequired] public M4OwnerOverrides OwnerOverrides { get; init; } = new();
    public string Query { get; init; } = "";
    // The echo inside a contract omits this property. The outgoing request always includes it.
    [JsonPropertyName("engineering_release")]
    public bool EngineeringRelease
    {
        get => false;
        init { if (value) throw new JsonException("规范仲裁不允许工程放行。"); }
    }
}

// Mandatory safety provisions use booleans. Do not turn a required flag into a
// numeric limit or accept strings such as "false" as confirmed evidence.
[JsonConverter(typeof(M4NormValueConverter))]
public readonly record struct M4NormValue
{
    public double? Number { get; private init; }
    public bool? Flag { get; private init; }
    public bool IsValid => Flag.HasValue || Number is { } n && double.IsFinite(n);
    public static implicit operator M4NormValue(double value) => new() { Number = value };
    public static implicit operator M4NormValue(bool value) => new() { Flag = value };
    public override string ToString() => Flag is { } flag ? flag ? "是" : "否" :
        Number?.ToString("G", System.Globalization.CultureInfo.InvariantCulture) ?? "—";
}

public sealed class M4NormValueConverter : JsonConverter<M4NormValue>
{
    public override M4NormValue Read(ref Utf8JsonReader reader, Type type, JsonSerializerOptions options) =>
        reader.TokenType switch
        {
            JsonTokenType.True or JsonTokenType.False => (M4NormValue)reader.GetBoolean(),
            JsonTokenType.Number when reader.TryGetDouble(out var n) && double.IsFinite(n) => (M4NormValue)n,
            _ => throw new JsonException("条款值须为有限数值或布尔值。")
        };

    public override void Write(Utf8JsonWriter writer, M4NormValue value, JsonSerializerOptions options)
    {
        if (value.Flag is { } flag) writer.WriteBooleanValue(flag);
        else if (value.Number is { } n && double.IsFinite(n)) writer.WriteNumberValue(n);
        else throw new JsonException("条款值无效。");
    }
}

public sealed class M4OwnerOverrides : Dictionary<string, M4NormValue>
{
    public static implicit operator M4OwnerOverrides(Dictionary<string, double> values)
    {
        var result = new M4OwnerOverrides();
        foreach (var (key, value) in values) result.Add(key, value);
        return result;
    }
}

public sealed record M4StandardPack(string PackId, string Code, string Title, string Layer, string Status,
    string? EffectiveDate, string? SupersededBy, string? CatalogUrl, string ProvenanceTier,
    [property: JsonRequired] int RuleCount);

public sealed record M4GoverningLimit(string Key, [property: JsonRequired] M4NormValue GoverningValue,
    string Unit, string Direction, string GoverningTier, string GoverningSourceId, string StandardCode,
    string ClauseRef, string ProvenanceTier, JsonElement[] OverriddenClauses);

public sealed record M4ClauseTrace(string ItemId, string Category, string Parameter, string StandardCode,
    string ClauseRef, string RuleId, string LimitText, string ProvenanceTier);

public sealed record M4RagHit(string RuleId, string PackId, string StandardCode, string ClauseRef,
    string Topic, [property: JsonRequired] double Score, string ProvenanceTier, string Snippet);

public sealed record M4NormConflict(string Code, string Key, [property: JsonRequired] M4NormValue RequestedValue,
    [property: JsonRequired] M4NormValue GoverningValue, string RequestedTier, string GoverningTier,
    string GoverningSourceId, string StandardCode, string ClauseRef, string Reason);

public sealed record M4NormContractResponse : M4Response
{
    public const string LocalPdf = "VERIFIED_FROM_LOCAL_PDF";
    public const string PublicCatalog = "VERIFIED_PUBLIC_CATALOG";
    public required string Schema { get; init; }
    public required string Status { get; init; }
    public required M4NormAdjudicationRequest Request { get; init; }
    public required M4StandardPack[] StandardPacks { get; init; }
    public required Dictionary<string, M4GoverningLimit> GoverningLimits { get; init; }
    public required M4ClauseTrace[] ClauseTraceability { get; init; }
    public required M4RagHit[] RagHits { get; init; }
    public required M4NormConflict[] Conflicts { get; init; }
    // V4 freezes the array and its status semantics, but leaves the individual waiver payload open.
    public required JsonElement[] Waivers { get; init; }
    public required Dictionary<string, int> ProvenanceTiers { get; init; }
    public required string ContractSha256 { get; init; }
}

// A missing field violates the contract. An explicit null metric is a negative
// receipt with insufficient input data, never a measured zero.
public sealed record M4DynamicLoadCheck([property: JsonRequired] double Factor, string Clause,
    [property: JsonRequired] double? MaxStressMpa, [property: JsonRequired] double? AllowableMpa,
    [property: JsonRequired] double? Utilization, [property: JsonRequired] bool Passed)
{
    public double? UtilizationLimit { get; init; }
    public string? Method { get; init; }
}
public sealed record M4StaticLoadCheck([property: JsonRequired] double Factor, [property: JsonRequired] double HoldMinutes,
    string Clause, [property: JsonRequired] double? MaxStressMpa, [property: JsonRequired] double? YieldMpa,
    [property: JsonRequired] bool NoResidualDeformation, [property: JsonRequired] double? Utilization,
    [property: JsonRequired] bool Passed)
{
    public string? ResidualEvidence { get; init; }
    public bool UnloadingTestRequired { get; init; }
}
public sealed record M4BoltGroupCheck(string BoltSpec, string Standard, [property: JsonRequired] double PretensionKn,
    [property: JsonRequired] double? ShearUtil, [property: JsonRequired] double? TensionUtil,
    [property: JsonRequired] double? BearingUtil, [property: JsonRequired] double? PryingUtil,
    [property: JsonRequired] bool SpacingOk, [property: JsonRequired] bool Passed)
{
    public double? FrictionInteractionUtil { get; init; }
    public double? BearingInteractionUtil { get; init; }
    public string? Status { get; init; }
}
public sealed record M4WeldCheck(string Standard, [property: JsonRequired] double? MinFilletMm,
    [property: JsonRequired] double? EffectiveThroatMm, [property: JsonRequired] double? StressUtil,
    [property: JsonRequired] bool Passed)
{
    public string? Status { get; init; }
}
public sealed record M4HangerEnvelope(string Standard, [property: JsonRequired] double? MaxWheelLoadKn,
    [property: JsonRequired] double? MaxHangerTensionKn, [property: JsonRequired] double? MaxHangerShearKn,
    [property: JsonRequired] double? PulloutSafetyFactor, [property: JsonRequired] bool Passed)
{
    public double? RequiredSafetyFactor { get; init; }
    public double? WheelLoadLimitKn { get; init; }
    public string? Status { get; init; }
}

public sealed record M4FactoryChecksSummary : M4Response
{
    public required string Schema { get; init; }
    public string? ContractSha256 { get; init; }
    public string? NormStatus { get; init; }
    [JsonPropertyName("dynamic_1_25x")] public required M4DynamicLoadCheck Dynamic125x { get; init; }
    [JsonPropertyName("static_1_5x")] public required M4StaticLoadCheck Static15x { get; init; }
    public required M4BoltGroupCheck BoltGroupGb50017 { get; init; }
    public required M4WeldCheck WeldGb50661 { get; init; }
    public required M4HangerEnvelope HangerInterfaceEnvelope { get; init; }
    public required bool OverallPass { get; init; }
}

public sealed record M4SafetyModule([property: JsonRequired] int Count, [property: JsonRequired] double MassKg,
    string Clause);
public sealed record M4SafetyModulesSummary(M4SafetyModule AntiDerailHooks, M4SafetyModule WindLockClamps,
    M4SafetyModule DriveMotorMounts, M4SafetyModule EndBuffersAndLimits);

public sealed record M4ManufacturingPackSummary : M4Response
{
    public required string Schema { get; init; }
    public string? Status { get; init; }
    public string? Reason { get; init; }
    public string CutListCsv { get; init; } = "";
    public string PurchasedBomCsv { get; init; } = "";
    public string PlatesFabDir { get; init; } = "";
    public string[] PlatesFabDxfFiles { get; init; } = [];
    public M4SafetyModulesSummary? SafetyModulesSummary { get; init; }
    public Dictionary<string, string> FileSha256 { get; init; } = [];
    public string PackSha256 { get; init; } = "";
}

public sealed record M4CadSummary(int UniqueParts, int Instances, double MassKg,
    string ManifestSha256, bool RequiresLiveSwReadback) : M4Response;
public sealed record M4CadManifest(M4CadSummary Summary, CadSupportDomainVerdict CadSupportDomain,
    Dictionary<string, string> Paths) : M4ArtifactResponse;
public sealed record M4JointExtraction(string Element, bool AnalysisRun, JsonElement[] Joints,
    Dictionary<string, string> Paths) : M4Response;

public sealed record M4CadReadback(string Path, string Receipt, string FileSha256, int? WarningMask) : M4Response;

public sealed record M4DualBuildResult : M4ArtifactResponse
{
    public string? DesignId { get; init; }
    public string? ReceiptPath { get; init; }
    public string? ExecutionMode { get; init; }
    public bool? NativeReadbackVerified { get; init; }
    public bool? PlannedOnly { get; init; }
    public M4CadReadback[]? Readback { get; init; }
}

public sealed record M4JointSummary(string JointKind, double? HotspotMpa, double? MinerDamage)
{
    public long? TotalCycles { get; init; }
    public string? SpectrumAssumption { get; init; }
    public string? GoverningPath { get; init; }
}
public sealed record M4ExcludedJoint(string JointId, string? Reason);
public sealed record M4Hotspot(double? GoverningSigmaHsMpa);
public sealed record M4WeldFatigue(double? Damage, long? TotalCycles, string? SpectrumAssumption);
public sealed record M4JointAssessment(string? JointKind, M4Hotspot? Hotspot,
    M4WeldFatigue? WeldFatigue, double? MinerDamage)
{
    public M4WeldFatigue? WeldedFatigue { get; init; }
    public string? GoverningPath { get; init; }
    public string? StructuralGraphSha256 { get; init; }
}
public sealed record M4SubmodelReport(string JointId, string? Workdir, M4JointAssessment? Assessment,
    M4WeldFatigue? WeldFatigue, double? HotspotMpa, double? MinerDamage)
{
    public M4WeldFatigue? WeldedFatigue { get; init; }
    private M4WeldFatigue? Fatigue => Assessment?.WeldedFatigue ?? WeldedFatigue ?? Assessment?.WeldFatigue ?? WeldFatigue;
    // Never infer a Miner sum from a Goodman factor or an unaveraged peak stress.
    [JsonIgnore] public M4JointSummary Summary => new(Assessment?.JointKind ?? JointId,
        Assessment?.Hotspot?.GoverningSigmaHsMpa ?? HotspotMpa,
        Fatigue?.Damage ?? Assessment?.MinerDamage ?? MinerDamage)
    {
        TotalCycles = Fatigue?.TotalCycles, SpectrumAssumption = Fatigue?.SpectrumAssumption,
        GoverningPath = Assessment?.GoverningPath
    };
}

public sealed record M4SubmodelResult : M4Response
{
    public string? DesignId { get; init; }
    public string? ExecutionMode { get; init; }
    public string? ReceiptPath { get; init; }
    public string? Element { get; init; }
    public bool? AnalysisRun { get; init; }
    public bool? CoverageComplete { get; init; }
    public M4ExcludedJoint[]? ExcludedJoints { get; init; }
    public M4JointSummary[]? Joints { get; init; }
    public M4SubmodelReport[]? Reports { get; init; }
    public string? EvidencePath { get; init; }
    public Dictionary<string, string>? Paths { get; init; }
    [JsonIgnore] public M4JointSummary[] Summary => Reports is { Length: > 0 }
        ? Reports.Select(r => r.Summary).ToArray() : Joints ?? [];
    [JsonIgnore] public string[] EvidencePaths => new[] { ReceiptPath, EvidencePath }
        .Concat(Paths?.Values.AsEnumerable() ?? [])
        .Concat(Reports?.Select(r => r.Workdir) ?? [])
        .OfType<string>().Where(p => !string.IsNullOrWhiteSpace(p)).Distinct(StringComparer.OrdinalIgnoreCase).ToArray();
}
