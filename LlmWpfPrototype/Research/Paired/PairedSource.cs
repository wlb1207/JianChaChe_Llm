using System.Diagnostics;
using System.IO;
using LlmWpfPrototype.Services.Simulation;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Services.Design;
namespace LlmWpfPrototype.Research.Paired;

public enum DeskMode { HistoricalReplay, NewDesign }

public sealed record PreviewDigest(string File, string Baseline, string? Actual)
{
    public bool Matches => Actual == Baseline;
}

// Only historical replay consumes the pinned evidence and the frozen Preview engine.
internal static class PairedSource
{
    private static string Configured(string name, string fallback)
    {
        var value = Environment.GetEnvironmentVariable(name)?.Trim();
        var path = string.IsNullOrEmpty(value) ? fallback : value;
        Check(Path.IsPathFullyQualified(path), "请配置绝对路径。");
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
    }

    public static string Base => Configured("JC_PAIRED_BASE", @"E:\Codex\ChatGPT\main-code-20261215");
    public static string Python => Configured("JC_PYTHON_EXE", @"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe");
    public static string Artifact => Configured("JC_PAIRED_ARTIFACT", Path.Combine(Base, @"artifacts\host_design_20261217"));
    public static string TempDir => Configured("JC_PAIRED_TEMP", Path.Combine(Base, @"runtime\Temp"));
    public static string RunsRoot => SolverResultArchive.RunsRoot;
    public static string RegistryScript
    {
        get
        {
            const string relative = @"ThesisExperiments\Ch5_CrossSectionDesign";
            string[] options = [Path.Combine(Services.AppPaths.ProjectRoot, "..", relative),
                                Path.Combine(Sources(), @"..\..\..", relative)];
            var root = Configured("JC_CH5_ROOT", options.FirstOrDefault(d =>
                File.Exists(Path.Combine(d, "dynamic_case_registry.py"))) ?? options[0]);
            return Path.Combine(root, "dynamic_case_registry.py");
        }
    }
    public static string Hash(Stream s)=>Convert.ToHexString(SHA256.HashData(s)).ToLowerInvariant();
    public static string Hash(string p){using var stream=File.OpenRead(p);return Hash(stream);}
    public static void Check(bool yes,string reason){if(!yes)throw new InvalidDataException(reason);}
    public static int I(JsonNode? n)=>n!.GetValue<int>();
    public static double D(JsonNode? n)=>n!.GetValue<double>();
    public static string S(JsonNode? n)=>n!.GetValue<string>();
    public static bool B(JsonNode? n)=>n!.GetValue<bool>();

