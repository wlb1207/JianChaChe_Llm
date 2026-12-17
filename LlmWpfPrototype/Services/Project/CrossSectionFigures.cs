using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Project;

internal sealed class CrossSectionFigures
{
    private readonly Dictionary<string, string> files = new(StringComparer.Ordinal);
    public string[]? Lc2Plots { get; private set; }
    public double Lc1Stress { get; private init; }
    public double Lc4Stress { get; private init; }
    public double Lc1Deflection { get; private init; }
    public double Lc2Sway { get; private init; }
    public double Mode2 { get; private init; }
    public double Mode3 { get; private init; }
    public double[] ZoneStresses { get; private init; } = [];
    public Dictionary<string, string> Patches { get; } = new();
    public string PatchResult(string zone) => Patches.GetValueOrDefault(zone, "待核");
    public double PlateAllowable { get; private init; }
    public double PlateDeflection { get; private init; }
    public bool CombinedLoadPassed { get; private init; }
    public double StressRange { get; private init; }
    public string? Resolve(string name) => files.GetValueOrDefault(name);

    public static CrossSectionFigures? Load(CrossSectionDesignSnapshotRecord? snapshot, FiveDomainStateRecord state)
    {
        if (snapshot is not { ApdlVerified: true } || string.IsNullOrWhiteSpace(snapshot.ApdlWorkdir))
            return null;
        try
        {
            var dir = snapshot.ApdlWorkdir;
            using var doc = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(dir, "apdl_audit.json")));
            var root = doc.RootElement;
            if (!root.TryGetProperty("figure_sha256", out var hashes) || !root.GetProperty("ok").GetBoolean() ||
                root.GetProperty("ansys_errors").GetInt32() != 0) return null;
            var p = root.GetProperty("params");
            double innerDelta = p.TryGetProperty("inner_delta_mm", out var dm) ? dm.GetDouble() : 0;
            double armDelta = p.TryGetProperty("arm_delta_mm", out var am) ? am.GetDouble() : 0;
            if (snapshot.CarRailGaugeMm > 0 && Math.Abs(snapshot.CarRailGaugeMm - 1050 * snapshot.N1 - 2 * innerDelta) > .01) return null;
            if (Math.Abs(armDelta - snapshot.ArmDeltaMm) > .01) return null;
            var responses = root.GetProperty("audit").GetProperty("key_responses");
            if (p.GetProperty("n1").GetInt32() != snapshot.N1 || p.GetProperty("n2").GetInt32() != snapshot.N2 ||
                Math.Abs(p.GetProperty("live_total_n").GetDouble() - snapshot.RatedLoadKn * 1000) > .01 ||
                responses.GetProperty("mass_tot_kg").GetDouble() != snapshot.ApdlMassTotKg ||
                responses.GetProperty("lc2_smain_mpa").GetDouble() != snapshot.ApdlLc2SmainMpa ||
                responses.GetProperty("f_mode1_hz").GetDouble() != snapshot.ApdlFMode1Hz ||
                p.GetProperty("material").GetString() != state.TrussMaterialCode ||
                p.GetProperty("t_plate_mid").GetDecimal() != state.PlateMidT ||
                p.GetProperty("t_plate_inc").GetDecimal() != state.PlateIncT ||
                p.GetProperty("t_plate_kick").GetDecimal() != state.EffectivePlateKickT) return null;
            if (p.TryGetProperty("material_profile", out var profile) && profile.ValueKind == JsonValueKind.Object)
            {
                decimal platform = profile.TryGetProperty("p16_mm", out var thick) ? thick.GetDecimal() : state.PlateIncT;
                if (platform != (state.CrossSectionPlatformT ?? state.PlateIncT)) return null;
                if (profile.GetProperty("plate").GetString() != state.EffectivePlateMaterialCode ||
                    profile.GetProperty("guard").GetString() != state.GuardrailMaterialCode ||
                    profile.GetProperty("portal").GetString() != state.PortalMaterialCode) return null;
            }
            else if (state.CrossSectionPlatformT.HasValue || state.EffectivePlateMaterialCode != "Q355B" || state.GuardrailMaterialCode != "Q355B" ||
                     state.PortalMaterialCode != "Q355B" || p.GetProperty("plate_mat_ratio").GetDouble() != 1) return null;
            var result = new CrossSectionFigures
            {
                ZoneStresses = new[] { 35, 17, 11, 16, 18 }.Select(i =>
                    root.GetProperty("metrics").GetProperty($"lc7_p{i}_mpa").GetDouble()).ToArray(),
                PlateAllowable = root.GetProperty("audit").GetProperty("limits").GetProperty("dk_allow_mpa").GetDouble(),
                PlateDeflection = Math.Max(Math.Abs(responses.GetProperty("lc7_p35_wrel_mm").GetDouble()),
                    Math.Abs(responses.GetProperty("lc7_p17_wrel_mm").GetDouble())),
                CombinedLoadPassed = root.GetProperty("audit").GetProperty("checks").GetProperty("shell_lc7_pass").GetBoolean(),
                Lc1Stress = responses.GetProperty("lc1_smain_mpa").GetDouble(),
                Lc4Stress = responses.GetProperty("lc4_smain_mpa").GetDouble(),
                Lc1Deflection = responses.GetProperty("lc1_uytip_mm").GetDouble(),
                Lc2Sway = Math.Abs(root.GetProperty("metrics").GetProperty("lc2_uzmax_mm").GetDouble()),
                Mode2 = responses.GetProperty("f_mode2_hz").GetDouble(),
                Mode3 = responses.GetProperty("f_mode3_hz").GetDouble(),
                StressRange = root.GetProperty("audit").GetProperty("fatigue_e4_gb3811").GetProperty("max_delta_s_mpa").GetDouble()
            };
            if (root.TryGetProperty("independent_patches", out var zones))
                foreach (var name in new[] { "P11", "P16", "P18" })
                {
                    var patch = zones.GetProperty(name);
                    result.Patches[name] = patch.GetProperty("evidence_valid").GetBoolean()
                        ? $"{patch.GetProperty("peak_mpa").GetDouble():0.0} MPa · {(patch.GetProperty("pass").GetBoolean() ? "初筛通过" : "超限")}"
                        : "计算证据不完整";
                }
            foreach (var entry in hashes.EnumerateObject())
            {
                if (Path.GetFileName(entry.Name) != entry.Name || !entry.Name.EndsWith(".png", StringComparison.Ordinal)) return null;
                var file = Path.Combine(dir, entry.Name);
                var actual = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(file)));
                if (!actual.Equals(entry.Value.GetString(), StringComparison.OrdinalIgnoreCase)) return null;
                result.files[entry.Name] = file;
            }
            string[] required = ["ansys_01_lc2_disp.png", "ansys_02_lc2_stress.png", "ansys_lc2_strain.png",
                "ansys_05_modal1.png", "ansys_06_modal2.png", "ansys_07_modal3.png", "ansys_08_fatigue.png"];
            if (!Array.TrueForAll(required, result.files.ContainsKey)) return null;
            if (root.TryGetProperty("figure_schema", out var version))
            {
                if (version.GetString() != Lc2ContourSet.Version ||
                    !Array.TrueForAll(Lc2ContourSet.Names, result.files.ContainsKey)) return null;
                result.Lc2Plots = Lc2ContourSet.Names.Select(name => result.files[name]).ToArray();
            }
            return result;
        }
        catch (Exception e) when (e is IOException or JsonException or KeyNotFoundException or InvalidOperationException
                                  or UnauthorizedAccessException or FormatException or ArgumentException)
        {
            return null;
        }
    }
}
