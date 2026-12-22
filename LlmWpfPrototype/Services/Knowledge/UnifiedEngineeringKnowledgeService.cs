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
    private const string EngineeringCatalog = "LlmWpfPrototype/Config/engineering-knowledge-catalog.json";
    private const string AuditSha256 = "05189bc9576d3a75f0640868a597ee4a429409c599a11d3458390d711c5f7d70";
    public const string CatalogSha256 = "52c7548aec010a0846663147243602b70c72cd289c0cae74bb3ff3f1eda15337";
    private static readonly HashSet<string> StopWords = new(
        "规范 标准 工程 设计 如何 什么 要求 条文 查询 规定 依据 是否 哪些 多少 相关 怎么 关于 解释 请问 检索 资料 定义 参考 说明 技术 gb jt jtg jb nb yb mm mpa kn".Split(' '),
        StringComparer.OrdinalIgnoreCase);
    private static readonly IReadOnlyDictionary<string, string[]> OralSynonyms =
        new Dictionary<string, string[]>(StringComparer.Ordinal)
        {
            ["发软"] = ["挠度", "刚度"], ["下垂"] = ["挠度", "刚度"], ["太晃"] = ["挠度", "刚度"],
            ["生锈"] = ["腐蚀", "Q355NH", "铝合金"], ["海边"] = ["腐蚀", "Q355NH", "铝合金"],
            ["耐蚀"] = ["腐蚀", "Q355NH", "铝合金"],
            ["脚踩板"] = ["走道板", "踏板", "P11", "P16", "P18"], ["踩踏板"] = ["走道板", "踏板", "P11", "P16", "P18"],
            ["减重"] = ["轻量化", "质量", "铝合金"], ["太重"] = ["轻量化", "质量", "铝合金"],
            ["轻一点"] = ["轻量化", "质量", "铝合金"],
            ["防撞"] = ["净距", "防撞", "包络"], ["卡住"] = ["净距", "防撞", "包络"],
            ["碰梁"] = ["净距", "防撞", "包络"]
        };
    internal static bool IsSearchTerm(string t) => t.Length >= 2 && !StopWords.Contains(t) &&
        t.Any(char.IsLetterOrDigit) && !t.Equals("GB/T", StringComparison.OrdinalIgnoreCase) &&
        !t.Equals("JT/T", StringComparison.OrdinalIgnoreCase);
    private readonly bool _includeUserData;
    private readonly LocalKnowledgeSearchService _standards;
    private readonly string _root;
    private readonly string? _databasePath;

    public UnifiedEngineeringKnowledgeService(string? root = null, LocalKnowledgeSearchService? standards = null,
        string? databasePath = null, bool includeUserData = true)
    {
        _root = Path.GetFullPath(root ?? Path.Combine(Path.GetDirectoryName(
            CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!, "..", ".."));
        _databasePath = databasePath;
        _includeUserData = includeUserData;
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
        question ??= string.Empty;
        var tokens = Regex.Matches(question, @"[a-zA-Z0-9_.-]+|[\u4e00-\u9fff]{2,}")
            .Select(m => m.Value).ToHashSet(StringComparer.OrdinalIgnoreCase);
        foreach (var word in tokens.Where(t => t.Length > 0 && t[0] >= '\u4e00').ToArray())
            for (int i = 0; i < word.Length - 1; i++) tokens.Add(word.Substring(i, 2));
        var expansions = OralSynonyms.Where(pair => question.Contains(pair.Key, StringComparison.Ordinal))
            .SelectMany(pair => pair.Value).ToHashSet(StringComparer.OrdinalIgnoreCase);
        // A grade or component explicitly requested by the user outranks an
        // associated material introduced through a colloquial synonym.
        expansions.ExceptWith(tokens);
        tokens.UnionWith(expansions);
        tokens.RemoveWhere(t => !IsSearchTerm(t));

        static bool Contains(string text, string term) => term.All(char.IsAsciiDigit)
            ? Regex.IsMatch(text, @"(?<![0-9.])" + term + @"(?![0-9])", RegexOptions.CultureInvariant)
            : text.Contains(term, StringComparison.OrdinalIgnoreCase);
        var rowsByStore = ReadStores(selected);
        var corpus = rowsByStore.Values.SelectMany(rows => rows).ToArray();
        // Cap the bonus for rare literal terms. This keeps an isolated number or a
        // file-name fragment from outranking an exact domain term in short lookups.
        // In colloquial queries IDF also disambiguates the expanded vocabulary.
        var weights = tokens.Select(term =>
        {
            int frequency = corpus.Count(row => Contains(row.Title, term) ||
                Contains(row.Snippet, term) || Contains(row.SourceId, term));
            double idf = 1 + Math.Log((corpus.Length + 1d) / (frequency + 1d));
            if (expansions.Count == 0) return (term, weight: Math.Min(2.5, idf));
            return (term, weight: idf * (expansions.Contains(term) ? 0.7 : 1));
        }).ToArray();
        // Literal-only lookups retain the published title/snippet balance. With
        // synonyms, prefer exact identifiers over indirect matches first.
        var identifiers = tokens.Where(t => expansions.Count > 0 && !expansions.Contains(t) &&
                t.Any(char.IsAsciiLetter) && t.Any(char.IsAsciiDigit))
            .ToArray();
        int IdentifierMatches(UnifiedEngineeringKnowledgeHit hit) => identifiers.Count(code =>
            Contains(hit.Title, code) || Contains(hit.Snippet, code));
        double Score(UnifiedEngineeringKnowledgeHit h) => weights.Sum(t =>
            ((Contains(h.Title, t.term) ? 3 : 0) + (Contains(h.Snippet, t.term) || Contains(h.SourceId, t.term) ? 1 : 0)) * t.weight);

        foreach (var (store, rows) in rowsByStore)
        {
            if (rows.Length == 0) unavailable.Add(store);
            // The old topK included zero-score rows, so a true miss was impossible.
            var matches = rows.Select(row => (row, score: Score(row))).Where(r => r.score > 0)
                .OrderByDescending(r => IdentifierMatches(r.row)).ThenByDescending(r => r.score).Take(limit).Select(r => r.row).ToArray();
            hits.AddRange(matches);
            counts[store] = matches.Length;
        }
        return new(question, selected, limit, hits, counts) { UnavailableStores = unavailable };
    }

    /// <summary>Uncapped source inventory. Use includeUserData:false for the release snapshot.</summary>
    public IReadOnlyDictionary<string, UnifiedEngineeringKnowledgeHit[]> Inventory()
    {
        var rows = ReadStores(StoreIds);
        if (rows.Any(pair => pair.Value.Length == 0))
            throw new InvalidDataException("工程知识源不完整：" + string.Join(",", rows.Where(pair => pair.Value.Length == 0).Select(pair => pair.Key)));
        return rows;
    }

    private Dictionary<string, UnifiedEngineeringKnowledgeHit[]> ReadStores(IEnumerable<string> selected)
    {
        var result = new Dictionary<string, UnifiedEngineeringKnowledgeHit[]>(StringComparer.Ordinal);
        var physics = new Lazy<JsonElement>(() => JsonSerializer.Deserialize<JsonElement>(File.ReadAllBytes(Path.Combine(_root, Lock))));
        var space = new Lazy<JsonElement>(() => JsonSerializer.Deserialize<JsonElement>(Verified(Space,
            physics.Value.GetProperty("wave2_2d").GetProperty("contract_sha256"))));
        var quarantine = new Lazy<HashSet<string>>(() => Quarantine(physics.Value));
        var catalog = new Lazy<ILookup<string, UnifiedEngineeringKnowledgeHit>>(ReadCatalog);
        foreach (var store in selected)
        {
            try
            {
                var rows = store switch
                {
                    "standards" => Standards(),
                    "cases" => Cases(physics.Value, quarantine.Value),
                    "mother_vehicle" => Mother(space.Value, physics.Value, quarantine.Value),
                    "parameter_constraints" => Parameters(space.Value, physics.Value),
                    "functional_modules" => Modules(physics.Value),
                    "simulation_knowledge" => Simulation(physics.Value),
                    _ => throw new ArgumentException(nameof(selected))
                };
                if (store is not ("standards" or "cases")) rows = rows.Concat(catalog.Value[store]);
                result[store] = rows.ToArray();
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException
                or JsonException or KeyNotFoundException or InvalidOperationException or FormatException or MalformedLineException)
            {
                result[store] = []; // Unavailable is distinct from a valid search that matched nothing.
            }
        }
        return result;
    }

    private ILookup<string, UnifiedEngineeringKnowledgeHit> ReadCatalog()
    {
        var bytes = File.ReadAllBytes(Path.Combine(_root, EngineeringCatalog));
        if (!Convert.ToHexString(SHA256.HashData(bytes)).Equals(CatalogSha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("共享知识目录校验失败。");
        using var doc = JsonDocument.Parse(bytes);
        var rows = doc.RootElement.GetProperty("entries").Deserialize<UnifiedEngineeringKnowledgeHit[]>();
        if (doc.RootElement.GetProperty("schemaVersion").GetInt32() != 1 || rows is null ||
            rows.Select(h => h.SourceId).Distinct(StringComparer.Ordinal).Count() != rows.Length ||
            rows.Any(h => !StoreIds.Skip(2).Contains(h.StoreId) ||
                new[] { h.SourceId, h.Title, h.Snippet, h.Provenance }.Any(v =>
                    string.IsNullOrWhiteSpace(v) || v.Contains("QUARANTINED", StringComparison.OrdinalIgnoreCase))))
            throw new InvalidDataException("共享知识目录条目无效。");
        return rows.ToLookup(h => h.StoreId, StringComparer.Ordinal);
    }

    private byte[] Verified(string path, JsonElement digest)
    {
        var bytes = File.ReadAllBytes(Path.Combine(_root, path));
        if (!Convert.ToHexString(SHA256.HashData(bytes)).Equals(digest.GetString(), StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("知识源校验失败");
        return bytes;
    }

    private IEnumerable<UnifiedEngineeringKnowledgeHit> Standards()
    {
        foreach (var doc in _standards.VerifiedDocuments())
        {
            var lines = doc.Markdown.Split('\n').Where(line => !Regex.IsMatch(line, @"^(#|Source:|Topic:|Clause:|Keywords:)"));
            var text = Regex.Replace(string.Join(" ", lines), @"\s+", " ").Trim();
            var name = doc.SourceDocument.StartsWith("verified/", StringComparison.Ordinal)
                ? doc.PackId + "/" + doc.SourceDocument : doc.SourceDocument;
            yield return new("standards", "LlmWpfPrototype/KnowledgeBase/" + name,
                $"{doc.Standard} · {doc.Rule.Topic}", text[..Math.Min(text.Length, 420)],
                $"{doc.ChunkId} · {doc.Rule.Clause} · SHA-256 {doc.ContentSha256.ToLowerInvariant()}");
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

    private HashSet<string> Quarantine(JsonElement physics)
    {
        var raw = File.ReadAllBytes(Path.Combine(_root, Lab + "pigp_legacy_217_audit.csv"));
        if (!Convert.ToHexString(SHA256.HashData(raw)).Equals(AuditSha256, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("旧样本隔离清单校验失败");
        var audit = Csv(raw).ToList();
        var tags = audit.Select(r => r["run_tag"].Trim()).ToHashSet(StringComparer.OrdinalIgnoreCase);
        if (tags.Count != 217 || tags.Count != audit.Count ||
            tags.Count != physics.GetProperty("wave3_3a").GetProperty("legacy_217").GetProperty("quarantined").GetInt32() ||
            audit.Any(r => r["classification"] != "QUARANTINED" || r["hard_isolation"] != "True" ||
                r["train_eligible_clean_0a_3a"] != "False"))
            throw new InvalidDataException("旧样本未隔离");
        return tags;
    }

    private IEnumerable<UnifiedEngineeringKnowledgeHit> Cases(JsonElement physics, HashSet<string> quarantine)
    {
        const string dataset = Lab + "clean_pigp_v3_dataset.csv";
        var a = physics.GetProperty("wave3_3a");
        var pool = a.GetProperty("clean_pool");
        var allowed = pool.GetProperty("archived_case_ids").EnumerateArray().Select(x => x.GetString()).ToHashSet();
        var rows = Csv(Verified(dataset, a.GetProperty("dataset_sha256"))).ToList();
        if (rows.Count != pool.GetProperty("count").GetInt32() || !allowed.SetEquals(rows.Select(r => r["case_id"])))
            throw new InvalidDataException("Clean 清单不一致");
        foreach (var r in rows)
        {
            if (quarantine.Contains(r["case_id"].Trim()) || r["classification"] != "CLEAN_0A_3A" || r["archive_status"] != "ARCHIVED" ||
                JsonSerializer.Deserialize<JsonElement>(r["archive_receipt"]).GetProperty("case_pending").GetInt32() != 0)
                throw new InvalidDataException("非 Clean 样本");
            var id = r["case_id"];
            yield return new("cases", dataset + "#" + id, "Clean 案例 · " + id,
                $"{r["material"]} · {r["brace_topology"]} · 倾角 {double.Parse(r["arm_angle_deg"], CultureInfo.InvariantCulture):F4}° · " +
                $"{r["n1"]}×{r["n2"]} · {double.Parse(r["mass_kg"], CultureInfo.InvariantCulture):F2} kg",
                $"CLEAN_0A_3A / ARCHIVED / {quarantine.Count} QUARANTINED excluded / RST {r["rst_sha256"]}");
        }
        var report = JsonSerializer.Deserialize<JsonElement>(Verified(Report, physics.GetProperty("wave3_3b").GetProperty("report_sha256")));
        foreach (var group in report.GetProperty("repair_and_controls").EnumerateObject())
        {
            var row = group.Value.GetProperty("final");
            if (quarantine.Contains(row.GetProperty("case_id").GetString()!.Trim()))
                throw new InvalidDataException("修复记录与隔离清单重合");
            var status = row.GetProperty("status").GetString();
            if (row.GetProperty("steps").GetInt32() != 11 || row.GetProperty("errors").GetInt32() != 0 ||
                row.GetProperty("warnings").GetInt32() != 0 || status != Wave3BClosedLoopGovernance.ApdlConceptVerifiedPendingCad)
                continue;
            var id = row.GetProperty("case_id").GetString();
            yield return new("cases", Report + "#" + id, "3B 断面修复 · " + id,
                $"3D 旋转净空 {row.GetProperty("clearance_mm").GetDouble():F4} mm · {status}",
                $"wave3_3b / RST {row.GetProperty("rst_sha256")} / excluded from 3A training");
        }
        if (_includeUserData)
            foreach (var item in DatabaseCases())
                if (!quarantine.Contains(item.SourceId["design_cases#".Length..].Trim())) yield return item;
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

    private static IEnumerable<UnifiedEngineeringKnowledgeHit> Mother(JsonElement space, JsonElement physics, HashSet<string> quarantine)
    {
        var points = space.GetProperty("cad_verified_domain").GetProperty("verified").EnumerateArray()
            .Where(p => !quarantine.Contains(p.GetProperty("copy").GetString()!.Trim())).ToArray();
        var angle = physics.GetProperty("wave2_2b").GetProperty("angle_lock");
        yield return new("mother_vehicle", Space + "#cad_verified_domain", "结构母型 · 倾角与 CAD 绑定域",
            $"{points.Length} 个绑定点。名义设计倾角 {angle.GetProperty("tread_feature_deg").GetDouble()}°，原生实测弦杆轴线 " +
            $"atan2(28,45)={angle.GetProperty("structural_chord_deg").GetDouble():F4}°。只认逐项绑定。",
            $"{Space} / {Lock}#wave2_2b.angle_lock");
        foreach (var point in points)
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
        var path = Path.Combine(_root, Catalog);
        var cards = _includeUserData ? VehicleMaterialCatalogService.ReadForKnowledge(path).Materials
            : JsonSerializer.Deserialize<VehicleMaterialCatalogDocument>(File.ReadAllBytes(path),
                new JsonSerializerOptions { PropertyNameCaseInsensitive = true })!.Materials;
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
