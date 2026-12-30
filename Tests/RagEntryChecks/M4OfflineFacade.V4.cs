using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

internal sealed partial class M4OfflineFacade
{
    private const string PdfTier = "VERIFIED_FROM_LOCAL_PDF";
    private const string CatalogTier = "VERIFIED_PUBLIC_CATALOG";
    private const string Jt = "JT/T 1430—2022";

    private static string Digest(JsonObject obj) =>
        Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(obj.ToJsonString()))).ToLowerInvariant();

    // Snapshot the ten contract fields only. Use the frozen Stage 0 incremental
    // metadata and the provider inventory for the baseline and indexed rule counts.
    // Cross-check the nine shipping packs without modifying or extending their KB.
    private static JsonArray ReadPacks()
    {
        var catalog = JsonNode.Parse(File.ReadAllBytes(Path.Combine(AppPaths.RepositoryRoot!, "Tests",
            "RagEntryChecks", "Fixtures", "V4Stage0Packs.json")))!;
        var index = JsonNode.Parse(File.ReadAllBytes(Path.Combine(AppPaths.BaseDirectory,
            "KnowledgeBase", "knowledge_base_manifest.json")))!;
        var packs = catalog["standard_packs"]!.AsArray();
        foreach (var baseline in packs.Where(p => p!["layer"]!.ToString() == "baseline_v1_readonly"))
        {
            var pack = index["packs"]!.AsArray().Single(p => p!["packId"]!.ToString() == baseline!["pack_id"]!.ToString())!;
            if (pack["ruleCount"]!.GetValue<int>() != baseline!["rule_count"]!.GetValue<int>())
                throw new InvalidDataException("Stage 29 fixture differs from the read-only baseline.");
        }
        return packs.DeepClone().AsArray();
    }

    // A deterministic transport fixture, not a second production arbiter. Read the
    // topic, clause and snippet from the existing JT/T 1430 index, including for RAG.
    internal bool HistoricalHeadroomWaiver { get; set; }

    private JsonObject Adjudicate(JsonElement input)
    {
        M4FacadeBridgeService.RequireResearchOnly(input);
        var request = JsonNode.Parse(input.GetRawText())!.AsObject();
        request.Remove("engineering_release");
        request.Remove("query");
        var overrides = input.GetProperty("owner_overrides");
        var query = input.GetProperty("query").GetString()!;
        var index = JsonNode.Parse(File.ReadAllBytes(Path.Combine(AppPaths.BaseDirectory, "KnowledgeBase",
            "JT_T_1430_2022", "jt_t_1430_key_rules.json")))!;
        var rules = index["rules"]!.AsArray().ToDictionary(r => r!["id"]!.ToString(), r => r!);
        var limits = new JsonObject();
        var trace = new JsonArray();
        var conflicts = new JsonArray();
        var waivers = new JsonArray();

        var packs = ReadPacks();
        void Limit(string key, double baseline, string unit, string direction, string ruleId, string category,
            string clause, double? observed = null)
        {
            var catalog = ruleId.StartsWith("V4_", StringComparison.Ordinal);
            var source = catalog ? CatalogTier : PdfTier;
            var standard = catalog ? packs.Single(p => p!["pack_id"]!.ToString() == ruleId)!["code"]!.ToString() : Jt;
            var governing = baseline;
            var tier = catalog ? "enterprise_internal" : "national_standard";
            var overridden = new JsonArray();
            var proposal = overrides.TryGetProperty(key, out var item) ? item.GetDouble() : observed;
            if (proposal is { } requested)
            {
                if (direction == "min" ? requested < baseline : requested > baseline)
                {
                    if (key == "headroom_max_mm" && HistoricalHeadroomWaiver && !overrides.TryGetProperty(key, out _))
                        waivers.Add(new
                        {
                            code = "HISTORICAL_HEADROOM", key, requested_value = requested, governing_value = baseline,
                            standard_code = standard, clause_ref = clause, requires_human_signoff = true,
                            reason = $"历史净高 {requested} mm 超出表 2 上限 {baseline} mm，保留上限并提交人工复核。"
                        });
                    else conflicts.Add(new
                    {
                        code = "CONFLICT_ILLEGAL_RELAXATION", key, requested_value = requested,
                        governing_value = baseline, requested_tier = "owner_contract", governing_tier = tier,
                        governing_source_id = ruleId, standard_code = standard, clause_ref = clause,
                        reason = direction == "min" ? "申请值低于标准下限。" : "申请值超过标准上限。"
                    });
                }
                else if (requested != baseline && (category != "geometry" || overrides.TryGetProperty(key, out _)))
                {
                    overridden.Add(new { source_id = ruleId, tier, value = baseline, reason = "按更严限值执行。" });
                    tier = "owner_contract";
                    governing = requested;
                }
            }
            limits[key] = JsonSerializer.SerializeToNode(new
            {
                key, governing_value = governing, unit, direction, governing_tier = tier,
                governing_source_id = tier == "owner_contract" ? "owner_contract." + key : ruleId, standard_code = standard,
                clause_ref = clause, provenance_tier = source, overridden_clauses = overridden
            });
            trace.Add(new
            {
                item_id = "TR-" + key, category, parameter = key, standard_code = standard, clause_ref = clause,
                rule_id = ruleId, limit_text = $"{(direction == "max" ? "≤" : "≥")} {governing} {unit}" +
                    (tier == "owner_contract" ? $"（原基线 {baseline} {unit}）" : ""), provenance_tier = source
            });
        }

        var headroom = input.GetProperty("headroom_mm").GetDouble();
        Limit("headroom_min_mm", 1800, "mm", "min", "JT1430-01", "geometry", "4.3 表2", headroom);
        Limit("headroom_max_mm", 2200, "mm", "max", "JT1430-01", "geometry", "4.3 表2", headroom);
        Limit("guard_height_mm", 1200, "mm", "min", "JT1430-05", "safety", "6.2");
        Limit("work_wind_m_s", 13.8, "m/s", "min", "JT1430-02", "wind", "5.1.4", input.GetProperty("work_wind_m_s").GetDouble());
        Limit("park_wind_m_s", 30, "m/s", "min", "V4_BRIDGE_LOAD_WIND_JTG_D60_3360", "wind", "项目基线",
            input.GetProperty("park_wind_m_s").GetDouble());
        Limit("dynamic_load_factor", 1.25, "×", "min", "JT1430-06", "test", "附录A A.4.3");
        Limit("static_load_factor", 1.5, "×", "min", "JT1430-06", "test", "附录A A.4.4");
        const string residual = "no_residual_deformation";
        limits[residual] = JsonSerializer.SerializeToNode(new
        {
            key = residual, governing_value = true, unit = "", direction = "required", governing_tier = "national_standard",
            governing_source_id = "JT1430-06", standard_code = Jt, clause_ref = "附录A A.4.4",
            provenance_tier = PdfTier, overridden_clauses = Array.Empty<object>()
        });
        trace.Add(new { item_id = "TR-" + residual, category = "test", parameter = residual, standard_code = Jt,
            clause_ref = "附录A A.4.4", rule_id = "JT1430-06", limit_text = "卸载后无残余变形", provenance_tier = PdfTier });
        if (overrides.TryGetProperty(residual, out var required) && !required.GetBoolean())
            conflicts.Add(new
            {
                code = "CONFLICT_ILLEGAL_RELAXATION", key = residual, requested_value = false, governing_value = true,
                requested_tier = "owner_contract", governing_tier = "national_standard", governing_source_id = "JT1430-06",
                standard_code = Jt, clause_ref = "附录A A.4.4", reason = "禁止取消卸载后无残余变形要求。"
            });
        if (overrides.EnumerateObject().Any(o => !limits.ContainsKey(o.Name)))
            throw new InvalidDataException("未识别的离线条款键。");

        var terms = query.Split(' ', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        var hits = rules.Select(pair => new
        {
            rule_id = pair.Key, pack_id = "JT_T_1430_2022", standard_code = Jt,
            clause_ref = pair.Value["clause"]!.ToString(), topic = pair.Value["topic"]!.ToString(),
            score = pair.Value["keywords"]!.AsArray().Count(k => query.Contains(k!.ToString(), StringComparison.OrdinalIgnoreCase)) +
                    0.5 * terms.Count(t => pair.Value["summary"]!.ToString().Contains(t, StringComparison.OrdinalIgnoreCase)),
            provenance_tier = PdfTier, snippet = pair.Value["summary"]!.ToString()
        }).Where(h => h.score > 0).OrderByDescending(h => h.score);
        var result = new JsonObject
        {
            ["schema"] = "V4-NORM-CONTRACT-1", ["engineering_release"] = false,
            ["status"] = conflicts.Count > 0 ? "CONFLICT_BLOCKED" : waivers.Count > 0 ? "WAIVER_REQUIRED" : "PASS",
            ["request"] = request, ["standard_packs"] = packs, ["governing_limits"] = limits,
            ["clause_traceability"] = trace, ["rag_hits"] = JsonSerializer.SerializeToNode(hits),
            ["conflicts"] = conflicts, ["waivers"] = waivers,
            ["provenance_tiers"] = new JsonObject { [PdfTier] = 9, [CatalogTier] = 9 }
        };
        result["contract_sha256"] = Digest(result);
        return result;
    }

    private void AddProduction(JsonElement input, JsonObject result)
    {
        var folder = AppPaths.RequireWorkPath(input.GetProperty("output_dir").GetString()!);
        if (!folder.StartsWith(Path.TrimEndingDirectorySeparator(AppPaths.UserWorkspace) + Path.DirectorySeparatorChar,
                StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Delivery escaped test workspace.");
        var fab = Directory.CreateDirectory(Path.Combine(folder, "manufacturing", "plates_fab")).FullName;
        var mfg = Path.GetDirectoryName(fab)!;
        string Stub(string dir, string name, string text = "Offline fixture only. No manufacturing document.")
        {
            var file = AppPaths.RequireWorkPath(Path.Combine(dir, name));
            File.WriteAllText(file, text, Encoding.UTF8);
            return file;
        }
        var cut = Stub(mfg, "cut_list.csv");
        var bom = Stub(mfg, "purchased_bom.csv");
        var drawings = new[] { "splice_flange", "gusset_plate", "hook_plate", "motor_mount", "wind_lock" }
            .Select(name => Stub(fab, name + ".dxf")).ToArray();
        var envelope = input.GetProperty("design").GetProperty("envelope");
        result["offline_fixture"] = true;
        result["paths"] = new JsonObject
        {
            ["manifest_json"] = Stub(folder, "replay_manifest.json", """{"engineering_release":false,"offline_fixture":true}"""),
            ["cut_list_csv"] = cut, ["purchased_bom_csv"] = bom,
            ["calc_book_docx"] = Stub(folder, "calculation.docx")
        };
        result["norm_contract"] = input.TryGetProperty("norm_contract", out var existing)
            ? JsonNode.Parse(existing.GetRawText()) : Adjudicate(JsonSerializer.SerializeToElement(new
        {
            span_m = envelope.GetProperty("span_m").GetDouble(), rail_count = envelope.GetProperty("rails").GetInt32(),
            work_wind_m_s = 13.8, park_wind_m_s = 30, corrosion_env = "inland", headroom_mm = 2180,
            owner_overrides = new { }, query = "护栏高度 防脱轨 1.5倍静载 10.9S高强螺栓", engineering_release = false
        }));
        result["factory_checks"] = JsonNode.Parse("""
            {
              "schema":"V4-FACTORY-CHECKS-1","engineering_release":false,"overall_pass":true,
              "dynamic_1_25x":{"factor":1.25,"clause":"JT/T 1430—2022 附录A A.4.3","max_stress_mpa":168,"allowable_mpa":240,"utilization":0.7,"passed":true},
              "static_1_5x":{"factor":1.5,"hold_minutes":15.0,"clause":"JT/T 1430—2022 附录A A.4.4","max_stress_mpa":220.1,"yield_mpa":355,"no_residual_deformation":true,"residual_evidence":"ELASTIC_PREDICTION_ONLY","unloading_test_required":true,"utilization":0.62,"passed":true},
              "bolt_group_gb50017":{"bolt_spec":"M20 10.9S","standard":"GB 50017—2017 Ch.11 / GB/T 1231—2024","pretension_kn":155,"shear_util":0.52,"tension_util":0.38,"bearing_util":0.42,"prying_util":0.31,"spacing_ok":true,"passed":true},
              "weld_gb50661":{"standard":"GB 50661—2011 / GB 50017—2017","min_fillet_mm":6,"effective_throat_mm":4.2,"stress_util":0.58,"passed":true},
              "hanger_interface_envelope":{"standard":"JTG D60—2015 / JT/T 1430—2022","max_wheel_load_kn":27.2,"max_hanger_tension_kn":39.4,"max_hanger_shear_kn":8.2,"pullout_safety_factor":2.4,"required_safety_factor":2,"wheel_load_limit_kn":38,"passed":true}
            }
            """);
        var contract = result["norm_contract"]!;
        var factory = result["factory_checks"]!;
        factory["norm_status"] = contract["status"]!.DeepClone();
        factory["contract_sha256"] = contract["contract_sha256"]!.DeepClone();
        factory["dynamic_1_25x"]!["factor"] = contract["governing_limits"]!["dynamic_load_factor"]!["governing_value"]!.DeepClone();
        factory["static_1_5x"]!["factor"] = contract["governing_limits"]!["static_load_factor"]!["governing_value"]!.DeepClone();
        var pack = JsonSerializer.SerializeToNode(new
        {
            schema = "V4-MFG-PACK-1", engineering_release = false, status = "INCLUDED",
            cut_list_csv = "cut_list.csv", purchased_bom_csv = "purchased_bom.csv", plates_fab_dir = "plates_fab",
            plates_fab_dxf_files = drawings.Select(file => Path.GetRelativePath(mfg, file).Replace('\\', '/')),
            safety_modules_summary = new
            {
                anti_derail_hooks = new { count = 6, mass_kg = 14.8, clause = Jt + " 6.1.4" },
                wind_lock_clamps = new { count = 3, mass_kg = 21.2, clause = Jt + " 6.1.3" },
                drive_motor_mounts = new { count = 3, mass_kg = 17.5, clause = Jt + " 6.1.2 / GB/T 4208—2017 IP65" },
                end_buffers_and_limits = new { count = 6, mass_kg = 9.6, clause = Jt + " 6.3 / 6.4" }
            },
            file_sha256 = drawings.Append(cut).Append(bom).ToDictionary(f => Path.GetRelativePath(mfg, f),
                f => Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(f))).ToLowerInvariant())
        })!.AsObject();
        pack["pack_sha256"] = Digest(pack);
        result["manufacturing_pack"] = pack;
    }
}
