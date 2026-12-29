using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

// Replay historical receipts and synthetic extensions at the stdio boundary.
// Never write into the recorded case or invoke a native program.
internal sealed class M4OfflineFacade
{
    internal static JsonDocument ParseText(string stage, JsonElement input)
    {
        if (stage == "parser-prompt") return JsonSerializer.SerializeToDocument(new { system = "提取桥梁断面需求。" });
        if (stage != "normalize-requirement") throw new InvalidOperationException("Unexpected controller stage.");
        var parsed = JsonNode.Parse(input.GetProperty("parsed").GetRawText())!.AsObject();
        var text = input.GetProperty("text").GetString()!;
        var stated = CrossSectionClosedLoopBridgeService.RuleParseNaturalLanguage(text).ParsedInput;
        parsed["bottom_width_mm"] ??= stated.BottomWidthMm;
        parsed["girder_height_mm"] ??= stated.GirderHeightMm;
        parsed["web_top_width_mm"] ??= stated.WebTopWidthMm;
        parsed["walkway_to_soffit_mm"] ??= stated.WalkwayToSoffitMm;
        // The shared controller keeps the exact tonne conversion through normalization.
        var tonnes = System.Text.RegularExpressions.Regex.Match(text, @"(?:载重|载荷)\s*(\d+(?:\.\d+)?)\s*(?:吨|t)");
        parsed["rated_load_kn"] ??= tonnes.Success
            ? double.Parse(tonnes.Groups[1].Value, System.Globalization.CultureInfo.InvariantCulture) * 9.80665
            : stated.RatedLoadKn;
        return JsonSerializer.SerializeToDocument(parsed);
    }

    internal static readonly string Demo = Path.Combine(AppPaths.RepositoryRoot!, "docs", "l4_wave2",
        "facade_wpf", "demo_31_6m");
    internal static string Legacy(string name) => File.ReadAllText(Path.Combine(Demo, name));
    internal static JsonObject Recorded(string name) => JsonNode.Parse(Legacy(name))!.AsObject();

    private readonly JsonObject _initial = Recorded("initial_design.json");
    internal readonly List<(string Command, JsonElement Request)> Calls = [];
    internal int Searches => Calls.Count(c => c.Command == "design-universal");
    internal string Vector { get; }
    internal string Raster { get; }
    internal string Dxf => Path.Combine(Demo, "custom_31_6.dxf");
    internal JsonObject Assemblies { get; }
    internal bool LegacyOnly { get; set; }
    internal bool ChangeSeats { get; set; }
    internal bool ChangeClearance { get; set; }
    internal bool WrongResultEnvelope { get; set; }
    internal bool Redesign { get; set; } = true;

    public M4OfflineFacade(string directory)
    {
        var root = AppPaths.RequireWorkPath(Path.Combine(directory, "M4"));
        Directory.CreateDirectory(root);
        string Stub(string name)
        {
            var path = Path.Combine(root, name);
            File.WriteAllText(path, "Offline contract placeholder. No native document.");
            return path;
        }
        Vector = Stub("截面示例.pdf");
        Raster = Stub("扫描断面.pdf");
        Assemblies = new()
        {
            ["pure_sldasm"] = Stub("Vehicle.SLDASM"),
            ["bridge_scene_sldasm"] = Stub("Vehicle_BridgeScene.SLDASM"),
            ["inspection_html"] = Stub("R2_inspection.html"),
            ["pure_self_interference_mm3"] = 0, ["vehicle_bridge_interference_mm3"] = 0.125,
            ["add_mate5_count"] = 36, ["fixed_per_doc"] = new JsonObject { ["纯车"] = 1, ["场景"] = 2 }
        };
    }

    internal static JsonArray Rounds() => JsonNode.Parse("""
        [
         {"round_index":1,"failure_regime":"Z_BROADBAND_RESONANCE","topological_rewrite":"调整门架横向斜撑",
          "causal_skill":"提高横向刚度","surrogate_action":"ABSTAIN_OOD",
          "before_metrics":{"broadband_peak":7.125,"stress_mpa":148.5,"lambda_cr":2.31,"mass_kg":12580},
          "after_metrics":{"broadband_peak":5.64,"stress_mpa":146.3,"lambda_cr":2.45,"mass_kg":12640}},
         {"round_index":2,"failure_regime":"DFM_ANGLE","topological_rewrite":"调整腹杆分段与节点角度",
          "surrogate_action":"SAFE_PRUNE","before_metrics":{"mass_kg":12640}},
         {"round_index":3,"failure_regime":"NEGATIVE_REACTION","causal_skill":{"name":"重分配端部支承刚度"},
          "surrogate_action":"SAFE_PASS","before_metrics":{"mass_kg":12640},"after_metrics":{"mass_kg":12674}},
         {"round":4,"regime":"STRESS_BUCKLING","rewrite":"调整根部弦杆截面","surrogate_action":"SAFE_PASS",
          "before":{"broadband_peak":5.4,"stress_mpa":146.3,"lambda_cr":1.38,"mass_kg":12674},
          "after":{"broadband_peak":4.25,"stress_mpa":138.8,"lambda_cr":2.54,"mass_kg":12750}}
        ]
        """)!.AsArray();

