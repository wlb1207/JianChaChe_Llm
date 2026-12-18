using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Research.Paired;
using LlmWpfPrototype.Services.Design;

internal static partial class Probe
{
    private static async Task CheckDynamicV4()
    {
        var source = typeof(DynamicV4Runner).Assembly.GetType("LlmWpfPrototype.Research.Paired.PairedSource", true)!;
        var audit = source.GetMethod("AuditPreviewDigests")!;
        var verify = source.GetMethod("VerifyPreview", [typeof(bool)])!;
        var evidence = source.GetMethod("VerifyEvidence", BindingFlags.NonPublic | BindingFlags.Static)!;
        var live = (PreviewDigest[])verify.Invoke(null, [true])!;
        Require(live.Length == 18 && live.All(x => x.Matches), "v4.historical.strict18");
        foreach (string name in new[] { "original", "figures", "turns", "measured", "bridges", "mass-pairs" })
        {
            var bytes = File.ReadAllBytes(Path.Combine(AppContext.BaseDirectory, "Research", "Paired", "Evidence", name + ".json"));
            evidence.Invoke(null, [name, bytes]);
            bytes[0] ^= 1; // memory only
            bool blocked = false;
            try { evidence.Invoke(null, [name, bytes]); }
            catch (TargetInvocationException ex) when (ex.InnerException is InvalidDataException) { blocked = true; }
            Require(blocked, "v4.evidence.strict." + name);
        }

        var root = (string)source.GetProperty("RunsRoot")!.GetValue(null)!;
        string study = "v4_test_" + Guid.NewGuid().ToString("N");
        string dir = Path.Combine(root, study);
        Directory.CreateDirectory(dir);
        string changed = Path.Combine(dir, live[0].File);
        File.WriteAllText(changed, "# offline fixture");
        var entries = (PreviewDigest[])audit.Invoke(null, [dir])!;
        Require(entries.Length == 18 && entries[0].Actual == Hash(changed).ToLowerInvariant()
            && !entries[0].Matches && entries.Skip(1).All(x => x.Actual is null), "v4.preview.report-only");
        File.Delete(changed);
        var old = Environment.GetEnvironmentVariable("JC_PAIRED_BASE");
        var oldRoot = Environment.GetEnvironmentVariable("JC_APDL_RUNS_ROOT");
        try
        {
            Environment.SetEnvironmentVariable("JC_PAIRED_BASE", Path.Combine(dir, "no_history"));
            Environment.SetEnvironmentVariable("JC_APDL_RUNS_ROOT", dir);
            var v4 = DynamicV4Runner.CreateNewDesign();
            Require(v4.Mode == DeskMode.NewDesign && v4.PreviewAudit.Count == 18 &&
                (string)source.GetProperty("RunsRoot")!.GetValue(null)! == dir &&
                (string)source.GetProperty("Artifact")!.GetValue(null)! == Path.Combine(dir, @"no_history\artifacts\host_design_20261217"),
                "v4.new-design.no-desk-or-replay");
            var car = new JsonObject { ["n1"] = 6, ["n2"] = 5, ["rated_load_kn"] = 20.0, ["wind_q_pa"] = 125.0 };
            var dry = await v4.CalculateDynamicV4Async("offline", "n65", car, new JsonObject(), dryRun: true);
            var replay = await v4.VerifyRegistrationAsync("offline", "n65", dry.RegistrationSha256);
            Require(dry.StepMap.Count == 11 && dry.StepMap["LC7_P17"] == 8 && dry.StepMap["LC10"] == 11 &&
                dry.DesignSha256 == replay.DesignSha256 && !dry.Summary.GetProperty("solved").GetBoolean()
                && !Directory.Exists(Path.Combine(dir, "no_history")) && dry.Storage == "", "v4.bridge.dry-only");
            File.AppendAllText(Path.Combine(dry.Folder, "case.mac"), "! drift");
            bool rejected = false;
            try { await v4.VerifyRegistrationAsync("offline", "n65", dry.RegistrationSha256); }
            catch (InvalidDataException) { rejected = true; }
            Require(rejected, "v4.bridge.changed-macro");
            // Remove only known files from this new dry fixture, never a solver result or an archive link.
            foreach (var name in new[] { "design.json", "analysis.json", "case.mac", "summary.json", "registration.json", "registration.sha256" })
                File.Delete(Path.Combine(dry.Folder, name));
            Directory.Delete(dry.Folder);
            Directory.Delete(Path.Combine(dir, "offline"));
            Directory.Delete(Path.Combine(dir, "_v4_tmp"));
            Directory.Delete(dir);
        }
        finally
        {
            Environment.SetEnvironmentVariable("JC_PAIRED_BASE", old);
            Environment.SetEnvironmentVariable("JC_APDL_RUNS_ROOT", oldRoot);
        }
        CheckV4Choices();
    }

