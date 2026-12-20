namespace LlmWpfPrototype.Services.Design;

/// <summary>Wave 2E data contract for independently controlled left and right arms.</summary>
public sealed record Wave2EAsymmetricTrussContract(
    int N1,
    int N2Left,
    int N2Right,
    double ArmDeltaLeftMm,
    double ArmDeltaRightMm,
    int HalfBayLeft,
    int HalfBayRight,
    double ArmAngleDeg,
    string BraceTopology,
    string SourceKind = "LlmAgent");

/// <summary>Pure contract checks shared by desktop callers and the Ch5 Python ledger.</summary>
public static class Wave2EContract
{
    public static readonly IReadOnlySet<string> BraceTopologies =
        new HashSet<string>(StringComparer.Ordinal)
        {
            "standard", "FRXFR", "K_BRACE", "X_BRACE"
        };

    public static bool IsControlledAngle(double angleDeg) =>
        double.IsFinite(angleDeg) && angleDeg is >= 30.0 and <= 45.0;

    public static bool IsPreferredAngle(double angleDeg) =>
        IsControlledAngle(angleDeg) && angleDeg <= 38.0;

    public static (double Gmm, double Rmm, double SumMm, bool IsValid) StairLinkage(
        double angleDeg, double riseMm = 185.0)
    {
        if (!IsControlledAngle(angleDeg) || !double.IsFinite(riseMm) || riseMm <= 0)
            throw new ArgumentOutOfRangeException(nameof(angleDeg));
        var g = riseMm / Math.Tan(angleDeg * Math.PI / 180.0);
        var sum = g + 2.0 * riseMm;
        return (g, riseMm, sum, sum is >= 550.0 and <= 700.0);
    }

    public static string FrequencyTier(double angleDeg) =>
        !IsControlledAngle(angleDeg) ? throw new ArgumentOutOfRangeException(nameof(angleDeg)) :
        angleDeg <= 38.0 ? "frequent_two_way" :
        angleDeg <= 42.0 ? "occasional" : "research_upper_limit";
}
