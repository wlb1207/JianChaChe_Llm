using System.Text.Json;

namespace LlmWpfPrototype.Services.Design;

public sealed record ClosedLoopBudget(int DecisionBudget, int EvaluationBudget, int RevisionBudget)
{
    public bool IsValid => DecisionBudget is >= 0 and <= 204 && EvaluationBudget is >= 0 and <= 100
        && RevisionBudget is >= 0 and <= 100;
}

public sealed record ClosedLoopBudgetState(
    int DecisionBudget, int EvaluationBudget, int RevisionBudget, int DecisionsUsed, int EvaluationsUsed,
    int RevisionsUsed, int RemainingCandidates, JsonElement? BestInFlight);

public sealed record HardLockValidationResult(
    bool IsValid, string ErrorCode, IReadOnlyList<string> ViolatedFields, IReadOnlyList<string> MissingFields)
{
    public static HardLockValidationResult Valid() => new(true, string.Empty, [], []);
}

public sealed record FinalAcceptanceGateInput(
    bool ApdlVerified, bool CadMapped, bool IndependentRstAudit, int AnsysErrors, int AnsysWarnings, int AnsysSteps,
    double MaxForceErrorN, double MaxMomentErrorNmm, double GlobalUyMinMm, double BeamUyMinMm,
    bool StressA, bool StressB, bool StressC, bool Lc5StaticStiffness,
    IReadOnlyList<double>? SupportReactionsN, double Clearance3dMm, bool SurrogateOnly = false,
    bool RequireCad = false, double MinClearanceMm = 150);

public sealed record FinalAcceptanceGateResult(
    string Status, bool CadVerifiedDomain, bool EngineeringRelease, bool MechanicsPass,
    bool GlobalBeamWithin5Mm, bool Clearance3dPass, bool FourSupportReactionsPositive,
    bool StressAbcPass, bool Lc5StaticStiffnessPass, string LevelC);

public sealed record CrossSectionReviewReviseRequest(
    JsonElement DesignSnapshot, string UserInstruction, IReadOnlyDictionary<string, object?> HardLocks,
    int RevisionBudget, string? BeforeReadback = null, string? AfterReadback = null,
    JsonElement? ProposedDesign = null, string? BaselineCase = null, string? RevisedCase = null,
    int DecisionBudget = 1, int EvaluationBudget = 1, int RevisionsUsed = 0,
    bool ExecuteSolver = true, bool RequireCad = false);

public sealed record CrossSectionReviewReviseResult(
    string Status, string ErrorCode, bool EngineeringRelease, int RevisionCount,
    string? DesignHashBefore = null, string? DesignHashAfter = null, string? Reason = null,
    string? LevelC = null, string? CaseId = null, bool CadVerifiedDomain = false,
    JsonElement? Mapping = null, JsonElement? RevisionDiff = null, ClosedLoopBudgetState? Budget = null,
    FinalAcceptanceGateResult? FinalGate = null, int NewSolverRuns = 0);

public sealed record ClosedLoopEntryValidationResult(
    bool Allowed, string ErrorCode, ClosedLoopBudget Budget, HardLockValidationResult HardLocks,
    CleanPiGpGateDecision OodGate, bool SurrogateMayRank, bool DirectAnsysRequired);

public sealed record ClosedLoopAgentPolicy(
    ClosedLoopBudget Budget, IReadOnlyDictionary<string, object?> HardLocks,
    Func<FiveDomainParameterTarget, CleanPiGpGateInput> GateForCandidate,
    Func<FiveDomainParameterTarget, IReadOnlyDictionary<string, object?>> ProjectValues)
{
    public bool IsValid => Budget is { IsValid: true } && HardLocks is not null
        && GateForCandidate is not null && ProjectValues is not null;
}

public sealed record TopologyProposalAction(
    string Topology,
    double ArmAngleDeg,
    string ConceptScope = "APDL_CONCEPT",
    bool CadVerifiedDomain = false,
    bool RequiresHardLockValidation = true,
    bool BudgetGuard = true);

