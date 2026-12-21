using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;
using Microsoft.Data.Sqlite;
using Microsoft.VisualBasic.FileIO;

namespace LlmWpfPrototype.Services.Knowledge;

public sealed record UnifiedEngineeringKnowledgeHit(
    string StoreId, string SourceId, string Title, string Snippet, string Provenance);

public sealed record UnifiedEngineeringKnowledgePackage(
    string Question, IReadOnlyList<string> Stores, int TopK,
    IReadOnlyList<UnifiedEngineeringKnowledgeHit> Hits, IReadOnlyDictionary<string, int> StoreCounts)
{
    public int HitCount => Hits.Count;
    public IReadOnlyList<string> UnavailableStores { get; init; } = [];
}

/// <summary>topK is per store. An explicit empty subset disables retrieval for ablations.</summary>
public sealed class UnifiedEngineeringKnowledgeService
{
    public static readonly IReadOnlyList<string> StoreIds =
        ["standards", "cases", "mother_vehicle", "parameter_constraints", "functional_modules", "simulation_knowledge"];

    private const string Lab = "ThesisExperiments/Ch5_CrossSectionDesign/";
    private const string Space = Lab + "design_space_contract.json";
    private const string Lock = "docs/physics_convention_lock.json";
    private const string Report = "docs/wave3_3b_closed_loop_unification.json";
    private const string Catalog = "LlmWpfPrototype/Config/material-catalog.json";
    private readonly LocalKnowledgeSearchService _standards;
    private readonly string _root;
    private readonly string? _databasePath;

