using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Research.Paired;

namespace LlmWpfPrototype.Services.Design;

/// <summary>Signed coordinates use the rail midpoint and the declared soffit datum.
/// Keep the canonical JSON for round trips, including the original confirmation.</summary>
public sealed record BridgeProfileResult(string Status, string LevelCStatus,
    string? CadBackend, string? FidelityTier, JsonObject? Design, JsonObject Details)
{
    public JsonObject? Sides => (Details["selected"] ?? Details["nearest"])?["sides"]?.AsObject();
    public JsonArray? MissingFields => Details["level_c"]?["missing_fields"]?.AsArray();
    public JsonArray? ConflictingFields => Details["level_c"]?["conflicting_fields"]?.AsArray();
}

public static partial class CrossSectionEnvelopeService
{
    // These three entry points are data-only. Never expose native, FE or model operations via op.
    public static Task<JsonObject> ImportProfileAsync(string text, string format)
    {
        if (format is not (".dxf" or ".csv") || text.Length > 16_000_000)
            throw new InvalidDataException("请提供单个 DXF 或 CSV 断面。");
        return ProfileAsync(new { op = "import", text, format });
    }

    public static Task<JsonObject> ConfirmProfileAsync(JsonObject request) =>
        ProfileAsync(new { op = "confirm", request });

    public static async Task<BridgeProfileResult> SolveProfileAsync(JsonObject request)
    {
        var reply = await ProfileAsync(new { op = "solve", request }).ConfigureAwait(false);
        string status = reply["status"]!.GetValue<string>();
        var level = reply["level_c"]!.AsObject();
        var selected = reply["selected"];
        var design = selected?["design"]?.AsObject();
        string? backend = reply["cad_backend"]?.GetValue<string>();
        string? tier = reply["fidelity_tier"]?.GetValue<string>();
        if (level["engineering_release"]?.GetValue<bool>() != false ||
            reply["whole_vehicle_verified"]?.GetValue<bool>() != false ||
            (selected != null && (design == null || backend is not ("oem_native" or "apdl_concept")
                || string.IsNullOrWhiteSpace(tier) || reply["cad_verified"]?.GetValue<bool>() != false
                || selected["sides"]?["left"] == null || selected["sides"]?["right"] == null)))
            throw new InvalidDataException("断面候选缺少侧别、来源或审查范围。");
        return new(status, level["status"]!.GetValue<string>(), backend, tier, design, reply);
    }

    private static async Task<JsonObject> ProfileAsync(object message)
    {
        var path = Path.Combine(Path.GetDirectoryName(PairedSource.RegistryScript)!, "profile_cli.py");
        var start = Desk.LocalPython(path, includePackages: false, mode: DeskMode.NewDesign);
        using var process = Process.Start(start) ?? throw new IOException("无法启动 Ch5 断面校验。");
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(JsonSerializer.Serialize(message)).ConfigureAwait(false);
        process.StandardInput.Close();
        await process.WaitForExitAsync().ConfigureAwait(false);
        var reply = (await output.ConfigureAwait(false)).TrimEnd();
        await errors.ConfigureAwait(false);
        const string marker = "@@BRIDGE@@";
        if (process.ExitCode != 0 || !reply.StartsWith(marker, StringComparison.Ordinal))
            throw new InvalidDataException("Ch5 断面校验未产生有效结果。");
        var data = JsonNode.Parse(reply[marker.Length..])!.AsObject();
        if (data["ok"]?.GetValue<bool>() != true)
            throw new InvalidDataException(data["error"]?.GetValue<string>() ?? "请核对断面输入。");
        return data["data"]!.AsObject();
    }
}