public sealed record ConstraintRelaxationProposal(
    string Field,
    object? CurrentValue,
    object? ProposedValue,
    string Reason,
    bool RequiresUserConfirmation = true);

public sealed record ClosedLoopActionGuardResult(
    bool Allowed,
    string Status,
    bool SolverStarted,
    bool HardLocksModified,
    bool EngineeringRelease,
    string ErrorCode = "",
    TopologyProposalAction? Topology = null,
    ConstraintRelaxationProposal? Relaxation = null);

public static class Wave3BClosedLoopGovernance
{
    public const string InputIncomplete = "INPUT_INCOMPLETE";
    public const string MappingReviewRequired = "MAPPING_REVIEW_REQUIRED";
    public const string BudgetExhausted = "BUDGET_EXHAUSTED";
    public const string ApdlConceptVerifiedPendingCad = "APDL_CONCEPT_VERIFIED_PENDING_CAD";
    public const string CadReadbackMappedAnsysVerified = "CAD_READBACK_MAPPED_ANSYS_VERIFIED";
    public const string AwaitingReverification = "REVERIFICATION_REQUIRED";
    public const string ClarificationRequired = "CLARIFICATION_REQUIRED";
    public const string ApdlConcept = "APDL_CONCEPT";
    public static readonly IReadOnlySet<string> ControlledTopologies = Wave2EContract.BraceTopologies;
    private static readonly string[] LockOrder =
    [
        "rail_gauge", "n1", "n2", "chord_h_max", "truss_material",
        "plate_material", "mass_cap_hard", "min_clearance_mm", "arm_angle_range"
    ];

    public static HardLockValidationResult ValidateBudgets(ClosedLoopBudget budget) =>
        budget.IsValid ? HardLockValidationResult.Valid()
            : new(false, InputIncomplete, [], ["decision_budget", "evaluation_budget", "revision_budget"]);

    public static ClosedLoopActionGuardResult ValidateTopologyProposal(
        string? topology, double armAngleDeg, ClosedLoopBudget budget, bool solverStarted = false,
        IReadOnlyDictionary<string, object?>? candidate = null, IReadOnlyDictionary<string, object?>? hardLocks = null,
        int decisionsUsed = 0, int evaluationsUsed = 0, int revisionsUsed = 0)
    {
        if (solverStarted)
            return new(false, InputIncomplete, true, false, false, "SOLVER_ALREADY_STARTED");
        if (budget is not { IsValid: true } || decisionsUsed < 0 || evaluationsUsed < 0 || revisionsUsed < 0
            || decisionsUsed > budget.DecisionBudget || evaluationsUsed > budget.EvaluationBudget
            || revisionsUsed > budget.RevisionBudget)
            return new(false, InputIncomplete, false, false, false, InputIncomplete);
        if (string.IsNullOrWhiteSpace(topology) || !ControlledTopologies.Contains(topology) ||
            !Wave2EContract.IsControlledAngle(armAngleDeg))
            return new(false, InputIncomplete, false, false, false, "UNCONTROLLED_TOPOLOGY_OR_ANGLE");
        if (decisionsUsed == budget.DecisionBudget || evaluationsUsed == budget.EvaluationBudget
            || revisionsUsed == budget.RevisionBudget)
            return new(false, BudgetExhausted, false, false, false, BudgetExhausted);
        var design = candidate is null ? new Dictionary<string, object?>() : new(candidate);
        design["brace_topology"] = topology;
        design["arm_angle_deg"] = armAngleDeg;
        var result = ValidateHardLocks(design, hardLocks ?? new Dictionary<string, object?>());
        if (!result.IsValid)
            return new(false, result.ErrorCode, false, false, false, result.ErrorCode);
        return new(true, ApdlConcept, false, false, false,
            Topology: new TopologyProposalAction(topology, armAngleDeg, RequiresHardLockValidation: candidate is null));
    }

