using System.IO;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.Json.Serialization.Metadata;
using System.Text.RegularExpressions;

namespace LlmWpfPrototype.Services.Design;

// Only numerical measurements and short engineering identifiers cross this boundary.
public sealed record VehicleV4(int id, int n1, int n2, double arm_delta_mm,
    double b, double h, double t, double rho_kg_m3, double area_mm2, double ix_mm4, double iy_mm4,
    double kg_per_m, string material, string topology);
public sealed record CheckV4(double value, double limit);
public sealed record MeasurementV4(int id, double mass_kg,
    CheckV4 lc5_mid_mm, CheckV4 lc5_left_mm, CheckV4 lc5_right_mm,
    CheckV4 lc2_mm, CheckV4 lc8_mm, CheckV4 lc9_mm, CheckV4 lc10_mm,
    CheckV4 combo_a_mpa, CheckV4 combo_b_mpa, CheckV4 combo_c_mpa,
    CheckV4 loaded_clearance_mm, CheckV4 p16_mpa, CheckV4 p16_sag_mm, CheckV4 min_rfy_n,
    CheckV4? buckling_factor, CheckV4? frequency_hz);
public sealed record NumbersV4(string model_version, string convention_version, VehicleV4[] candidates, MeasurementV4[] results);
public sealed record AnswerV4(int id, int alternate, string action);
public sealed record ChoiceAuditV4(string InputSha256, bool Reverse, AnswerV4 Decision);

public static class VehicleChoiceV4
{
    private static readonly JsonSerializerOptions Options = new()
    {
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        TypeInfoResolver = new DefaultJsonTypeInfoResolver
        {
            Modifiers = { info => { foreach (var field in info.Properties) field.IsRequired = true; } }
        }
    };

    private static void Require([System.Diagnostics.CodeAnalysis.DoesNotReturnIf(false)] bool ok)
    {
        if (!ok) throw new InvalidDataException("v4 构型、量纲、指标或决策字段无效。");
    }

    private static void Unique(JsonElement item)
    {
        if (item.ValueKind == JsonValueKind.Object)
        {
            var names = new HashSet<string>();
            foreach (var field in item.EnumerateObject())
            {
                Require(names.Add(field.Name));
                Unique(field.Value);
            }
        }
        else if (item.ValueKind == JsonValueKind.Array)
            foreach (var child in item.EnumerateArray()) Unique(child);
    }

    private static T Parse<T>(ReadOnlyMemory<byte> bytes) where T : class
    {
        try
        {
            using var json = JsonDocument.Parse(bytes);
            Unique(json.RootElement);
            return json.RootElement.Deserialize<T>(Options) ?? throw new InvalidDataException("缺少 v4 数据。");
        }
        catch (JsonException) { throw new InvalidDataException("v4 JSON 格式或字段无效。"); }
    }

    private static bool Positive(double v) => v > 0 && double.IsFinite(v);
    private static bool Close(double a, double b) => Positive(a) && Positive(b) && Math.Abs(a - b) <= b * 1e-8;
    private static bool Label(string? value, string format) =>
        value is { Length: > 0 and <= 24 } && Regex.IsMatch(value, @"\A" + format + @"\z");