    public static string ReviewHome => Path.Combine(Base, @"outputs\桥检车_同桥改型验证");
    private static string Sources([System.Runtime.CompilerServices.CallerFilePath] string path="") =>
        Path.GetDirectoryName(path) ?? string.Empty;
    private static string ModuleHome()
    {
        var options = new[] { Path.Combine(AppContext.BaseDirectory,@"Research\Paired"),
            Path.Combine(Services.AppPaths.ProjectRoot,@"Research\Paired"), Sources() };
        return options.FirstOrDefault(d=>File.Exists(Path.Combine(d,@"Evidence\measured.json")))
            ?? throw new InvalidDataException("缺少预检配套资料，请保留 Research/Paired 下的 Evidence 和 Preview。");
    }
    private static string PreviewHome => Path.Combine(ModuleHome(),"Preview");
    public static string Script => Path.Combine(PreviewHome,"preview.py");
    public static string SolverScript => Path.Combine(ModuleHome(),@"Solver\recheck.py");
    public static string SolverReference => Path.Combine(ModuleHome(),@"Evidence\solver-reference.json");
    private static readonly (string File,string Hash)[] Required = [
        (@"envelope_solver.py","84f181be2b966d1365c19b93135fc6a642460e46cbd10be85821d9d4cf2fd297"),
        (@"envelope_solver_v2.py","35db1c405ea35d7bfba2727c02c21cfb8eb66d00b7f29e1c8f57a75697d07d7d"),
        (@"continuous_envelope.py","e3f82cbf900276597e52253fa55a469aacd9f90e34b43e185250d522ad13901b"),
        (@"bridge_outline.py","27c1948fb0235a31c221816be8d36b2918006837776ea4cf596171c2156eadc4"),
        (@"bridge_design.py","abf263ddfa29fbf212ae6f7515ac54796ed3a458bff0e74979b32ea878a81736"),
        (@"project_loads.py","2ba54311d57c99e49a1c29cea51fe0fb99334969c6f01ee23ee7e729e7a01b27"),
        (@"design_contract.py","0493c86fbb49f5d316c172580faddbe71a91b9fce8212fba1d46ebeb8e55ac78"),
        (@"adaptive_layout.py","37779f8589657d560fa515466fb6e57c095ddfb853be2c17cde8dadb4443b920"),
        (@"scope_review.py","be2942061d7217d396e322fe2fa52e081e0f1597f06af9393f2e6a6bd2f2f3f9"),
        (@"fixed_span.py","2492456828936705967f5bd1c3c2e85a1570eeb6023e4f326ef28bc0a4b53b36"),
        (@"section_body_audit.py","d07d1f069d72ddecbd71a9519995685eed5f8e9317da926b9c10ec16f07718b5"),
        (@"span_plan.py","9d755921001a2304a5890c7caffdaf9e3612b51f9e3a3dcc51141f51601276e1"),
        (@"build_parametric_apdl.py","75d2c545ea5616ae7695977323976f9de79501d010399ace6ffd4c303a2744dc"),
        (@"preview_checks.py","40b65d75f9b31b198cd6bae15c4e1fa1bb84a281751fafe55dc3c6ca594b6ab8"),
        (@"chord_guard.py","bdcddf8339d78ea7cff1bad01ddabb35015bc88150c93bfa95d1b5d3aacb09e9"),
        (@"preview.py","0439b4439167f132d2b135d6f3a3d27f746627c049d3a876046f661bdfc13fa6"),
        (@"template.json","485207af637b26c967cfda88caa4d3c8c91331ac3c7d2b90bdc2d905cb5b18ca"),
        (@"bridge_data\baseline_active_lines.csv","0f02afad263efda3e245a7ab5a15c97d464f079c1900848964eb557e3774484b"),
    ];
    public static PreviewDigest[] AuditPreviewDigests(string? directory = null)
    {
        // Do not resolve ModuleHome for v4. A Ch5-only deployment need not contain Evidence.
        directory ??= new[] { Path.Combine(AppContext.BaseDirectory, @"Research\Paired\Preview"),
            Path.Combine(Services.AppPaths.ProjectRoot, @"Research\Paired\Preview"),
            Path.Combine(Sources(), "Preview") }.FirstOrDefault(Directory.Exists);
        return Required.Select(item =>
        {
            string? actual = null;
            try { if (directory is not null) actual = Hash(Path.Combine(directory, item.File)); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { /* missing or unreadable */ }
            var entry = new PreviewDigest(item.File, item.Hash, actual);
            if (!entry.Matches) Trace.TraceWarning("Preview {0} expected {1}, actual {2}",
                entry.File, entry.Baseline, entry.Actual ?? "unavailable");
            return entry;
        }).ToArray();
    }

    public static PreviewDigest[] VerifyPreview(bool strict)
    {
        var entries = AuditPreviewDigests(strict ? PreviewHome : null);
        if (strict)
        {
            Check(entries.All(x => x.Matches), "本地预检程序变化，请核对版本。");
            Directory.CreateDirectory(TempDir);
        }
        return entries;
    }

    public static void VerifyPreview() => VerifyPreview(strict: true);

    public static DynamicV4Runner CreateNewDesign() => new(VerifyPreview(strict: false));
    private static (string File,string Digest) Input(string name) => name switch
    {
        "original" => (@"Evidence\original.json","d53db2199b9671122f202882be1671c197ed4dde3c3a267b4ab585d12d6e5ead"),
        "figures" => (@"Evidence\figures.json","c294b1298b57bacf3840111e1cff4067aff319cccd1150e5010de61dbb2b274f"),
        "turns" => (@"Evidence\turns.json","85a4855011e30aca8c3bfae73c8ceefdd9bca6f9d71f6bbd3dea7231c50a7d54"),
        "measured" => (@"Evidence\measured.json","f2e862e88a022e2eb6453f7a649401baf65fe74b63ff018e878caf68187aa869"),
        "bridges" => (@"Evidence\bridges.json","3308a0942900a7cc0fc855f264810e25cef42acefd9c627aaa6ff92317e05559"),
        "mass-pairs" => (@"Evidence\mass-pairs.json","f8fa1011e130bcc6dbc6618e9ab21e5a758aa19790848cc4dfc46a28086355fe"),
        _ => throw new InvalidDataException("未登记的本地数据。")
    };
    internal static void VerifyEvidence(string name, byte[] raw) =>
        Check(ChatGptVehicleChoice.Hash(raw) == Input(name).Digest, "本地数据版本不符。请核对研究资料。");

    public static Stream Resource(string name)
    {
        byte[] raw = File.ReadAllBytes(Path.Combine(ModuleHome(), Input(name).File));
        VerifyEvidence(name, raw);
        return new MemoryStream(raw, false);
    }
    public static JsonNode Read(string name)
    {
        using var io = Resource(name);
        return JsonNode.Parse(io) ?? throw new InvalidDataException("研究资料为空。");
    }
    public static Desk Create()
    {
        VerifyPreview();
        var original = Read("original");
        var data = Read("measured");
        var turns = Read("turns").AsArray();
        Check(!B(data["preview_only"]) && S(data["host"]) == S(original["system"]!["sha256"]),
            "历史平台版本不对应。");
        Replay(original,turns,data);
        return new Desk(original,Read("figures"),turns,data);
    }
    private static int Replay(JsonNode orig,JsonArray turns,JsonNode data){
        Check(!B(orig["release"])&& !B(data["release"])&&S(orig["seal"])==S(data["seal"])&&
            I(data["calls"])==0&&I(orig["request_count"])==6&&turns.Count==6,"关联记录有误。");
        var initial=ChatGptVehicleChoice.Read(Encoding.UTF8.GetBytes(S(turns[0]!["numbers"])));
        int good=0;var used=new List<int>();
        foreach(JsonNode? row in turns){
            var q=row!;int slot=I(q["slot"]);string numbers=S(q["numbers"]);
            var values=ChatGptVehicleChoice.Read(Encoding.UTF8.GetBytes(numbers));
            var reverse=B(q["reversed"]);string phase=S(q["phase"]);
            var baseline=values with{candidates=initial.candidates};
            var req=ChatGptVehicleChoice.Request(baseline,phase,reverse);
            Check(req.Numbers==numbers&&ChatGptVehicleChoice.Hash(numbers)==S(q["payload"]),"请求数值摘要不符 "+slot);
            Check(ChatGptVehicleChoice.Hash(req.Instructions)==S(q["instructions"]),"提示文本摘要不符 "+slot);
            Check(values.brief.SequenceEqual(orig["brief"]!.AsArray().Select(D))&&values.results.Length==I(q["depth"])&&
                I(q["requests"])==1&&I(q["http"])==200,"输入或请求登记已变更 "+slot);
            foreach(var r in values.results.Select((v,i)=>(v,i)))
                Check(r.v.SequenceEqual(orig["cars"]![r.i]!["metrics"]!.AsArray().Select(D)),"决策反馈与原始结果不对应。");
            if(slot==3){Check(!B(q["valid"])&&!B(q["used"])&&q["decision"]==null,"第三次必须保留失败记录。");continue;}
            var z=ChatGptVehicleChoice.Validate(S(orig["system"]!["model"]),S(orig["system"]!["sha256"]),baseline,phase,reverse,
                q["decision"]!.ToJsonString(),0,I(q["ms"]));
            Check(z.stateVerified&&z.actionVerified&&z.selectionAllowed&&B(q["valid"])&&B(q["used"])!=reverse,"决策未通过原平台扩展的验证。");
            DecisionAudit.ConfirmHistory(baseline,z);
            good++;
            if(!reverse)used.Add(z.decision.id);
        }
        Check(good==5&&used.SequenceEqual(new[]{3,16,12,3}),"回放顺序错误。");
        Check(DecisionAudit.RepeatOf(turns[1]!,turns[2]!)==DecisionAudit.Repeat.Incomplete &&
            DecisionAudit.RepeatOf(turns[3]!,turns[4]!)==DecisionAudit.Repeat.Consistent,
            "倒序检查无法复现。");
        return good;
    }
}