    public static ClosedLoopActionGuardResult RequestConstraintRelaxation(ConstraintRelaxationProposal? proposal,
        IReadOnlyDictionary<string, object?>? hardLocks = null)
    {
        static ClosedLoopActionGuardResult Reject() =>
            new(false, InputIncomplete, false, false, false, "RELAXATION_REQUIRES_USER_CONFIRMATION");
        if (proposal is null || !LockOrder.Contains(proposal.Field) || string.IsNullOrWhiteSpace(proposal.Reason)
            || !proposal.RequiresUserConfirmation)
            return Reject();
        bool Valid(JsonElement value) => proposal.Field switch
        {
            "arm_angle_range" => value.ValueKind == JsonValueKind.Array && value.GetArrayLength() == 2
                && Number(value[0], out var lo) && Number(value[1], out var hi) && lo >= 30 && lo <= hi && hi <= 45,
            "truss_material" or "plate_material" => value.ValueKind == JsonValueKind.String
                && !string.IsNullOrWhiteSpace(value.GetString()),
            _ => Number(value, out var v) && (proposal.Field == "min_clearance_mm" ? v >= 0 : v > 0)
                && (proposal.Field is not ("n1" or "n2") || Math.Truncate(v) == v)
        };
        static bool Equal(JsonElement a, JsonElement b) => a.ValueKind == b.ValueKind && a.ValueKind switch
        {
            JsonValueKind.Array => a[0].GetDouble() == b[0].GetDouble() && a[1].GetDouble() == b[1].GetDouble(),
            JsonValueKind.Number => a.GetDouble() == b.GetDouble(),
            _ => a.GetString() == b.GetString()
        };
        try
        {
            var current = JsonSerializer.SerializeToElement(proposal.CurrentValue);
            var proposed = JsonSerializer.SerializeToElement(proposal.ProposedValue);
            if (!Valid(current) || !Valid(proposed) || Equal(current, proposed)) return Reject();
            if (hardLocks is not null)
            {
                var locks = JsonSerializer.SerializeToElement(hardLocks);
                if (locks.TryGetProperty("locked_values", out var nested))
                {
                    if (locks.EnumerateObject().Any(p => p.Name is not ("fields" or "locked_values"))) return Reject();
                    locks = nested;
                }
                if (locks.ValueKind != JsonValueKind.Object || !locks.TryGetProperty(proposal.Field, out var actual)
                    || !Valid(actual) || !Equal(current, actual)) return Reject();
            }
        }
        catch (Exception ex) when (ex is JsonException or ArgumentException or NotSupportedException or InvalidOperationException)
        {
            return Reject();
        }
        return new(true, ClarificationRequired, false, false, false, Relaxation: proposal);
    }

    private static bool Number(JsonElement v, out double n)
    {
        n = 0;
        return v.ValueKind == JsonValueKind.Number && v.TryGetDouble(out n) && double.IsFinite(n);
    }

    private static IEnumerable<JsonElement> Values(JsonElement design, string field)
    {
        string[] names = field switch
        {
            "rail_gauge" => ["rail_gauge", "rail_gauge_mm"],
            "n2" => ["n2", "n2_left", "n2_right"],
            "truss_material" => ["truss_material", "material"],
            "mass_cap_hard" => ["mass_kg", "mass_total_kg", "mass_cap_hard"],
            "min_clearance_mm" => ["min_clearance_mm", "clearance_3d_mm", "clearance_mm"],
            "chord_h_max" => ["chord_h_mm", "chord_h", "chord_h_max"],
            "arm_angle_range" => ["arm_angle_deg", "arm_angle"],
            "inspection_coverage" => ["inspection_targets"],
            _ => [field]
        };
        design.TryGetProperty("bridge", out var bridge);
        foreach (var obj in new[] { design, bridge })
            if (obj.ValueKind == JsonValueKind.Object)
                foreach (var name in names)
                    if (obj.TryGetProperty(name, out var v)) yield return v;
        if (field == "chord_h_max" && design.TryGetProperty("chord_mm", out var chord))
            yield return chord.ValueKind == JsonValueKind.Array && chord.GetArrayLength() == 3 ? chord[1] : default;
        if (field is "truss_material" or "plate_material" && design.TryGetProperty("material_profile", out var cards)
            && cards.ValueKind == JsonValueKind.Object && cards.TryGetProperty(field.Split('_')[0], out var card))
            yield return card;
    }

