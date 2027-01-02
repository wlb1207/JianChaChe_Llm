using System.Text.Json;
using System.Text.Json.Serialization;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

// Shared survey coordinates in millimetres. The existing polygon editor is two-dimensional.
public sealed record M4V5Scene(double SpanM, int RailCount)
{
    public string BeamType { get; init; } = "deep_box";
    public string CorrosionEnv { get; init; } = "inland";
    [JsonPropertyName("obstacles_3d")] public JsonElement[] Obstacles { get; init; } = [];
    public double[]? RailSeatsMm { get; init; }
    [JsonPropertyName("work_wind_m_s")] public double WorkWindMS { get; init; } = 13.8;
    [JsonPropertyName("park_wind_m_s")] public double ParkWindMS { get; init; } = 30;
    public double HeadroomMm { get; init; } = 2180;
    public M4OwnerOverrides OwnerOverrides { get; init; } = new();
    public string? Query { get; init; }
    public bool EngineeringRelease => false;
}

public abstract record M4V5Response : M4Response
{
    public required string Schema { get; init; }
    public required string Status { get; init; }
    public required string Mode { get; init; }
    public required int HttpAttempts { get; init; }
    public required int NativeSessions { get; init; }
    public required int PhysicsEvaluations { get; init; }
    public required int LlmCalls { get; init; }
    public required string ResponseSha256 { get; init; }
    public required M4NormContractResponse NormContract { get; init; }
}

public sealed record M4V5Gate(bool Passed)
{
    public int PackCount { get; init; }
    public string? ContractSha256 { get; init; }
    public int States { get; init; }
    public int ClearanceStates { get; init; }
    public string? KgMethod { get; init; }
    public bool ReactionsPassed { get; init; }
    public JsonElement DesignScreen { get; init; }
    public JsonElement[] Loaded { get; init; } = [];
}

public sealed record M4V5Gates : M4Response
{
    public required M4V5Gate Safety { get; init; }
    public required M4V5Gate Dfm { get; init; }
    public required M4V5Gate Norms { get; init; }
    [JsonPropertyName("obstacles_3d")] public required M4V5Gate Obstacles { get; init; }
    public required bool AllPassed { get; init; }
    public required double PassRate { get; init; }
    public required int PassedCount { get; init; }
    public required int RequiredCount { get; init; }
}

public sealed record M4V5Performance : M4Response
{
    public required double MassKg { get; init; }
    public required double CostRmb { get; init; }
    public required double FabHours { get; init; }
    public required double ShopHours { get; init; }
    public required double MaintenanceHours { get; init; }
    public int? PartFamilyCount { get; init; }
    public required double BucklingLambda { get; init; }
    public required double VibrationReserve { get; init; }
    public required double WindReserve { get; init; }
    public required double ClearanceMarginMm { get; init; }
    public double? ObstacleMarginMm { get; init; }
}

public sealed record M4V5Edit(string Layer, string Field, JsonElement Value);
public sealed record M4V5Program(M4V5Edit[] Ops, string Rationale) : M4Response;
public sealed record M4V5Step : M4Response
{
    public required int Round { get; init; }
    public required string LoopMode { get; init; }
    public required string SwitchReason { get; init; }
    public required string Status { get; init; }
    public required bool Accepted { get; init; }
    public required bool Measured { get; init; }
    public required bool StrictImprovement { get; init; }
    public required double UtilityBefore { get; init; }
    public double? Utility { get; init; }
    public string? Reason { get; init; }
    public M4V5Program? EditProgram { get; init; }
    public string[] Failures { get; init; } = [];
}

public sealed record M4V5Baseline(M4V5Performance Performance, M4V5Gates HardGates, double Utility) : M4Response;
public sealed record M4V5Cad(string ManifestSha256, string CutListSha256, string StructuralGraphSha256,
    string PhysicsSha256, int UniqueParts, int Instances, bool CadPreflightOk, bool RequiresLiveSwReadback) : M4Response;

public sealed record M4V5Design : M4V5Response
{
    public required JsonElement Intent { get; init; }
    public required M4V5Step[] Trace { get; init; }
    public required bool StrictImprovement { get; init; }
    public M4V5Baseline? Baseline { get; init; }
    public M4V5Gates? HardGates { get; init; }
    public M4V5Performance? Performance { get; init; }
    public M4V5Cad? CadPreflight { get; init; }
    public string? StructuralGraphSha256 { get; init; }
    public string? PhysicsSha256 { get; init; }
    public string? AnalysisInputSha256 { get; init; }
    public double? Utility { get; init; }
    public int Round { get; init; }
    public JsonElement FiveAxis { get; init; }
    public JsonElement Configuration { get; init; }
}

public sealed record M4V5Tradeoff(string Title, [property: JsonPropertyName("explanation_zh")] string Explanation,
    string[] BindingConstraints, JsonElement[] Options) : M4Response;

public sealed record M4V5Negotiation : M4V5Response
{
    public required string NegotiationStatus { get; init; }
    public required M4V5Tradeoff TradeoffCard { get; init; }
    public required JsonElement NormativeReview { get; init; }
    public required JsonElement ParetoSummary { get; init; }
    public required string[] ParetoFrontier { get; init; }
    public JsonElement? Selected { get; init; }
}
