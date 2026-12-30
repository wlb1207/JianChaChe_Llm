using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Rag;

// A fresh Windows checkout can have mixed LF/CRLF conventions. Stage only the exact bytes
// pinned by the existing manifests. The shipping loader, disclosure policy and sources stay intact.
internal static class OfflineKnowledgeSnapshot
{
    internal static void Prepare()
    {
        var repo = AppPaths.RepositoryRoot ?? throw new DirectoryNotFoundException("Missing checkout.");
        var output = AppPaths.RequireWorkPath(AppContext.BaseDirectory);
        var allowed = Path.Combine(repo, "Tests", "RagEntryChecks", ".build_out") + Path.DirectorySeparatorChar;
        if (!output.StartsWith(allowed, StringComparison.OrdinalIgnoreCase)) return;
        const string lab = "ThesisExperiments/Ch5_CrossSectionDesign/";
        const string kb = "LlmWpfPrototype/KnowledgeBase/";
        const string manifest = kb + "knowledge_base_manifest.json";
        const string physics = "docs/physics_convention_lock.json";
        var pins = new Dictionary<string, string> { [manifest] = KnowledgeBaseLoader.ManifestSha256 };
        using var index = JsonDocument.Parse(Checked(File.ReadAllBytes(Path.Combine(repo, manifest)),
            KnowledgeBaseLoader.ManifestSha256, manifest));
        foreach (var pack in index.RootElement.GetProperty("packs").EnumerateArray())
        {
            if (pack.TryGetProperty("rulesSha256", out var rules))
                pins[kb + pack.GetProperty("rulesFile").GetString()] = rules.GetString()!;
            foreach (var row in pack.GetProperty("rules").EnumerateArray())
            {
                var file = row.GetProperty("sourceDocument").GetString()!;
                if (file.StartsWith("verified/", StringComparison.Ordinal)) file = pack.GetProperty("packId").GetString() + "/" + file;
                pins[kb + file] = row.GetProperty("sha256").GetString()!;
            }
        }
        using var evidence = JsonDocument.Parse(File.ReadAllBytes(Path.Combine(repo, physics)));
        pins[lab + "design_space_contract.json"] = evidence.RootElement.GetProperty("wave2_2d").GetProperty("contract_sha256").GetString()!;
        pins["docs/wave3_3b_closed_loop_unification.json"] = evidence.RootElement.GetProperty("wave3_3b").GetProperty("report_sha256").GetString()!;
        var changes = new Dictionary<string, byte[]>();
        foreach (var (file, expected) in pins)
        {
            var bytes = File.ReadAllBytes(Path.Combine(repo, file));
            var pinned = Checked(bytes, expected, file);
            if (!ReferenceEquals(bytes, pinned)) changes.Add(file, pinned);
        }
        if (changes.Count == 0) return;

        var root = Path.Combine(output, "verification", Guid.NewGuid().ToString("N")[..8]);
        var inputs = new[]
        {
            physics, lab + "pigp_legacy_217_audit.csv", lab + "clean_pigp_v3_dataset.csv",
            "LlmWpfPrototype/Config/material-catalog.json", "LlmWpfPrototype/Config/engineering-knowledge-catalog.json",
            // The existing application-path check requires the real script beside the exported data.
            lab + "wave4d_screening.py", lab + "build_parametric_apdl.py"
        };
        foreach (var file in inputs.Concat(pins.Keys).Concat(index.RootElement.GetProperty("packs").EnumerateArray()
                     .Select(p => kb + p.GetProperty("rulesFile").GetString())).Distinct())
        {
            var target = AppPaths.RequireWorkPath(Path.Combine(root, file));
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            if (changes.TryGetValue(file, out var bytes)) File.WriteAllBytes(target, bytes);
            else File.Copy(Path.Combine(repo, file), target);
        }
        foreach (var (file, bytes) in changes.Where(p => p.Key.StartsWith(kb, StringComparison.Ordinal)))
        {
            var copy = AppPaths.RequireWorkPath(Path.Combine(output, "KnowledgeBase", file[kb.Length..]));
            // Fail on a missing or altered output too. Never repair anything except line endings
            // or write through a possible build hard link to the original document.
            var current = File.ReadAllBytes(copy);
            if (current.AsSpan().SequenceEqual(bytes)) continue;
            if (!Checked(current, pins[file], file).AsSpan().SequenceEqual(bytes))
                throw new InvalidDataException("Offline output differs from pinned source: " + file);
            var temp = copy + "." + Guid.NewGuid().ToString("N")[..8] + ".verified";
            using (var stream = File.Open(temp, FileMode.CreateNew, FileAccess.Write)) stream.Write(bytes);
            File.Move(temp, copy, overwrite: true);
        }
        Environment.SetEnvironmentVariable("JC_PARAMETRIC_APDL_SCRIPT", Path.Combine(root, lab, "build_parametric_apdl.py"));
        Console.WriteLine($"Offline inventory: {changes.Count} line-ending conversions verified against existing SHA-256 pins in test output.");
    }

    private static byte[] Checked(byte[] original, string expected, string file)
    {
        bool Match(byte[] data) => Convert.ToHexString(SHA256.HashData(data)).Equals(expected, StringComparison.OrdinalIgnoreCase);
        if (Match(original)) return original;
        var utf8 = new UTF8Encoding(false, true);
        var lf = utf8.GetString(original).Replace("\r\n", "\n", StringComparison.Ordinal);
        foreach (var candidate in new[] { utf8.GetBytes(lf), utf8.GetBytes(lf.Replace("\n", "\r\n", StringComparison.Ordinal)) })
            if (Match(candidate)) return candidate;
        throw new InvalidDataException("Offline source did not match pinned bytes: " + file);
    }
}