    private static bool Matches(string field, JsonElement actual, JsonElement limit, out bool valid)
    {
        bool numeric = Number(limit, out double expected);
        bool measured = Number(actual, out double value);
        valid = numeric || limit.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(limit.GetString());
        switch (field)
        {
            case "mass_cap_hard":
            case "min_clearance_mm":
            case "chord_h_max":
                valid = numeric && expected >= 0;
                return valid && measured && (field == "min_clearance_mm" ? value >= expected : value > 0 && value <= expected);
            case "arm_angle_range":
                double lo = 0, hi = 0;
                valid = limit.ValueKind == JsonValueKind.Array && limit.GetArrayLength() == 2
                    && Number(limit[0], out lo) && Number(limit[1], out hi) && lo <= hi;
                return valid && measured && value >= lo && value <= hi;
            case "inspection_coverage":
                valid = limit.ValueKind == JsonValueKind.Array && limit.EnumerateArray().All(x => x.ValueKind == JsonValueKind.String);
                return valid && actual.ValueKind == JsonValueKind.Array && actual.EnumerateArray().All(x => x.ValueKind == JsonValueKind.String)
                    && actual.EnumerateArray().Select(x => x.GetString()).Order(StringComparer.Ordinal)
                        .SequenceEqual(limit.EnumerateArray().Select(x => x.GetString()).Order(StringComparer.Ordinal));
            default:
                if (field is "n1" or "n2" or "rail_gauge")
                    valid = numeric && expected > 0 && (field == "rail_gauge" || Math.Truncate(expected) == expected);
                else if (field is "truss_material" or "plate_material")
                    valid = limit.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(limit.GetString());
                return numeric ? valid && measured && Math.Abs(value - expected) <= 1e-9
                    : valid && actual.ValueKind == JsonValueKind.String && actual.GetString() == limit.GetString();
        }
    }

    public static HardLockValidationResult ValidateHardLocks(
        IReadOnlyDictionary<string, object?> proposal, IReadOnlyDictionary<string, object?> hardLocks)
    {
        var missing = new List<string>();
        var violations = new List<string>();
        try
        {
            var design = JsonSerializer.SerializeToElement(proposal);
            var locks = JsonSerializer.SerializeToElement(hardLocks);
            if (design.ValueKind != JsonValueKind.Object || locks.ValueKind != JsonValueKind.Object)
                return new(false, InputIncomplete, [], ["proposal_or_hard_locks"]);
            bool nested = locks.TryGetProperty("locked_values", out var limits);
            if (!nested) limits = locks;
            if (limits.ValueKind != JsonValueKind.Object || nested && locks.EnumerateObject()
                    .Any(x => x.Name is not ("fields" or "locked_values")))
                return new(false, InputIncomplete, [], ["locked_values"]);
            var keys = limits.EnumerateObject().Select(x => x.Name).ToHashSet(StringComparer.Ordinal);
            if (locks.TryGetProperty("fields", out var fields))
            {
                if (fields.ValueKind != JsonValueKind.Array || fields.EnumerateArray().Any(x => x.ValueKind != JsonValueKind.String))
                    return new(false, InputIncomplete, [], ["fields"]);
                keys.UnionWith(fields.EnumerateArray().Select(x => x.GetString()!));
            }
            foreach (var key in LockOrder.Where(keys.Contains).Concat(keys.Except(LockOrder).Order(StringComparer.Ordinal)))
            {
                var values = Values(design, key).ToArray();
                if (values.Length == 0 && design.TryGetProperty("schema", out var schema)
                    && Number(schema, out var version) && version == 2 && design.TryGetProperty("chord_mm", out _))
                {
                    if (key == "arm_angle_range") values = [JsonSerializer.SerializeToElement(Math.Atan2(28, 45) * 180 / Math.PI)];
                    if (key == "plate_material" && (!design.TryGetProperty("material_profile", out var profile)
                        || profile.ValueKind == JsonValueKind.Null)
                        && design.TryGetProperty("material", out var truss) && truss.GetString() == "Q355B")
                        values = [truss];
                }
                if (!limits.TryGetProperty(key, out var expected) || values.Length == 0 ||
                    values.Any(x => x.ValueKind is JsonValueKind.Undefined or JsonValueKind.Null))
                {
                    missing.Add(key);
                    continue;
                }
                foreach (var v in values)
                {
                    if (Matches(key, v, expected, out var valid)) continue;
                    if (valid) violations.Add(key);
                    else missing.Add(key);
                    break;
                }
            }
        }
        catch (Exception ex) when (ex is JsonException or ArgumentException or NotSupportedException or InvalidOperationException)
        {
            return new(false, InputIncomplete, [], ["proposal_or_hard_locks"]);
        }
        if (missing.Count > 0) return new(false, InputIncomplete, violations, missing);
        if (violations.Count > 0) return new(false, $"HARD_LOCK_VIOLATION:{violations[0]}", violations, []);
        return HardLockValidationResult.Valid();
    }

