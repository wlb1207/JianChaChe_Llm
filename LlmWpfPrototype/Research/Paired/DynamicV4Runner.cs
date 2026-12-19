using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services.Simulation;
using static LlmWpfPrototype.Research.Paired.PairedSource;

namespace LlmWpfPrototype.Research.Paired;

public sealed record DynamicV4Result(string Folder, string RegistrationSha256, string DesignSha256,
    IReadOnlyDictionary<string, int> StepMap, JsonElement Summary, string Storage)
{
    public string? CadBackend { get; init; }
    public string? FidelityTier { get; init; }
    public JsonElement? LoadedClearance => Summary.TryGetProperty("clearance_3d", out var envelope)
        ? envelope : Summary.TryGetProperty("clearance", out var legacy) ? legacy : null;
}

/// <summary>Local new-design entry. No historical desk, model call, CAD process or solver retry.</summary>
public sealed class DynamicV4Runner
{
    public DeskMode Mode => DeskMode.NewDesign;
    public IReadOnlyList<PreviewDigest> PreviewAudit { get; }
    internal DynamicV4Runner(PreviewDigest[] audit) => PreviewAudit = Array.AsReadOnly(audit);
    public static DynamicV4Runner CreateNewDesign() => PairedSource.CreateNewDesign();

    public async Task<DynamicV4Result> CalculateDynamicV4Async(string study, string caseId,
        JsonObject design, JsonObject analysis, bool dryRun = true)
    {
        var folder = CaseFolder(study, caseId);
        var request = JsonSerializer.Serialize(new { study, case_id = caseId, design, analysis });
        var sha = await InvokeAsync(folder, dryRun ? "--dry-run" : "--run", request).ConfigureAwait(false);
        return await Task.Run(() => VerifyResult(folder, sha, dryRun)).ConfigureAwait(false);
    }

    // Use the digest from the original receipt when checking a previous case. Never launch a new solve.
    public async Task<DynamicV4Result> VerifyRegistrationAsync(string study, string caseId, string expectedSha256)
    {
        var folder = CaseFolder(study, caseId);
        var sha = await InvokeAsync(folder, "--verify", null).ConfigureAwait(false);
        Check(sha == expectedSha256, "登记摘要与原回执不一致。");
        return await Task.Run(() => VerifyResult(folder, sha, null)).ConfigureAwait(false);
    }

    private static string CaseFolder(string study, string caseId)
    {
        foreach (var id in new[] { study, caseId })
            Check(Regex.IsMatch(id, @"\A[A-Za-z0-9_][A-Za-z0-9_-]{0,80}\z"), "算例名称不合法。");
        return SolverResultArchive.RequireLocal(Path.Combine(RunsRoot, study, caseId));
    }

    private static async Task<string> InvokeAsync(string folder, string action, string? request)
    {
        var start = Desk.LocalPython(RegistryScript, includePackages: true, mode: DeskMode.NewDesign);
        start.ArgumentList.Add(action);
        if (request is null) start.ArgumentList.Add(folder);
        using var process = Process.Start(start) ?? throw new IOException("无法启动 Ch5 登记程序。");
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        if (request is not null) await process.StandardInput.WriteAsync(request).ConfigureAwait(false);
        process.StandardInput.Close();
        // A running MAPDL job and its archive receipt must finish together.
        await process.WaitForExitAsync().ConfigureAwait(false);
        var reply = await output.ConfigureAwait(false);
        await errors.ConfigureAwait(false);
        Check(process.ExitCode == 0 && reply.Length is > 0 and < 4096,
              "Ch5 登记或复核未通过，请核对算例目录、日志和归档回执。");
        var ok = JsonNode.Parse(reply)!;
        Check(B(ok["ok"]) && string.Equals(S(ok["folder"]), folder, StringComparison.OrdinalIgnoreCase),
              "新设计回执目录不对应。");
        return S(ok["sha256"]);
    }