    public UnifiedEngineeringKnowledgeService(string? root = null, LocalKnowledgeSearchService? standards = null,
        string? databasePath = null)
    {
        _root = Path.GetFullPath(root ?? Path.Combine(Path.GetDirectoryName(
            CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!, "..", ".."));
        _databasePath = databasePath;
        _standards = standards ?? new(new KnowledgeBaseLoader(Path.Combine(_root, "LlmWpfPrototype")));
    }

    public UnifiedEngineeringKnowledgePackage Query(string question, IEnumerable<string>? stores = null, int topK = 3)
    {
        var selected = (stores ?? StoreIds).Distinct(StringComparer.Ordinal).ToArray();
        if (selected.Any(s => !StoreIds.Contains(s))) throw new ArgumentException("未知工程知识库", nameof(stores));
        var limit = Math.Clamp(topK, 1, 20);
        var hits = new List<UnifiedEngineeringKnowledgeHit>();
        var counts = StoreIds.ToDictionary(id => id, _ => 0);
        var unavailable = new List<string>();
        var tokens = Regex.Matches(question, @"[a-zA-Z0-9_.-]+|[\u4e00-\u9fff]{2,}")
            .Select(m => m.Value).ToHashSet(StringComparer.OrdinalIgnoreCase);
        foreach (var word in tokens.Where(t => t[0] >= '\u4e00').ToArray())
            for (int i = 0; i < word.Length - 1; i++) tokens.Add(word.Substring(i, 2));
        int Score(UnifiedEngineeringKnowledgeHit h) => tokens.Sum(t =>
            (h.Title.Contains(t, StringComparison.OrdinalIgnoreCase) ? 3 : 0) +
            (h.Snippet.Contains(t, StringComparison.OrdinalIgnoreCase) || h.SourceId.Contains(t, StringComparison.OrdinalIgnoreCase) ? 1 : 0));

        var physics = new Lazy<JsonElement>(() => JsonSerializer.Deserialize<JsonElement>(File.ReadAllBytes(Path.Combine(_root, Lock))));
        var space = new Lazy<JsonElement>(() => JsonSerializer.Deserialize<JsonElement>(Verified(Space,
            physics.Value.GetProperty("wave2_2d").GetProperty("contract_sha256"))));
        foreach (var store in selected)
        {
            try
            {
                var rows = store switch
                {
                    "standards" => Standards(question),
                    "cases" => Cases(physics.Value),
                    "mother_vehicle" => Mother(space.Value, physics.Value),
                    "parameter_constraints" => Parameters(space.Value, physics.Value),
                    "functional_modules" => Modules(physics.Value),
                    "simulation_knowledge" => Simulation(physics.Value),
                    _ => throw new ArgumentException(nameof(stores))
                };
                var selectedHits = (store == "standards" ? rows : rows.OrderByDescending(Score)).Take(limit).ToArray();
                hits.AddRange(selectedHits);
                counts[store] = selectedHits.Length;
                if (selectedHits.Length == 0 && store != "standards") unavailable.Add(store);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException
                or JsonException or KeyNotFoundException or InvalidOperationException or FormatException or MalformedLineException)
            {
                unavailable.Add(store); // An unavailable source is not a hit.
            }
        }
        return new(question, selected, limit, hits, counts) { UnavailableStores = unavailable };
    }

    private byte[] Verified(string path, JsonElement digest)
    {
        var bytes = File.ReadAllBytes(Path.Combine(_root, path));
        if (!Convert.ToHexString(SHA256.HashData(bytes)).Equals(digest.GetString(), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("知识源校验失败");
        return bytes;
    }

    private IEnumerable<UnifiedEngineeringKnowledgeHit> Standards(string question)
    {
        var result = _standards.Search(question);
        if (result.HasError) throw new InvalidDataException("规范来源不可用");
        foreach (var hit in result.Hits)
        {
            var text = Regex.Replace(hit.FullText, @"\s+", " ").Trim();
            if (text.Length == 0 || string.IsNullOrWhiteSpace(hit.SourceDocument)) continue;
            yield return new("standards", hit.SourceDocument, $"{hit.Standard} · {hit.Title}",
                text[..Math.Min(text.Length, 420)], $"LocalKnowledgeSearchService / {hit.ChunkId} / {hit.Clause}");
        }
    }

    private static IEnumerable<Dictionary<string, string>> Csv(byte[] data)
    {
        using var reader = new TextFieldParser(new MemoryStream(data), Encoding.UTF8, true);
        reader.SetDelimiters(",");
        var header = reader.ReadFields() ?? throw new InvalidDataException();
        if (header.Distinct().Count() != header.Length) throw new InvalidDataException();
        while (!reader.EndOfData)
        {
            var fields = reader.ReadFields();
            if (fields?.Length != header.Length) throw new InvalidDataException();
            yield return header.Zip(fields).ToDictionary(p => p.First, p => p.Second);
        }
    }

    private IEnumerable<UnifiedEngineeringKnowledgeHit> Cases(JsonElement physics)
    {
        const string dataset = Lab + "clean_pigp_v3_dataset.csv";
        var a = physics.GetProperty("wave3_3a");
        var audit = Csv(File.ReadAllBytes(Path.Combine(_root, Lab + "pigp_legacy_217_audit.csv"))).ToList();
        if (audit.Count != 217 || audit.Count != a.GetProperty("legacy_217").GetProperty("quarantined").GetInt32()
            || audit.Any(r => r["classification"] != "QUARANTINED" || r["train_eligible_clean_0a_3a"] != "False"))
            throw new InvalidDataException("旧样本未隔离");
        var pool = a.GetProperty("clean_pool");
        var allowed = pool.GetProperty("archived_case_ids").EnumerateArray().Select(x => x.GetString()).ToHashSet();
        var rows = Csv(Verified(dataset, a.GetProperty("dataset_sha256"))).ToList();
        if (rows.Count != pool.GetProperty("count").GetInt32() || !allowed.SetEquals(rows.Select(r => r["case_id"])))
            throw new InvalidDataException("Clean 清单不一致");
        foreach (var r in rows)
        {
            if (r["classification"] != "CLEAN_0A_3A" || r["archive_status"] != "ARCHIVED" ||
                JsonSerializer.Deserialize<JsonElement>(r["archive_receipt"]).GetProperty("case_pending").GetInt32() != 0)
                throw new InvalidDataException("非 Clean 样本");
            var id = r["case_id"];
            yield return new("cases", dataset + "#" + id, "Clean 案例 · " + id,
                $"{r["material"]} · {r["brace_topology"]} · 倾角 {double.Parse(r["arm_angle_deg"], CultureInfo.InvariantCulture):F4}° · " +
                $"{r["n1"]}×{r["n2"]} · {double.Parse(r["mass_kg"], CultureInfo.InvariantCulture):F2} kg",
                $"CLEAN_0A_3A / ARCHIVED / {audit.Count} QUARANTINED excluded / RST {r["rst_sha256"]}");
        }
        var report = JsonSerializer.Deserialize<JsonElement>(Verified(Report, physics.GetProperty("wave3_3b").GetProperty("report_sha256")));
        foreach (var group in report.GetProperty("repair_and_controls").EnumerateObject())
        {
            var row = group.Value.GetProperty("final");
            var status = row.GetProperty("status").GetString();
            if (row.GetProperty("steps").GetInt32() != 11 || row.GetProperty("errors").GetInt32() != 0 ||
                row.GetProperty("warnings").GetInt32() != 0 || status != Wave3BClosedLoopGovernance.ApdlConceptVerifiedPendingCad)
                continue;
            var id = row.GetProperty("case_id").GetString();
            yield return new("cases", Report + "#" + id, "3B 断面修复 · " + id,
                $"3D 旋转净空 {row.GetProperty("clearance_mm").GetDouble():F4} mm · {status}",
                $"wave3_3b / RST {row.GetProperty("rst_sha256")} / excluded from 3A training");
        }
        foreach (var item in DatabaseCases()) yield return item;
    }

    private List<UnifiedEngineeringKnowledgeHit> DatabaseCases()
    {
        var path = _databasePath ?? EngineeringDatabaseService.AmbientOverrideForTests?.DatabasePath ??
            Environment.GetEnvironmentVariable("JC_ENGINEERING_DATABASE_PATH") ??
            EngineeringDatabaseService.ResolveDefaultDatabasePath();
        var rows = new List<UnifiedEngineeringKnowledgeHit>();
        if (!File.Exists(path)) return rows;
        try
        {
            using var connection = new SqliteConnection(new SqliteConnectionStringBuilder
                { DataSource = path, Mode = SqliteOpenMode.ReadOnly, Pooling = false, DefaultTimeout = 1 }.ToString());
            connection.Open();
            using var command = connection.CreateCommand();
            command.CommandText = """
                SELECT case_code,gates_passed_count FROM design_cases
                WHERE instr(upper(case_code||title||scene_tags||release_tag||notes),'QUARANTINED')=0
                AND is_official_release=1 ORDER BY id DESC LIMIT 100
                """;
            using var reader = command.ExecuteReader();
            while (reader.Read())
                rows.Add(new("cases", "design_cases#" + reader.GetString(0), "工程经验 " + reader.GetString(0),
                    $"历史门控通过 {reader.GetInt32(1)} 项，仅供检索。", "EngineeringDatabaseService / SQLite read-only / design_cases"));
        }
        catch (SqliteException) { /* The sealed clean indices are independent of the optional desktop DB. */ }
        return rows;
    }

    private static IEnumerable<UnifiedEngineeringKnowledgeHit> Mother(JsonElement space, JsonElement physics)
    {
        var points = space.GetProperty("cad_verified_domain").GetProperty("verified");
        var angle = physics.GetProperty("wave2_2b").GetProperty("angle_lock");
        yield return new("mother_vehicle", Space + "#cad_verified_domain", "结构母型 · 倾角与 CAD 绑定域",
            $"{points.GetArrayLength()} 个绑定点。名义设计倾角 {angle.GetProperty("tread_feature_deg").GetDouble()}°，原生实测弦杆轴线 " +
            $"atan2(28,45)={angle.GetProperty("structural_chord_deg").GetDouble():F4}°。只认逐项绑定。",
            $"{Space} / {Lock}#wave2_2b.angle_lock");
        foreach (var point in points.EnumerateArray())
        {
            var name = point.GetProperty("copy").GetString()!;
            yield return new("mother_vehicle", Space + "#" + name, name,
                "绑定参数 " + string.Join(", ", point.GetProperty("parameters").EnumerateArray().Select(v => v.GetDouble())),
                $"cad_verified_domain / design SHA-256 {point.GetProperty("design_sha256")}");
        }
    }

    private IEnumerable<UnifiedEngineeringKnowledgeHit> Parameters(JsonElement space, JsonElement physics)
    {
        var specs = space.GetProperty("search_domain").GetProperty("catalogue").GetProperty("ids");
        var native = space.GetProperty("native_copy");
        var start = native.GetProperty("portal7_y_mm").GetInt32();
        var gap = native.GetProperty("portal7_linked_gap_mm").GetInt32();
        var range = physics.GetProperty("wave2_2e").GetProperty("angle").GetProperty("range_deg");
        var cards = VehicleMaterialCatalogService.ReadForKnowledge(Path.Combine(_root, Catalog)).Materials;
        var custom = cards.Count(c => c.CustomMaterialSource);
        yield return new("parameter_constraints", Space + "#search_domain.catalogue", "规格、材料与踏步倾角约束",
            $"{specs.GetArrayLength()} 规格 · {cards.Count - custom} 种内置材料 + {custom} 种自定义。h>{start} mm 时门架 7 偏移 " +
            $"h−{start}+{gap} mm，等值须复核接触。踏步舒适度筛查 {range[0].GetDouble()}°–{range[1].GetDouble()}°。",
            $"portal_interface.offset_for / {Lock}#wave2_2c.portal7 / {Catalog}");
        foreach (var card in cards)
            yield return new("parameter_constraints", (card.CustomMaterialSource ? "custom-materials.json" : Catalog) + "#" + card.Code,
                card.Code, $"E={card.ElasticModulusMpa} MPa · ρ={card.DensityKgPerM3} kg/m³ · 屈服 {card.YieldStrengthMpa} MPa · " +
                string.Join(", ", card.AllowedZones), card.CustomMaterialSource ? "用户材料，须复核原生 SW 材质，禁用代理" : "VehicleMaterialCatalogService");
        foreach (var spec in specs.EnumerateArray())
            yield return new("parameter_constraints", Space + "#" + spec, spec.GetString()!, "规格目录 " + spec, "search_domain.catalogue.ids");
    }

    private static IEnumerable<UnifiedEngineeringKnowledgeHit> Modules(JsonElement physics)
    {
        var e = physics.GetProperty("wave2_2e");
        var tags = e.GetProperty("topology").GetProperty("tags").EnumerateArray().Select(v => v.GetString()!).ToList();
        if (!Wave2EContract.BraceTopologies.SetEquals(tags)) throw new InvalidDataException("2E 拓扑契约不一致");
        var profiles = physics.GetProperty("wave2_2d").GetProperty("geometry").GetProperty("profiles");
        yield return new("functional_modules", Lock + "#wave2_2e", "受控拓扑与桥梁断面模块",
            $"{string.Join(" / ", tags)} · 半节 {e.GetProperty("asymmetric").GetProperty("half_bay_mm").GetDouble()} mm · " +
            $"左右非对称斜臂 · 2D 多轮廓 {string.Join(", ", profiles.EnumerateArray())}。拓扑重组限 APDL_CONCEPT。",
            $"Wave2EContract / {Lock}#wave2_2d.geometry");
    }

    private static IEnumerable<UnifiedEngineeringKnowledgeHit> Simulation(JsonElement physics)
    {
        var b = physics.GetProperty("wave3_3b");
        var p16 = physics.GetProperty("wave3_3a").GetProperty("plate100").GetProperty("local_p16");
        var mesh = string.Join(" / ", p16.EnumerateArray().Select(v => $"{v.GetProperty("mesh_mm").GetDouble()} mm → {v.GetProperty("peak_mpa")} MPa"));
        var steps = physics.GetProperty("wave1_1c").GetProperty("step_map").EnumerateObject().Count();
        var gates = string.Join(" / ", b.GetProperty("ood_states").EnumerateObject().Select(v => v.Value.GetString()));
        yield return new("simulation_knowledge", Lock + "#wave3_3b", "仿真口径与闭环验收",
            $"{b.GetProperty("convention_version")} · {steps} 步工况 · 6-DOF 平衡 · 3D 旋转净空。Clean PI-GP 三态 OOD {gates}。" +
            $"plate100 局部 P16 {mesh}，仅 40 mm 入池，局部峰值未证收敛。", $"{Lock}#wave3_3a.plate100 / {Lock}#wave3_3b.ood_states");
    }
}