    // A naked CadMapped flag is not native evidence. Only the controller can bind an audited revision.
    public static FinalAcceptanceGateResult EvaluateFinalAcceptance(FinalAcceptanceGateInput input) =>
        FinalGate(input, bound: false);

    private static FinalAcceptanceGateResult FinalGate(FinalAcceptanceGateInput input, bool bound)
    {
        var globalBeam = double.IsFinite(input.GlobalUyMinMm) && double.IsFinite(input.BeamUyMinMm)
            && Math.Abs(input.GlobalUyMinMm - input.BeamUyMinMm) <= 5;
        var reactions = input.SupportReactionsN is { Count: 4 } && input.SupportReactionsN.All(x => double.IsFinite(x) && x > 0);
        var stress = input.StressA && input.StressB && input.StressC;
        var clearance = double.IsFinite(input.Clearance3dMm) && double.IsFinite(input.MinClearanceMm)
            && input.Clearance3dMm >= Math.Max(150, input.MinClearanceMm);
        var mechanics = !input.SurrogateOnly && input.ApdlVerified && input.IndependentRstAudit
            && input.AnsysErrors == 0 && input.AnsysWarnings == 0 && input.AnsysSteps == 11
            && input.MaxForceErrorN is >= 0 and <= .01 && input.MaxMomentErrorNmm is >= 0 and <= 2
            && globalBeam && stress && input.Lc5StaticStiffness && reactions && clearance;
        var cad = mechanics && input.CadMapped && bound;
        var status = cad ? CadReadbackMappedAnsysVerified
            : mechanics && !input.CadMapped && !input.RequireCad ? ApdlConceptVerifiedPendingCad : MappingReviewRequired;
        return new(status, cad, false, mechanics, globalBeam, clearance, reactions, stress, input.Lc5StaticStiffness,
            cad ? "VERIFIED_PENDING_REVIEW" : status);
    }

    private static bool HasConflictingKeys(JsonElement element)
    {
        if (element.ValueKind == JsonValueKind.Array) return element.EnumerateArray().Any(HasConflictingKeys);
        if (element.ValueKind != JsonValueKind.Object) return false;
        var names = new HashSet<string>(StringComparer.Ordinal);
        return element.EnumerateObject().Any(p => !names.Add(p.Name) || HasConflictingKeys(p.Value));
    }