    private static void Check(NumbersV4 input)
    {
        Require(input is not null && Label(input.model_version, @"[vV][0-9]+(?:-[A-Za-z0-9]+)*") &&
                Label(input.convention_version, @"[0-9]+[A-Z](?:-[0-9]+[A-Z])*"));
        Require(input.candidates is { Length: > 0 } && input.results is not null);
        var ids = new HashSet<int>();
        foreach (var c in input.candidates)
        {
            Require(c is not null && c.id > 0 && ids.Add(c.id) && c.n1 >= 1 && c.n2 >= 1 &&
                    double.IsFinite(c.arm_delta_mm) && Positive(c.rho_kg_m3) &&
                    Positive(c.b) && Positive(c.h) && Positive(c.t) && Math.Min(c.b, c.h) > 2 * c.t &&
                    Label(c.material, @"[A-Z]{0,5}[0-9]+[A-Z0-9]*(?:-[A-Z0-9]+)?") &&
                    Label(c.topology, @"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*"));
            double wi = c.b - 2 * c.t, hi = c.h - 2 * c.t;
            // Sum the four walls to avoid subtracting nearly equal rectangles for thin tubes.
            double area = 2 * c.t * (c.b + hi);
            double Inertia(double outer, double inner, double width) =>
                c.t * (outer * outer * outer + width * (outer * outer + outer * inner + inner * inner)) / 6;
            Require(Close(c.area_mm2, area) && Close(c.ix_mm4, Inertia(c.h, hi, wi))
                    && Close(c.iy_mm4, Inertia(c.b, wi, hi))
                    && Close(c.kg_per_m, area * c.rho_kg_m3 * 1e-6));
        }
        var seen = new HashSet<int>();
        foreach (var m in input.results)
        {
            Require(m is not null && ids.Contains(m.id) && seen.Add(m.id) && Positive(m.mass_kg));
            foreach (var metric in new[] { m.lc5_mid_mm, m.lc5_left_mm, m.lc5_right_mm, m.lc2_mm, m.lc8_mm,
                         m.lc9_mm, m.lc10_mm, m.combo_a_mpa, m.combo_b_mpa, m.combo_c_mpa, m.p16_mpa, m.p16_sag_mm })
                Require(metric is not null && double.IsFinite(metric.value) && metric.value >= 0 && Positive(metric.limit));
            foreach (var metric in new[] { m.loaded_clearance_mm, m.min_rfy_n })
                Require(metric is not null && double.IsFinite(metric.value) && double.IsFinite(metric.limit) && metric.limit >= 0);
            foreach (var metric in new[] { m.buckling_factor, m.frequency_hz })
                Require(metric is null || (double.IsFinite(metric.value) && metric.value >= 0 && Positive(metric.limit)));
        }
    }

    public static NumbersV4 Read(byte[] bytes)
    {
        var input = Parse<NumbersV4>(bytes);
        Check(input);
        return input;
    }

    public static (string Instructions, string Numbers) Request(NumbersV4 input, bool reverse)
    {
        Check(input);
        var ordered = reverse ? input with { candidates = input.candidates.Reverse().ToArray() } : input;
        const string instructions = """
            仅按候选和已测量值选车。位移、应力取上限，净距、反力、屈曲因子和频率取下限，null 表示未核验。
            只返回 JSON 对象 {"id":整数,"alternate":整数,"action":"solve"}。
            solve 提议未试编号，review 提议已测编号供人工复核，stop 停止时两个编号均填 0。备用编号可为 0。
            """;
        return (instructions, JsonSerializer.Serialize(ordered));
    }

    public static ChoiceAuditV4 Validate(NumbersV4 input, bool reverse, string raw)
    {
        Check(input);
        Require(raw is { Length: > 0 and <= 4096 });
        var a = Parse<AnswerV4>(System.Text.Encoding.UTF8.GetBytes(raw));
        bool Allowed(int id) => input.candidates.Any(c => c.id == id)
            && input.results.Any(m => m.id == id) == (a.action == "review");
        Require(a.action == "stop" ? a.id == 0 && a.alternate == 0 :
                a.action is "solve" or "review" && Allowed(a.id) &&
                (a.alternate == 0 || (a.id != a.alternate && Allowed(a.alternate))));
        return new(ChatGptVehicleChoice.Hash(Request(input, false).Numbers), reverse, a);
    }

    public static bool ReverseConsistent(ChoiceAuditV4 first, ChoiceAuditV4 repeat) =>
        first.Reverse != repeat.Reverse && first.InputSha256 == repeat.InputSha256 && first.Decision == repeat.Decision;
}