    internal JsonObject VectorDraft() => new()
    {
        ["parse_mode"] = "VECTOR_PDF", ["span_m"] = 31.6, ["soffit_clearance_mm"] = 2020,
        ["rail_count"] = 3, ["rail_seats_mm"] = _initial["envelope"]!["rail_seats_mm"]!.DeepClone(),
        ["obstacle_count"] = 1, ["obstacles"] = _initial["envelope"]!["obstacles"]!.DeepClone(),
        ["polyline"] = _initial["envelope"]!["polyline"]!.DeepClone(), ["engineering_release"] = false
    };

    internal JsonObject Design(bool steered = false)
    {
        var response = steered ? Recorded("steered_design.json") : _initial.DeepClone().AsObject();
        if (LegacyOnly) return response;
        response["search_rounds"] = Rounds();
        response["dual_assembly_paths"] = Assemblies.DeepClone();
        response["pdf_section_draft"] = VectorDraft();
        return response;
    }

    internal (string Text, int ExitCode) Send(string command, JsonElement input)
    {
        Calls.Add((command, input));
        JsonNode response;
        switch (command)
        {
            case "parse-pdf":
                if (input.GetProperty("pdf_path").GetString() == Raster)
                    return ("""{"engineering_release":false,"error":"RASTER_ONLY_MANUAL_REQUIRED"}""", 2);
                response = new JsonObject { ["pdf_section_draft"] = VectorDraft(), ["engineering_release"] = false };
                break;
            case "parse-dxf":
                var env = _initial["envelope"]!.DeepClone();
                foreach (var key in new[] { "polyline", "obstacles", "rail_seats_mm", "span_m", "soffit_clearance_mm" })
                    if (input.TryGetProperty(key, out var field)) env[key] = JsonNode.Parse(field.GetRawText());
                env["rails"] = input.GetProperty("rail_count").GetInt32();
                if (ChangeSeats) env["rail_seats_mm"]![0] = -6050;
                if (ChangeClearance) env["soffit_clearance_mm"] = 2220;
                response = new JsonObject { ["envelope"] = env, ["engineering_release"] = false };
                break;
            case "design-universal":
                if (LegacyOnly && input.TryGetProperty("search_budget", out _))
                    return ("""{"engineering_release":false,"error":"UniversalDesignRequest.__init__() got an unexpected keyword argument 'search_budget'"}""", 2);
                response = Design();
                response["envelope"] = JsonNode.Parse(input.GetProperty("envelope").GetRawText());
                if (WrongResultEnvelope) response["envelope"]!["envelope_sha256"] = new string('a', 64);
                break;
            case "steering":
                response = Recorded("steering.json");
                response["steering_diff_card"]!["auto_redesigned_on_steer"] = Redesign;
                response["design"] = Design(true);
                response["design"]!["envelope"] = JsonNode.Parse(input.GetProperty("design").GetProperty("envelope").GetRawText());
                break;
            case "cad-manifest":
                var source = input.GetProperty("design");
                response = new JsonObject
                {
                    ["engineering_release"] = false,
                    ["summary"] = JsonNode.Parse(source.GetProperty("selected").GetProperty("cad_summary").GetRawText()),
                    ["cad_support_domain"] = JsonNode.Parse(source.GetProperty("cad_support_domain").GetRawText()),
                    ["paths"] = new JsonObject { ["manifest_json"] = Path.Combine(Demo, "cad", "manifest.json") },
                    ["dual_assembly_paths"] = new JsonObject { ["pure_sldasm"] = Path.Combine(Demo, "Missing.SLDASM") }
                };
                break;
            case "export-delivery":
                response = Recorded("delivery/receipt.json");
                response["paths"] = new JsonObject { ["manifest_json"] = Path.Combine(Demo, "delivery", "replay_manifest.json") };
                response["dual_assembly_paths"] = Assemblies.DeepClone();
                break;
            case "cad-support":
                response = _initial["cad_support_domain"]!.DeepClone();
                if (input.GetProperty("custom_angle_mode").GetBoolean())
                {
                    response["supported_by_sw_compiler"] = false;
                    response["unsupported_features"] = new JsonArray("custom_angle_mode:true");
                }
                response["web_topology"]!["root"] = input.GetProperty("brace_topology").GetString()!.ToLowerInvariant();
                if (input.TryGetProperty("material_zones", out var materials))
                    response["material_zones"] = JsonNode.Parse(materials.GetRawText());
                break;
            case "evolution-panel":
                response = _initial["evolution_panel"]!;
                break;
            default: throw new InvalidOperationException("Unexpected offline command: " + command);
        }
        return (response.ToJsonString(), 0);
    }
}