    private static DynamicV4Result VerifyResult(string folder, string sha, bool? expectedDryRun)
    {
        var bytes = File.ReadAllBytes(Path.Combine(folder, "registration.json"));
        using var input = new MemoryStream(bytes, writable: false);
        Check(Hash(input) == sha && File.ReadAllText(Path.Combine(folder, "registration.sha256")).Trim() == sha,
              "登记记录摘要变化。");
        var r = JsonNode.Parse(bytes)!;
        bool dry = B(r["dry_run"]);
        Check(S(r["schema"]) == "dynamic_v4" && S(r["case_id"]) == Path.GetFileName(folder)
              && S(r["study"]) == Directory.GetParent(folder)!.Name && (expectedDryRun is null || dry == expectedDryRun)
              && !B(r["registered_only_8_cars"]) && !B(r["engineering_release"]) && I(r["solves"]) == (dry ? 0 : 1),
              "单车身份、范围或求解次数不符。");
        bool profileAudit = S(r["convention_version"]) == "0A-2D";
        if (profileAudit)
            Check(!B(r["cad_verified"]) && S(r["cad_backend"]) is "oem_native" or "apdl_concept"
                  && !string.IsNullOrWhiteSpace(S(r["fidelity_tier"])), "缺少模型来源或混入未核验的原生证据。");
        var files = r["files_sha256"]!.AsObject();
        foreach (var (name, digest) in files)
            Check(Regex.IsMatch(name, @"\A[a-z0-9_]+\.[a-z0-9]+\z") && Hash(Path.Combine(folder, name)) == S(digest),
                  "单车输入、输出或审计文件摘要不符。");
        Check(S(files["case.mac"]) == S(r["macro_sha256"]) && S(files["design.json"]) == S(r["design_sha256"])
              && S(files["analysis.json"]) == S(r["analysis_sha256"]) && files.ContainsKey("summary.json")
              && JsonNode.DeepEquals(files["adaptive_body_extremes.tsv"], r["cad_extremes_sha256"]),
              "登记设计或输入文件缺失。");
        JsonNode ReadCase(string name) => JsonNode.Parse(File.ReadAllBytes(Path.Combine(folder, name)))!;
        var summary = ReadCase("summary.json");
        var steps = r["step_map"]!.AsObject().ToDictionary(e => e.Key, e => I(e.Value));
        Check(steps.Count > 0 && steps.Values.Order().SequenceEqual(Enumerable.Range(1, steps.Count))
              && JsonNode.DeepEquals(summary["step_map"], r["step_map"]) && !B(summary["engineering_release"]),
              "载荷步映射异常。");
        string storage = "";
        if (!dry)
        {
            Check(new[] { "case.out", "metrics.csv", "case.rst", "roof.csv", "wind_faces.csv",
                          "apdl_audit.json", "archive_receipt.json" }.All(files.ContainsKey), "缺少实算证据。");
            var audit = ReadCase("apdl_audit.json");
            var post = audit["fea_post_audit"]!;
            var results = post["steps"]!.AsObject();
            Check(new[] { r, summary, audit }.All(n => I(n["returncode"]) == 0 && I(n["ansys_errors"]) == 0
                  && I(n["ansys_warnings"]) == 0) && B(audit["ok"]) && B(post["ok"])
                  && S(audit["meta"]!["convention_version"]) == S(r["convention_version"])
                  && S(audit["meta"]!["mac_sha256"]) == S(r["macro_sha256"])
                  && JsonNode.DeepEquals(audit["meta"]!["step_map"], r["step_map"])
                  && results.Count == steps.Count && steps.All(kv => I(results[kv.Key]!["index"]) == kv.Value),
                  "日志、独立审计或结果步不符合登记。");
            if (profileAudit)
            {
                var clearance = post["clearance_3d"]!;
                var minimum = clearance["minimum"]!;
                var level = summary["level_c"]!;
                Check(!B(level["engineering_release"]) && !B(clearance["engineering_release"])
                      && S(clearance["model"]!["rotation_unit"]) == "rad"
                      && JsonNode.DeepEquals(level["deficit_mm"], clearance["deficit_mm"])
                      && JsonNode.DeepEquals(level["signed_clearance_mm"], minimum["clearance_mm"])
                      && JsonNode.DeepEquals(level["required_mm"], clearance["required_mm"])
                      && JsonNode.DeepEquals(clearance, summary["clearance_3d"])
                      && JsonNode.DeepEquals(post["clearance"], summary["clearance"])
                      && JsonNode.DeepEquals(level["control"], minimum)
                      && steps.ContainsKey(S(minimum["step"])) && I(minimum["element"]) > 0
                      && D(minimum["station"]) is >= 0 and <= 1 && S(minimum["side"]) is "L" or "R"
                      && steps.All(s => clearance["by_step"]![s.Key]?["beam"]?["minimum"] != null &&
                                        clearance["by_step"]![s.Key]?["shell"]?["minimum"] != null),
                      "三维加载净空与独立结果审计不一致。");
            }
            var receipt = ReadCase("archive_receipt.json");
            Check(JsonNode.DeepEquals(receipt, r["archive_receipt"]) && JsonNode.DeepEquals(receipt, summary["archive_receipt"]),
                  "归档回执与本次登记不对应。");
            storage = SolverResultArchive.DescribeSubmission(receipt.Deserialize<JsonElement>());
        }
        else Check(S(r["status"]) == "DRY_RUN" && r["archive_receipt"] is null && !B(summary["solved"]),
                   "离线登记不能包含求解或归档回执。");
        return new(folder, sha, S(r["design_sha256"]), steps, summary.Deserialize<JsonElement>(), storage)
        {
            CadBackend = r["cad_backend"]?.GetValue<string>(),
            FidelityTier = r["fidelity_tier"]?.GetValue<string>()
        };
    }
}