    public static CrossSectionReviewReviseResult ValidateReviewRequest(CrossSectionReviewReviseRequest request)
    {
        var initial = request.DesignSnapshot;
        var budget = new ClosedLoopBudget(request.DecisionBudget, request.EvaluationBudget, request.RevisionBudget);
        if (initial.ValueKind != JsonValueKind.Object || !budget.IsValid || request.RevisionsUsed < 0
            || request.RevisionsUsed > budget.RevisionBudget || request.HardLocks is null || request.UserInstruction is null
            || HasConflictingKeys(initial) || request.ProposedDesign is { } supplied && HasConflictingKeys(supplied)
            || (request.BeforeReadback is null) != (request.AfterReadback is null)
            || request.ProposedDesign is { ValueKind: not JsonValueKind.Object }
            || request.AfterReadback is null && request.ProposedDesign is null && string.IsNullOrWhiteSpace(request.UserInstruction)
            || new[] { "schema", "n1", "n2", "chord_mm", "web_mm", "col70_mm", "material", "bridge" }
                .Any(k => !initial.TryGetProperty(k, out _))
            || initial.GetProperty("bridge").ValueKind != JsonValueKind.Object
            || new[] { "rated_load_kn", "wind_q_pa", "rail_mode", "rail_gauge_mm", "min_clearance_mm" }
                .Any(k => !initial.GetProperty("bridge").TryGetProperty(k, out _)))
            return new(InputIncomplete, InputIncomplete, false, 0);
        var proposal = initial.EnumerateObject().ToDictionary(p => p.Name, p => (object?)p.Value);
        if (request.ProposedDesign is { } patch)
        {
            foreach (var p in patch.EnumerateObject())
            {
                if (p.Name == "bridge")
                {
                    if (p.Value.ValueKind != JsonValueKind.Object) return new(InputIncomplete, InputIncomplete, false, 0);
                    var bridge = initial.GetProperty("bridge").EnumerateObject().ToDictionary(x => x.Name, x => x.Value);
                    foreach (var field in p.Value.EnumerateObject()) bridge[field.Name] = field.Value;
                    proposal[p.Name] = bridge;
                }
                else proposal[p.Name] = p.Value;
            }
        }
        var locks = ValidateHardLocks(proposal, request.HardLocks);
        // Native mass is obtained by the Python controller from the sealed after-IR before any solver call.
        if (!locks.IsValid && !(request.AfterReadback is not null && locks.MissingFields.SequenceEqual(["mass_cap_hard"])
                                && locks.ViolatedFields.Count == 0))
        {
            var code = locks.ViolatedFields.Count > 0 && request.AfterReadback is not null
                ? "HARD_LOCK_VIOLATION:" + locks.ViolatedFields[0] : locks.ErrorCode;
            return new(code, code, false, 0, Reason: string.Join(",", locks.ViolatedFields.Concat(locks.MissingFields)));
        }
        if (budget.DecisionBudget == 0 || budget.EvaluationBudget == 0 || request.RevisionsUsed == budget.RevisionBudget)
            return new(BudgetExhausted, BudgetExhausted, false, request.RevisionsUsed, LevelC: BudgetExhausted,
                Budget: new(budget.DecisionBudget, budget.EvaluationBudget, budget.RevisionBudget, 0, 0, request.RevisionsUsed, 1, null));
        return new(AwaitingReverification, string.Empty, false, 0);
    }

    private static readonly JsonSerializerOptions Wire = new() { PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower };

    internal static CrossSectionReviewReviseResult ReadReviewResult(JsonElement json, CrossSectionReviewReviseRequest request)
    {
        static CrossSectionReviewReviseResult Reject() =>
            new(MappingReviewRequired, MappingReviewRequired, false, 0, Reason: "Unbound or inconsistent controller response");
        try
        {
            var status = json.GetProperty("status").GetString()!;
            if (string.IsNullOrEmpty(status) || json.GetProperty("engineering_release").GetBoolean()) return Reject();
            var budget = json.TryGetProperty("budget", out var state) ? state.Deserialize<ClosedLoopBudgetState>(Wire) : null;
            var result = new CrossSectionReviewReviseResult(status,
                json.TryGetProperty("error_code", out var code) ? code.GetString()! : "",
                false, json.TryGetProperty("revision_count", out var count) ? count.GetInt32() : 0,
                Reason: json.TryGetProperty("reason", out var reason) ? reason.GetString() : null,
                Mapping: json.TryGetProperty("mapping", out var mapping) ? mapping.Clone() : null,
                Budget: budget, LevelC: json.TryGetProperty("level_c", out var layer) ? layer.GetString() : status,
                NewSolverRuns: json.TryGetProperty("new_solver_runs", out var runs) ? runs.GetInt32() : 0);
            if (status is not (CadReadbackMappedAnsysVerified or ApdlConceptVerifiedPendingCad))
                return status is MappingReviewRequired or InputIncomplete or BudgetExhausted ||
                    status.StartsWith("HARD_LOCK_VIOLATION:", StringComparison.Ordinal) ? result : Reject();

            var row = json.GetProperty("analysis");
            var m = row.GetProperty("metrics");
            var final = json.GetProperty("final_gate");
            var diff = json.GetProperty("revision_diff");
            string? Text(JsonElement obj, string key) => obj.GetProperty(key).GetString();
            bool SameHash(JsonElement a, string k, JsonElement b, string h) =>
                Text(a, k) is { Length: 64 } sha && sha.All(Uri.IsHexDigit) && sha == Text(b, h);
            var mapped = status == CadReadbackMappedAnsysVerified;
            if (budget is null || budget.DecisionBudget != request.DecisionBudget || budget.EvaluationBudget != request.EvaluationBudget
                || budget.RevisionBudget != request.RevisionBudget || budget.RevisionsUsed != request.RevisionsUsed + 1
                || budget.EvaluationsUsed != 1 || budget.DecisionsUsed != 1 || result.RevisionCount != budget.RevisionsUsed
                || !json.GetProperty("independent_audit").GetBoolean() || final.GetProperty("engineering_release").GetBoolean()
                || !final.GetProperty("mechanics_pass").GetBoolean() || !row.GetProperty("macro_reproduced").GetBoolean()
                || !row.GetProperty("apdl_ascii").GetBoolean() || json.GetProperty("requires_fresh_ansys").GetBoolean()
                || final.GetProperty("cad_verified_domain").GetBoolean() != mapped
                || final.GetProperty("whole_vehicle_verified").GetBoolean() || budget.RemainingCandidates != 0
                || result.NewSolverRuns is < 0 or > 1 || !request.ExecuteSolver && result.NewSolverRuns != 0
                || !SameHash(json, "design_hash_after", row, "design_hash")
                || !SameHash(json, "design_hash_after", row, "design_sha256")
                || !SameHash(json, "design_hash_before", json, "baseline_design_sha256")
                || Text(json, "design_hash_before") == Text(json, "design_hash_after") || !diff.EnumerateObject().Any()
                || Text(json, "baseline_rst_sha256") == Text(row, "rst_sha256")
                || Text(json, "baseline_design_sha256") == Text(row, "design_sha256")
                || Text(row, "case_id") != Text(json, "case_id")
                || request.RevisedCase is not null && Text(json, "case_id") != request.RevisedCase
                || request.BaselineCase is not null && Text(json, "baseline_case") != request.BaselineCase
                || row.GetProperty("archive_receipt").GetProperty("case_archived").GetInt32() != 1
                || row.GetProperty("archive_receipt").GetProperty("pending").GetInt32() != 0
                || row.GetProperty("archive_receipt").GetProperty("case_pending").GetInt32() != 0
                || row.GetProperty("archive_receipt").GetProperty("case_unconfirmed").GetInt32() != 0
                || row.GetProperty("archive_receipt").GetProperty("errors").GetArrayLength() != 0)
                return Reject();
            if (mapped)
            {
                var binding = final.GetProperty("binding");
                if (request.BeforeReadback is null || request.AfterReadback is null || Text(mapping, "status") != "MAPPED"
                    || !mapping.GetProperty("changed").GetBoolean() || mapping.GetProperty("diagnostics").GetArrayLength() != 0
                    || !mapping.GetProperty("changes").EnumerateArray().Any()
                    || Text(mapping, "validate_interactive_edit") != "MAPPED"
                    || !SameHash(mapping, "after_ir", binding, "ir_sha256")
                    || !SameHash(binding, "audit_sha256", row, "rotational_audit_sha256")
                    || !SameHash(binding, "support_sha256", row, "cad_extremes_sha256")
                    || !new[] { "design_sha256", "macro_sha256", "rst_sha256" }.All(k => SameHash(binding, k, row, k)))
                    return Reject();
                using var before = JsonDocument.Parse(System.IO.File.ReadAllBytes(request.BeforeReadback));
                using var after = JsonDocument.Parse(System.IO.File.ReadAllBytes(request.AfterReadback));
                if (!SameHash(mapping, "before_ir", before.RootElement, "ir_sha256")
                    || !SameHash(mapping, "after_ir", after.RootElement, "ir_sha256")
                    || Text(mapping, "before_ir") == Text(mapping, "after_ir"))
                    return Reject();
            }
            bool Stress(string key)
            {
                var item = m.GetProperty("stress_combinations").GetProperty(key);
                var peak = item.GetProperty("peak_mpa").GetDouble();
                return item.GetProperty("ok").GetBoolean() && peak >= 0 && peak <= item.GetProperty("limit_mpa").GetDouble();
            }
            var lc5 = m.GetProperty("lc5_static_stiffness");
            var gate = FinalGate(new(
                m.GetProperty("apdl_verified").GetBoolean(), mapped, m.GetProperty("rst_independent_audit").GetBoolean(),
                m.GetProperty("ansys_errors").GetInt32(), m.GetProperty("ansys_warnings").GetInt32(), m.GetProperty("ansys_steps").GetInt32(),
                m.GetProperty("max_force_error_n").GetDouble(), m.GetProperty("max_moment_error_nmm").GetDouble(),
                m.GetProperty("global_uymin_mm").GetDouble(), m.GetProperty("beam_uymin_mm").GetDouble(),
                Stress("A"), Stress("B"), Stress("C"), Text(lc5, "step") == "LC5" && lc5.GetProperty("ok").GetBoolean()
                    && new[] { "mid", "cant" }.All(k => Math.Abs(lc5.GetProperty(k + "_mm").GetDouble()) <= lc5.GetProperty(k + "_limit_mm").GetDouble()),
                m.GetProperty("support_reactions_positive").EnumerateArray().Select(v => v.GetDouble()).ToArray(),
                m.GetProperty("clearance_3d_mm").GetDouble(), RequireCad: request.RequireCad || request.AfterReadback is not null,
                MinClearanceMm: row.GetProperty("project").GetProperty("min_clearance_mm").GetDouble()), mapped);
            if (gate.Status != status || gate.LevelC != result.LevelC || Text(final, "status") != status
                || gate.CadVerifiedDomain != json.GetProperty("cad_verified_domain").GetBoolean()) return Reject();
            return result with
            {
                DesignHashBefore = Text(json, "design_hash_before"), DesignHashAfter = Text(json, "design_hash_after"),
                RevisionDiff = diff.Clone(), CaseId = Text(json, "case_id"), CadVerifiedDomain = mapped, FinalGate = gate,
                NewSolverRuns = json.GetProperty("new_solver_runs").GetInt32()
            };
        }
        catch (Exception ex) when (ex is InvalidOperationException or JsonException or KeyNotFoundException or FormatException
                                   or System.IO.IOException or UnauthorizedAccessException or ArgumentException)
        {
            return Reject();
        }
    }
}
