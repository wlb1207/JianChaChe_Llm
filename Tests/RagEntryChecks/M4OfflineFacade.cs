using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

// Replay historical receipts and synthetic extensions at the stdio boundary.
// Never write into the recorded case or invoke a native program.
internal sealed partial class M4OfflineFacade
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
    internal string SampleDirectory { get; }
    internal string Store { get; }
    internal string Evidence { get; }
    internal JsonObject Assemblies { get; }
    internal JsonObject BuiltAssemblies { get; }
    internal string[] UnknownClauses { get; set; } = [];
    internal Action<string>? OnNativeDispatch { get; set; }
    internal Action<string, JsonObject>? EditResponse { get; set; }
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
        if (Environment.GetEnvironmentVariable("JC_M4_SAMPLE_TEST_DIR") is { Length: > 0 } samples)
        {
            // Optional read-only integration check. Even here the parser stays behind TestTransport.
            SampleDirectory = AppPaths.RequireWorkPath(samples);
            foreach (var file in new[] { "sample_box_girder_32m.pdf", "sample_five_rib_t_beam_28m.pdf" })
            {
                using var stream = File.OpenRead(AppPaths.RequireWorkPath(Path.Combine(SampleDirectory, file)));
                var prefix = new byte[5];
                stream.ReadExactly(prefix);
                if (!prefix.AsSpan().SequenceEqual("%PDF-"u8)) throw new InvalidDataException("Invalid PDF sample.");
            }
        }
        else
        {
            SampleDirectory = Directory.CreateDirectory(Path.Combine(root, "sample_sections")).FullName;
            Stub(Path.Combine("sample_sections", "sample_box_girder_32m.pdf"));
            Stub(Path.Combine("sample_sections", "sample_five_rib_t_beam_28m.pdf"));
        }
        Store = Path.Combine(root, "evolution.json");
        Evidence = Path.Combine(root, "joint_evidence.json");
        File.WriteAllText(Evidence, """{"offline_fixture":true,"engineering_release":false}""");
        Assemblies = new()
        {
            ["pure_sldasm"] = Stub("Vehicle.SLDASM"),
            ["bridge_scene_sldasm"] = Stub("Vehicle_BridgeScene.SLDASM"),
            ["inspection_html"] = Stub("R2_inspection.html"),
            ["pure_self_interference_mm3"] = 0, ["vehicle_bridge_interference_mm3"] = 0.125,
            ["add_mate5_count"] = 36, ["fixed_per_doc"] = new JsonObject { ["纯车"] = 1, ["场景"] = 2 }
        };
        Directory.CreateDirectory(Path.Combine(root, "build"));
        BuiltAssemblies = new()
        {
            ["pure_sldasm"] = Stub(Path.Combine("build", "Rebuilt.SLDASM")),
            ["bridge_scene_sldasm"] = Stub(Path.Combine("build", "Rebuilt_BridgeScene.SLDASM")),
            ["inspection_html"] = Stub(Path.Combine("build", "R2_inspection.html")),
            ["pure_self_interference_mm3"] = 0.0625, ["vehicle_bridge_interference_mm3"] = 0,
            ["add_mate5_count"] = 54, ["fixed_per_doc"] = new JsonObject { ["纯车"] = 1, ["场景"] = 2 },
            ["planned_only"] = false, ["bom_excluded_ref"] = true, ["engineering_release"] = false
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

    // The vector parser supplies geometry only. The client must not depend on a fabricated
    // span_m, a measured walkway clearance, a rail count or a pre-approved envelope.
    private static JsonObject SampleDraft(string file)
    {
        var box = file switch
        {
            "sample_box_girder_32m.pdf" => true,
            "sample_five_rib_t_beam_28m.pdf" => false,
            _ => throw new InvalidDataException("Unexpected sample")
        };
        var ribs = new List<int[]> { new[] { -6900, 0 } };
        foreach (var center in new[] { -4200, -1400, 1400, 4200 })
            ribs.AddRange([[center - 750, 0], [center - 750, 2100], [center - 480, 2500],
                [center + 480, 2500], [center + 750, 2100], [center + 750, 0]]);
        ribs.AddRange([[6900, 0], [10210, 2550], [14000, 2750], [14000, 3200],
            [-14000, 3200], [-14000, 2750], [-10210, 2550]]);
        int[][] profile = box ? [[-8000, 0], [8000, 0], [11940, 3030], [16000, 3230],
            [16000, 3680], [-16000, 3680], [-16000, 3230], [-11940, 3030]] : ribs.ToArray();
        int[] rails = box ? [-6000, 0, 6000] : [-5600, 5600];
        int[][][] obstacles = box ? [] : [[[800, -215], [2000, -215], [2000, -15], [800, -15]]];
        return JsonSerializer.SerializeToNode(new
        {
            schema = "L4-PDF-DRAFT-1", parse_mode = "VECTOR_EXTRACTED", requires_human_confirmation = true,
            deck_polygon_mm = profile, rail_markers_x_mm = rails, obstacles_mm = obstacles,
            proposed_envelope = new { polyline = profile, rail_seats_mm = rails, obstacles },
            engineering_release = false
        })!.AsObject();
    }

    internal JsonObject Design(bool steered = false)
    {
        var response = steered ? Recorded("steered_design.json") : _initial.DeepClone().AsObject();
        if (LegacyOnly) return response;
        response["search_rounds"] = Rounds();
        response["dual_assembly_paths"] = Assemblies.DeepClone();
        response["pdf_section_draft"] = VectorDraft();
        return response;
    }

    private static void AddCounts(JsonNode panel)
    {
        panel["persistent_sample_count"] = 128;
        panel["causal_skill_card_count"] = 17;
        panel["breaker_boundary_count"] = 0;
    }

    internal static void UseQueryCounts(string command, JsonObject data)
    {
        if (command != "design-universal") return;
        var panel = data["evolution_panel"]!.AsObject();
        foreach (var key in new[] { "persistent_sample_count", "causal_skill_card_count", "breaker_boundary_count" })
            panel.Remove(key);
        data["surrogate_screen"]!["restored_observations"] = 9;
        data["surrogate_screen"]!["persistence_enabled"] = true;
        data["selected"]!["surrogate_screen"] = data["surrogate_screen"]!.DeepClone();
        data["search_rounds"]![1]!["skill_query"] = new JsonObject { ["available_cards"] = 6, ["suppressed_boundaries"] = 2 };
    }

    private static void ApplyHistory(JsonNode design, JsonElement request)
    {
        foreach (var field in new[] { "blind_isolation", "persistent_store_path" })
            if (request.TryGetProperty(field, out var option)) design["request"]![field] = JsonNode.Parse(option.GetRawText());
        var panel = design["evolution_panel"]!;
        if (request.TryGetProperty("persistent_store_path", out _)) AddCounts(panel);
        if (request.TryGetProperty("blind_isolation", out var blind) && blind.GetBoolean())
        {
            panel["source"] = "stream";
            panel["overall_status"] = "ABSTAIN_OOD";
            panel["accepted_count"] = 0;
            panel["events"] = new JsonArray();
            panel["heldout_mae_curve"] = new JsonArray();
            panel["sigma_curve"] = new JsonArray();
            panel["mean_sigma_before"] = panel["mean_sigma_after"] = null;
            design["surrogate_screen"]!["blind_isolation"] = true;
            design["surrogate_screen"]!["persistence_enabled"] = false;
            design["surrogate_screen"]!["restored_observations"] = 0;
            design["selected"]!["surrogate_screen"] = design["surrogate_screen"]!.DeepClone();
        }
    }

    private JsonObject NativeResponse(string command, JsonElement input)
    {
        var cad = command == "build-sw-dual";
        if (!input.GetProperty(cad ? "confirm_live_cad" : "confirm_live_solver").GetBoolean() ||
            input.TryGetProperty(cad ? "confirm_live_solver" : "confirm_live_cad", out _) ||
            !AppPaths.IsWorkPath(input.GetProperty("output_dir").GetString()!) ||
            input.GetProperty("engineering_release").GetBoolean())
            throw new InvalidOperationException("Invalid native payload.");
        var design = input.GetProperty("design");
        M4FacadeBridgeService.RequireResearchOnly(design);
        OnNativeDispatch?.Invoke(command);
        var folder = AppPaths.RequireWorkPath(input.GetProperty("output_dir").GetString()!);
        if (!folder.StartsWith(Path.TrimEndingDirectorySeparator(AppPaths.UserWorkspace) + Path.DirectorySeparatorChar,
                StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Receipt escaped test workspace.");
        Directory.CreateDirectory(folder);
        var receipt = Path.Combine(folder, command + ".json");
        File.WriteAllText(receipt, """{"offline_fixture":true,"engineering_release":false}""");
        // Exercise the native response shape without creating any native document or solver process.
        var response = new JsonObject
        {
            ["status"] = "PASS", ["engineering_release"] = false,
            ["schema"] = cad ? "M4-SW-DUAL-1" : "M4-SUBMODEL-1", ["command"] = command,
            ["execution_mode"] = "native", ["offline_fixture"] = true, ["receipt_path"] = receipt,
            ["provenance"] = JsonNode.Parse(design.GetProperty("provenance").GetRawText())
        };
        if (cad)
        {
            response["native_readback_verified"] = true;
            var dual = BuiltAssemblies.DeepClone().AsObject();
            var readback = new JsonArray();
            foreach (var (key, metric, field) in new[]
            {
                ("pure_sldasm", "pure_self_interference_mm3", "vehicle"),
                ("bridge_scene_sldasm", "vehicle_bridge_interference_mm3", "vehicle_bridge")
            })
            {
                var path = dual[key]!.GetValue<string>();
                var sha256 = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).ToLowerInvariant();
                var record = Path.Combine(folder, key + ".json");
                var volumes = new JsonObject { [field] = dual[metric]!.DeepClone() };
                dual.Remove(metric);
                File.WriteAllText(record, JsonSerializer.Serialize(new
                {
                    path, sha256, offline_fixture = true, engineering_release = false,
                    evidence = new
                    {
                        reopened_from_disk = true, force_rebuild3 = true, needs_rebuild_after = 0,
                        interference = new { volume_mm3 = volumes }, engineering_release = false
                    }
                }));
                readback.Add(JsonSerializer.SerializeToNode(new
                {
                    path, receipt = record, file_sha256 = sha256, warning_mask = 0, engineering_release = false
                }));
            }
            response["readback"] = readback;
            response["dual_assembly_paths"] = dual;
        }
        else
        {
            response["element"] = "SHELL181";
            response["analysis_run"] = true;
            response["coverage_complete"] = true;
            response["excluded_joints"] = new JsonArray();
            var rows = new JsonArray();
            void Report(string id, string kind, double stress, double damage) =>
                rows.Add(JsonSerializer.SerializeToNode(new
                {
                    joint_id = id, workdir = Directory.CreateDirectory(Path.Combine(folder, id)).FullName,
                    assessment = new
                    {
                        joint_kind = kind, hotspot = new { governing_sigma_hs_mpa = stress },
                        structural_graph_sha256 = design.GetProperty("structural_graph_sha256").GetString(),
                        governing_path = "toe_1", reference_screening_only = true,
                        welded_fatigue = new
                        {
                            damage, total_cycles = 1, spectrum_assumption = "单次峰值与空载循环，仅供研究筛查。",
                            reference_screening_only = true, engineering_release = false
                        },
                        engineering_release = false
                    },
                    engineering_release = false
                }));
            Report("m4_j01", "haunched_fishbelly_root_portal", 91.25, 0.0032);
            Report("m4_j02", "spatial_xz_portal_stay_node", 103.8, 0.015);
            Report("m4_j03", "dfm_bolted_splice_flange", 116.5, 0.026);
            response["reports"] = rows;
        }
        return response;
    }

    internal (string Text, int ExitCode) Send(string command, JsonElement input)
    {
        Calls.Add((command, input));
        JsonNode response;
        switch (command)
        {
            case "adjudicate-norms":
                response = Adjudicate(input);
                break;
            case "build-sw-dual":
            case "run-submodel":
                response = NativeResponse(command, input);
                break;
            case "parse-pdf":
                var pdf = input.GetProperty("pdf_path").GetString();
                if (pdf == Raster)
                    return ("""{"engineering_release":false,"error":"RASTER_ONLY_MANUAL_REQUIRED"}""", 2);
                response = Path.GetDirectoryName(pdf) == SampleDirectory ? SampleDraft(Path.GetFileName(pdf)!) :
                    new JsonObject { ["pdf_section_draft"] = VectorDraft(), ["engineering_release"] = false };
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
                if (!LegacyOnly) ApplyHistory(response, input);
                if (WrongResultEnvelope) response["envelope"]!["envelope_sha256"] = new string('a', 64);
                break;
            case "steering":
                response = Recorded("steering.json");
                response["steering_diff_card"]!["auto_redesigned_on_steer"] = Redesign;
                response["design"] = Design(true);
                response["design"]!["envelope"] = JsonNode.Parse(input.GetProperty("design").GetProperty("envelope").GetRawText());
                response["design"]!["request"] = JsonNode.Parse(input.GetProperty("design").GetProperty("request").GetRawText());
                ApplyHistory(response["design"]!, input.GetProperty("design").GetProperty("request"));
                if (UnknownClauses.Length > 0)
                {
                    response["unrecognized_clauses"] = JsonSerializer.SerializeToNode(UnknownClauses);
                    response["has_unrecognized_clauses"] = true;
                    response["steering_diff_card"]!["unrecognized_clauses"] = JsonSerializer.SerializeToNode(UnknownClauses);
                    response["steering_diff_card"]!["has_unrecognized_clauses"] = true;
                }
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
                response["design_id"] = input.GetProperty("design").GetProperty("selected_design_id").GetString();
                if (!LegacyOnly) AddProduction(input, response.AsObject());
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
                if (LegacyOnly && input.TryGetProperty("persistent_store_path", out _))
                    return ("""{"engineering_release":false,"error":"evolution_panel() got an unexpected keyword argument 'persistent_store_path'"}""", 2);
                response = _initial["evolution_panel"]!.DeepClone();
                if (!LegacyOnly && input.TryGetProperty("persistent_store_path", out _)) AddCounts(response);
                break;
            default: throw new InvalidOperationException("Unexpected offline command: " + command);
        }
        EditResponse?.Invoke(command, response.AsObject());
        if (response["decision_status"]?.ToString() == "UNRECOGNIZED_CLAUSES")
        {
            response["status"] = "FAIL";
            return (response.ToJsonString(), 1);
        }
        return (response.ToJsonString(), 0);
    }
}
