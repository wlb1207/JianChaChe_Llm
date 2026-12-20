using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace LlmWpfPrototype.Services.Design;

public static class CleanPiGpGateService
{
    public const string ConventionVersion = "0A-3A";
    public const string InDomainHighConfidence = "IN_DOMAIN_HIGH_CONFIDENCE";
    public const string BorderlineActiveVerifyRequired = "BORDERLINE_ACTIVE_VERIFY_REQUIRED";
    public const string OodRejectSurrogateDirectAnsysOnly = "OOD_REJECT_SURROGATE_DIRECT_ANSYS_ONLY";
    public const double MaxArdDistance = 6.0;
    public const double BorderlineArdDistance = 3.5;
    public const double MinKernelCorrelation = 0.12;
    public const double BorderlineKernelCorrelation = 0.35;
    public const double BorderlineRelativeUncertainty = 0.55;

    public static CleanPiGpGateDecision Evaluate(CleanPiGpGateInput input)
    {
        ArgumentNullException.ThrowIfNull(input);
        var finite = double.IsFinite(input.MaxArdDistance) && input.MaxArdDistance >= 0
            && double.IsFinite(input.MaxKernelCorrelation) && input.MaxKernelCorrelation is >= 0 and <= 1
            && double.IsFinite(input.RelativePredictionUncertainty) && input.RelativePredictionUncertainty >= 0;
        var conventionOk = string.Equals(input.ConventionVersion, ConventionVersion, StringComparison.OrdinalIgnoreCase);
        var cleanPoolOk = input.CleanTrainingSampleCount >= 4 && input.CleanOnly && input.QuarantineExcluded;
        var ood = !finite || !conventionOk || !cleanPoolOk || !input.InDesignDomain
            || input.MaxArdDistance > MaxArdDistance
            || input.MaxKernelCorrelation < MinKernelCorrelation
            ? OodRejectSurrogateDirectAnsysOnly
            : input.RelativePredictionUncertainty > BorderlineRelativeUncertainty
                || input.MaxArdDistance > BorderlineArdDistance
                || input.MaxKernelCorrelation < BorderlineKernelCorrelation
                ? BorderlineActiveVerifyRequired
                : InDomainHighConfidence;
        return new CleanPiGpGateDecision(
            ConventionVersion,
            ood,
            ood == InDomainHighConfidence,
            ood != InDomainHighConfidence,
            input.MaxArdDistance,
            input.MaxKernelCorrelation,
            input.RelativePredictionUncertainty,
            input.InDesignDomain,
            conventionOk,
            cleanPoolOk);
    }

    public static CleanPiGpHyperparameters? LoadHyperparameters(string? path = null)
    {
        var candidates = new[]
        {
            path,
            Path.Combine(AppContext.BaseDirectory, "Config", "clean_pigp_v3_hyperparams.json"),
            Path.Combine(Directory.GetCurrentDirectory(), "Config", "clean_pigp_v3_hyperparams.json"),
        };
        foreach (var candidate in candidates.Where(x => !string.IsNullOrWhiteSpace(x)))
        {
            if (!File.Exists(candidate)) continue;
            try
            {
                var document = JsonSerializer.Deserialize<CleanPiGpHyperparameters>(File.ReadAllText(candidate));
                if (document is not null && string.Equals(document.ConventionVersion, ConventionVersion, StringComparison.OrdinalIgnoreCase))
                {
                    return document;
                }
            }
            catch (JsonException)
            {
                // A malformed or stale document is a direct-ANSYS condition.
            }
        }
        return null;
    }
}

public sealed record CleanPiGpGateInput(
    string ConventionVersion,
    int CleanTrainingSampleCount,
    bool CleanOnly,
    bool QuarantineExcluded,
    bool InDesignDomain,
    double MaxArdDistance,
    double MaxKernelCorrelation,
    double RelativePredictionUncertainty);

public sealed record CleanPiGpGateDecision(
    string ConventionVersion,
    string OodStatus,
    bool AllowSurrogateDecision,
    bool RequiresDirectAnsys,
    double MaxArdDistance,
    double MaxKernelCorrelation,
    double RelativePredictionUncertainty,
    bool InDesignDomain,
    bool ConventionMatched,
    bool CleanPoolAccepted);

public sealed class CleanPiGpHyperparameters
{
    [JsonPropertyName("convention_version")]
    public string ConventionVersion { get; set; } = string.Empty;

    [JsonPropertyName("training_policy")]
    public CleanPiGpTrainingPolicy TrainingPolicy { get; set; } = new();
}

public sealed class CleanPiGpTrainingPolicy
{
    [JsonPropertyName("clean_only")]
    public bool CleanOnly { get; set; }

    [JsonPropertyName("quarantine_never_mixed")]
    public bool QuarantineNeverMixed { get; set; }
}