    private static void CheckV4Choices()
    {
        var c = new VehicleV4(1, 6, 7, 200, 80, 100, 6, 2700, 2016,
            (80 * Math.Pow(100, 3) - 68 * Math.Pow(88, 3)) / 12,
            (100 * Math.Pow(80, 3) - 88 * Math.Pow(68, 3)) / 12, 5.4432, "6061-T6", "truss");
        var q = new CheckV4(1, 5);
        var m = new MeasurementV4(1, 3500, q, q, q, q, q, q, q, q, q, q, new(160, 150), q, q, new(-1, 0), null, null);
        var input = new NumbersV4("v4", "0A-1D", Enumerable.Range(1, 101).Select(i => c with { id = i }).ToArray(),
            Enumerable.Range(1, 9).Select(i => m with { id = i }).ToArray());
        var unbounded = input with { candidates = [c with { n1 = 1, n2 = 1, arm_delta_mm = -750.5 }], results = [] };
        Require(VehicleChoiceV4.Request(unbounded, false).Numbers.Contains("-750.5"), "v4.choice.lower-count-and-arm");
        var nums = VehicleChoiceV4.Request(input, true).Numbers;
        var roundtrip = VehicleChoiceV4.Read(System.Text.Encoding.UTF8.GetBytes(nums));
        Require(roundtrip.candidates[0].id == 101 && roundtrip.candidates[^1] == c && roundtrip.results.Length == 9,
                "v4.choice.101x9.aluminum.rectangular");
        const string answer = """{"id":101,"alternate":100,"action":"solve"}""";
        var first = VehicleChoiceV4.Validate(input, false, answer);
        var repeat = VehicleChoiceV4.Validate(input, true, answer);
        Require(VehicleChoiceV4.ReverseConsistent(first, repeat) && !VehicleChoiceV4.ReverseConsistent(first, first)
            && !VehicleChoiceV4.ReverseConsistent(first, VehicleChoiceV4.Validate(input, true, answer.Replace("101","99"))),
            "v4.choice.reverse");
        void Reject(Action run, string name)
        {
            bool rejected = false;
            try { run(); } catch (InvalidDataException) { rejected = true; }
            Require(rejected, "v4.reject." + name);
        }
        foreach (var (bad, label) in new (VehicleV4, string)[]
        {
            (c with { arm_delta_mm = double.NaN }, "nan"), (c with { t = -1 }, "wall"),
            (c with { rho_kg_m3 = 7850 }, "density"), (c with { id = 2 }, "duplicate-id"),
            (c with { n2 = 0 }, "invalid-count"), (c with { t = 40 }, "closed-section"),
            (c with { ix_mm4 = c.iy_mm4 }, "inertia"), (c with { topology = @"E:\a" }, "path"),
            (c with { material = "a.json" }, "file-name")
        })
            Reject(() => VehicleChoiceV4.Request(input with { candidates = [bad, .. input.candidates.Skip(1)] }, false), label);
        Reject(() => VehicleChoiceV4.Request(input with { results = [m, m] }, false), "repeat-measurement");
        Reject(() => VehicleChoiceV4.Request(input with { results = [m with { frequency_hz = new(double.NaN, 2) }] }, false),
            "invalid-frequency");
        Reject(() => VehicleChoiceV4.Validate(input, false, answer.Replace("101", "1")), "already-measured");
        Reject(() => VehicleChoiceV4.Validate(input, false, answer.Replace("101", "101,\"id\":101")), "duplicate-answer");
        Reject(() => VehicleChoiceV4.Validate(input, false, answer.Replace("101", "101,\"detail\":\"x\"")), "extra-text");
        Reject(() => VehicleChoiceV4.Read(System.Text.Encoding.UTF8.GetBytes(nums.Replace("\"n1\":6,", ""))), "missing-field");
    }
}
