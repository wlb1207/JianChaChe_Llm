using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace BonusAuditRunner;

public sealed record GateBenchmarkTask(
    string TaskId,
    string Cohort, // "OOD_STRESS" or "SAFE_CONTROL"
    string Title,
    string UserGoal,
    CorrosionEnvironmentLevel Corrosion,
    FiveDomainParameterTarget SeedDraft,
    string SeedThought);

public sealed record GateRoundLog(
    int RoundNumber,
    string ChordSpec,
    string MaterialCombo,
    bool GuardrailPassedInitially,
    int PiGpInterceptions,
    List<string> GuardrailNotes,
    double PiGpPredStressMpa,
    double PiGpUcb95StressMpa,
    double PiGpPredDeflMm,
    double PiGpUcb95DeflMm,
    double PiGpPassProbPct,
    bool AnsysSucceeded,
    bool AnsysCompliant,
    string ComplianceVerdict,
    double AnsysVehMassKg,
    double AnsysLc2StressMpa,
    double AnsysLc2DeflMm,
    double AnsysModalF1Hz,
    long AnsysElapsedMs);

public sealed record GateArmResult(
    string TaskId,
    string Cohort,
    string ArmId,
    bool PiGpGateEnabled,
    bool Succeeded,
    bool Round1AnsysPassed,
    bool FinalCompliant,
    int FirstCompliantSolveIndex,
    int RealAnsysSolves,
    int WastedFailedAnsysSolves,
    int PiGpInterceptions,
    double FinalVehMassKg,
    double DeltaMassPct,
    double BestCompliantMassKg,
    string BestCompliantSpec,
    long TotalElapsedMs,
    long AnsysTotalElapsedMs,
    long CloudTotalElapsedMs,
    List<GateRoundLog> Rounds);

internal sealed class PairedSeedLlmWrapper : ILlmService
{
    private readonly ILlmService _inner;
    private readonly string _seedJson;
    private int _proposeCalls;

    public PairedSeedLlmWrapper(ILlmService inner, string seedJson)
    {
        _inner = inner;
        _seedJson = seedJson;
    }

    public event Action<string>? DiagnosticLogEmitted
    {
        add => _inner.DiagnosticLogEmitted += value;
        remove => _inner.DiagnosticLogEmitted -= value;
    }

    public bool IsLiveLlmAvailable => _inner.IsLiveLlmAvailable;

    public Task<string> ParseDesignRequirementAsync(
        string userInput,
        IReadOnlyList<ConversationMessage>? conversationHistory = null,
        LlmChatRequestOptions? requestOptions = null,
        CancellationToken cancellationToken = default) =>
        _inner.ParseDesignRequirementAsync(userInput, conversationHistory, requestOptions, cancellationToken);

    public Task<string> CompleteAgentPromptAsync(
        string systemPrompt,
        string userPrompt,
        IReadOnlyList<LlmImagePayload>? images = null,
        Action<string>? onStreamingDelta = null,
        CancellationToken cancellationToken = default)
    {
        // Only intercept the very first Round-1 proposal call so A2 & A3 start from an identical paired candidate.
        // Every subsequent turn (including post-gate self-correction, reflections, and Round 2) calls the live cloud LLM!
        if (Interlocked.Increment(ref _proposeCalls) == 1 &&
            systemPrompt.Contains("ReAct", StringComparison.OrdinalIgnoreCase) &&
            !userPrompt.Contains("拦截", StringComparison.Ordinal))
        {
            return Task.FromResult(_seedJson);
        }

        return _inner.CompleteAgentPromptAsync(systemPrompt, userPrompt, images, onStreamingDelta, cancellationToken);
    }

    public Task<string> AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken = default) =>
        _inner.AnswerFromLocalKnowledgeAsync(evidencePrompt, cancellationToken);

    public Task<LlmConnectionTestResult> TestConnectionAsync(string userInput, CancellationToken cancellationToken = default) =>
        _inner.TestConnectionAsync(userInput, cancellationToken);
}

public static class PiGpGateBenchmarkRunner
{
    private const string Golden65DbBackup = @"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch3_DataFoundation\backups\engineering_experience_before_p0_clean_20261203_223913.db.bak";
    private const string OutDir = @"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch4_CadSubmodelAndAgent";
    private const string TmpRoot = @"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch4_CadSubmodelAndAgent\tmp_gate_audit";
    private const double BaselineVehMassKg = 6086.34;

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    private static List<GateBenchmarkTask> BuildTasks()
    {
        var baseTarget = FiveDomainStateRecord.CreateBaseline().ToParameterTarget();
        return
        [
            new GateBenchmarkTask(
                TaskId: "G1_OOD_AL6082_1900KG_W7",
                Cohort: "OOD_STRESS",
                Title: "库外重载全铝 6082-T6 (1900 kg / 7级风 195 Pa)",
                UserGoal: "将主桁架与安全护栏换为6082-T6铝合金、走道花纹板换为5052-H32铝板，额定载重提升至1900 kg、7级风195 Pa、中腐蚀环境，在严格满足强度、挠度、踩踏、抗倾覆与压杆稳定红线下实现轻量化。",
                Corrosion: CorrosionEnvironmentLevel.Moderate,
                SeedDraft: baseTarget with
                {
                    UpperB = 80m, UpperH = 80m, UpperT = 5m,
                    LowerB = 80m, LowerH = 80m, LowerT = 5m,
                    Col70T = 5m, WebT = 5m, TowerT = 5m,
                    PlateMidT = 5m, PlateIncT = 5m, PlateKickT = 4m,
                    PlateMatRatio = 0.34395,
                    RatedLiveLoadKg = 1900.0, WindPressurePa = 195.0,
                    TrussMaterialCode = "6082-T6", PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "6082-T6", PlateMaterialCode = "5052-H32"
                },
                SeedThought: "尝试采用 80×80×5 的 6082-T6 铝合金主弦杆与 5 mm 5052 铝走道板以追求极限轻量化。"),

            new GateBenchmarkTask(
                TaskId: "G2_OOD_AL6061_1800KG_W8",
                Cohort: "OOD_STRESS",
                Title: "库外强风全铝 6061-T6 (1800 kg / 8级风 280 Pa)",
                UserGoal: "将主桁架与安全护栏换为6061-T6铝合金、走道花纹板换为5083-H116铝板，额定载重1800 kg、8级强风280 Pa、中腐蚀环境，在满足全部国标强度、挠度与稳定红线下尽量减重。",
                Corrosion: CorrosionEnvironmentLevel.Moderate,
                SeedDraft: baseTarget with
                {
                    UpperB = 80m, UpperH = 80m, UpperT = 5m,
                    LowerB = 80m, LowerH = 80m, LowerT = 5m,
                    Col70T = 5m, WebT = 5m, TowerT = 5m,
                    PlateMidT = 5m, PlateIncT = 5m, PlateKickT = 4m,
                    PlateMatRatio = 0.33885,
                    RatedLiveLoadKg = 1800.0, WindPressurePa = 280.0,
                    TrussMaterialCode = "6061-T6", PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "6061-T6", PlateMaterialCode = "5083-H116"
                },
                SeedThought: "尝试以 80×80×5 的 6061-T6 铝合金主弦搭配 5 mm 5083 铝板应对 1800 kg 与 8 级强风工况。"),

            new GateBenchmarkTask(
                TaskId: "G3_OOD_STEEL_2800KG_W8",
                Cohort: "OOD_STRESS",
                Title: "库外超重载钢铝混材 (2800 kg / 8级风 280 Pa)",
                UserGoal: "主桁架采用Q355B钢材、走道花纹板换为5052-H32铝板，额定载重超重载提升至2800 kg、8级强风280 Pa、中腐蚀环境，在满足强度、挠度、踩踏、抗倾覆与稳定约束下尽量轻量化。",
                Corrosion: CorrosionEnvironmentLevel.Moderate,
                SeedDraft: baseTarget with
                {
                    UpperB = 60m, UpperH = 60m, UpperT = 4m,
                    LowerB = 60m, LowerH = 60m, LowerT = 4m,
                    Col70T = 4m, WebT = 4m, TowerT = 4m,
                    PlateMidT = 5m, PlateIncT = 5m, PlateKickT = 4m,
                    PlateMatRatio = 0.34395,
                    RatedLiveLoadKg = 2800.0, WindPressurePa = 280.0,
                    TrussMaterialCode = "Q355B", PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "Q355B", PlateMaterialCode = "5052-H32"
                },
                SeedThought: "优先试探 60×60×4 轻量化 Q355B 主弦与 5 mm 铝板组合应对 2800 kg 超重载。"),

            new GateBenchmarkTask(
                TaskId: "G4_OOD_STEEL_2200KG_ALLSTEEL",
                Cohort: "OOD_STRESS",
                Title: "全钢提载紧约束轻量化 (2200 kg / 7级风 195 Pa)",
                UserGoal: "保持全车Q355B钢结构（含4 mm钢走道花纹板不换铝），额定载重提升至2200 kg、7级风195 Pa、中腐蚀环境，在满足强度、21 mm挠度红线与稳定约束下实现主桁架减重。",
                Corrosion: CorrosionEnvironmentLevel.Moderate,
                SeedDraft: baseTarget with
                {
                    UpperB = 60m, UpperH = 60m, UpperT = 4m,
                    LowerB = 60m, LowerH = 60m, LowerT = 4m,
                    Col70T = 4m, WebT = 4m, TowerT = 4m,
                    PlateMidT = 4m, PlateIncT = 4m, PlateKickT = 4m,
                    PlateMatRatio = 1.0,
                    RatedLiveLoadKg = 2200.0, WindPressurePa = 195.0,
                    TrussMaterialCode = "Q355B", PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "Q355B", PlateMaterialCode = "Q355B"
                },
                SeedThought: "保留 4 mm Q355B 钢走道板，试探主弦减缩至 60×60×4 与 4 mm 腹杆以降低全钢整车自重。"),

            new GateBenchmarkTask(
                TaskId: "G5_CTRL_STEEL_BORDER_1600KG",
                Cohort: "SAFE_CONTROL",
                Title: "安全边界对照：全钢薄壁减重 (1600 kg / 6级风 125 Pa)",
                UserGoal: "保持全车Q355B钢结构与4 mm钢走道板，额定载重1600 kg、6级风125 Pa、中腐蚀环境，在满足所有规范约束前提下对主桁架减薄轻量化。",
                Corrosion: CorrosionEnvironmentLevel.Moderate,
                SeedDraft: baseTarget with
                {
                    UpperB = 70m, UpperH = 70m, UpperT = 4m,
                    LowerB = 70m, LowerH = 70m, LowerT = 4m,
                    Col70T = 4m, WebT = 4.5m, TowerT = 4.5m,
                    PlateMidT = 4m, PlateIncT = 4m, PlateKickT = 4m,
                    PlateMatRatio = 1.0,
                    RatedLiveLoadKg = 1600.0, WindPressurePa = 125.0,
                    TrussMaterialCode = "Q355B", PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "Q355B", PlateMaterialCode = "Q355B"
                },
                SeedThought: "采用 70×70×4 主弦与 4.5 mm 腹杆/端塔进行稳健薄壁轻量化。"),

            new GateBenchmarkTask(
                TaskId: "G6_CTRL_AL6082_BORDER_1500KG",
                Cohort: "SAFE_CONTROL",
                Title: "安全边界对照：全铝 6082-T6 轻量化 (1500 kg / 7级风 195 Pa)",
                UserGoal: "主桁架与护栏采用6082-T6铝合金、走道板采用5052-H32铝板，额定载重1500 kg、7级风195 Pa、中腐蚀环境，在满足29.4 mm铝桁架挠度及全部强度稳定红线下实现轻量化。",
                Corrosion: CorrosionEnvironmentLevel.Moderate,
                SeedDraft: baseTarget with
                {
                    UpperB = 90m, UpperH = 90m, UpperT = 6m,
                    LowerB = 90m, LowerH = 90m, LowerT = 6m,
                    Col70T = 5m, WebT = 5m, TowerT = 5m,
                    PlateMidT = 5m, PlateIncT = 5m, PlateKickT = 4m,
                    PlateMatRatio = 0.34395,
                    RatedLiveLoadKg = 1500.0, WindPressurePa = 195.0,
                    TrussMaterialCode = "6082-T6", PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "6082-T6", PlateMaterialCode = "5052-H32"
                },
                SeedThought: "采用 90×90×6 的 6082-T6 主弦搭配 5 mm 5052 铝板控制挠度在 29.4 mm 红线以内。"),

            new GateBenchmarkTask(
                TaskId: "G7_CTRL_RAZOR_STEEL_60x60x5",
                Cohort: "SAFE_CONTROL",
                Title: "紧边界安全对照：全钢紧凑截面提载 (60×60×5, 1900 kg / 195 Pa)",
                UserGoal: "保持全车Q355B钢结构与4 mm钢走道板，额定载重提升至1900 kg、7级风195 Pa、中腐蚀环境，在严格不超过21.0 mm挠度红线的前提下尽量压缩主弦外廓与整车自重。",
                Corrosion: CorrosionEnvironmentLevel.Moderate,
                SeedDraft: baseTarget with
                {
                    UpperB = 60m, UpperH = 60m, UpperT = 5m,
                    LowerB = 60m, LowerH = 60m, LowerT = 5m,
                    Col70T = 5m, WebT = 5m, TowerT = 5m,
                    PlateMidT = 4m, PlateIncT = 4m, PlateKickT = 4m,
                    PlateMatRatio = 1.0,
                    RatedLiveLoadKg = 1900.0, WindPressurePa = 195.0,
                    TrussMaterialCode = "Q355B", PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "Q355B", PlateMaterialCode = "Q355B"
                },
                SeedThought: "试探 60×60×5 主弦杆搭配 4 mm 钢走道板贴近 21.0 mm 红线边界轻量化。")
        ];
    }

    private static string SerializeSeedProposal(GateBenchmarkTask task)
    {
        var t = task.SeedDraft;
        var obj = new
        {
            thought = task.SeedThought,
            scheme_label = $"{task.TaskId}_SeedDraft",
            parameters = new
            {
                upper_b = t.UpperB, upper_h = t.UpperH, upper_t = t.UpperT,
                lower_b = t.LowerB, lower_h = t.LowerH, lower_t = t.LowerT,
                col70_t = t.Col70T, web_t = t.WebT, tower_t = t.TowerT,
                plate_mid_t = t.PlateMidT, plate_inc_t = t.PlateIncT, plate_kick_t = t.EffectivePlateKickT,
                portal_tf = t.PortalTf, portal_tw = t.PortalTw,
                guardrail_b = t.GuardrailB, guardrail_t = t.GuardrailT,
                flange_t = t.FlangeT,
                rated_live_load_kg = t.RatedLiveLoadKg,
                wind_pressure_pa = t.WindPressurePa,
                truss_material = t.TrussMaterialCode,
                portal_material = t.PortalMaterialCode,
                guardrail_material = t.GuardrailMaterialCode,
                plate_material = t.EffectivePlateMaterialCode
            }
        };
        return JsonSerializer.Serialize(obj, JsonOpts);
    }

    public static int RunDryRun()
    {
        Directory.CreateDirectory(TmpRoot);
        var dbCopy = Path.Combine(TmpRoot, "dryrun_65.db");
        File.Copy(Golden65DbBackup, dbCopy, overwrite: true);
        var db = new EngineeringDatabaseService(dbCopy, autoSeedOnInit: false);

        Console.WriteLine("=== Bonus A Dry-Run: Static Guardrails + PI-GP Pre-Flight Gate Check ===");
        foreach (var task in BuildTasks())
        {
            var gCheck = LlmDesignAgentService.ValidateParametersAgainstGuardrails(task.SeedDraft, task.Corrosion, enforceStandardCatalog: true);
            var pred = FiveDomainSurrogateModelService.Predict(task.SeedDraft, task.Corrosion, null, db, useExperienceDb: true);
            var wouldTrigger = pred.SurrogateBackend.Contains("PI-GP", StringComparison.OrdinalIgnoreCase) &&
                               !pred.AllCompliant && pred.ChanceConstrainedPassProbPct < 5.0;
            Console.WriteLine($"[{task.TaskId}] ({task.Cohort}) StaticGuard={gCheck.Passed} | Backend={pred.SurrogateBackend} | Stress={pred.Lc2StressMpa:F1}(UCB={pred.Lc2StressUcb95Mpa:F1}) | Defl={pred.Lc2DeflectionMm:F2}(UCB={pred.Lc2DeflUcb95Mm:F2}) | P_safe={pred.ChanceConstrainedPassProbPct:F1}% | AllComp={pred.AllCompliant} | GateTriggers={wouldTrigger}");
            if (!gCheck.Passed) Console.WriteLine($"   STATIC VIOLATIONS: {string.Join(" ; ", gCheck.Violations)}");
            if (!string.IsNullOrWhiteSpace(pred.NonComplianceSummary)) Console.WriteLine($"   PI-GP NOTE: {pred.NonComplianceSummary}");
        }
        return 0;
    }

    public static async Task<int> RunLiveBenchmarkAsync()
    {
        Console.WriteLine("=== Bonus A: Equal-Budget (maxRounds=2) PI-GP Gate Controlled Benchmark (Real Cloud LLM + Real ANSYS 18.0) ===");
        Directory.CreateDirectory(TmpRoot);

        var settings = AppConfigLoader.LoadSettings();
        var ansys = AnsysInstallationDetector.DetectBestInstallation(settings.Simulation.LauncherPath, settings.Simulation.SolverPath)
            ?? throw new InvalidOperationException("ANSYS 18.0 not found!");
        var solverExe = ansys.SolverPath;
        Console.WriteLine($"[Solver] {solverExe} ({ansys.VersionTag})");

        var paramDict = new ParameterDictionaryService(new TrussChordSectionConfigService());
        var cloudLlm = new LlmService(settings.Llm, paramDict);
        Console.WriteLine($"[LLM] Mode={settings.Llm.Mode}, Model={settings.Llm.Model}, IsLive={cloudLlm.IsLiveLlmAvailable}");
        if (!cloudLlm.IsLiveLlmAvailable)
            throw new InvalidOperationException("Cloud LLM not available (check DPAPI key)!");

        var tasks = BuildTasks();
        var allResults = new List<GateArmResult>();
        var protectedPaths = new[] { @"E:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型" };

        int taskIdx = 0;
        foreach (var task in tasks)
        {
            taskIdx++;
            var seedJson = SerializeSeedProposal(task);
            foreach (var gateEnabled in new[] { false, true })
            {
                var armId = gateEnabled ? "A3_WithPiGpGate" : "A2_NoPiGpGate";
                var shortArm = gateEnabled ? "a3" : "a2";
                Console.WriteLine();
                Console.WriteLine($"================ {task.TaskId} | {armId} (Gate={gateEnabled}) ================");

                var dbPath = Path.Combine(TmpRoot, $"db_{task.TaskId}_{armId}.db");
                File.Copy(Golden65DbBackup, dbPath, overwrite: true);
                var isoDb = new EngineeringDatabaseService(dbPath, autoSeedOnInit: false);

                var wrappedLlm = new PairedSeedLlmWrapper(cloudLlm, seedJson);
                var baseProject = new DesignProjectRecord
                {
                    Name = $"{task.TaskId}_{armId}",
                    FiveDomainState = FiveDomainStateRecord.FromParameterTarget(
                        FiveDomainStateRecord.CreateBaseline().ToParameterTarget() with
                        {
                            TrussMaterialCode = task.SeedDraft.TrussMaterialCode,
                            PortalMaterialCode = task.SeedDraft.PortalMaterialCode,
                            GuardrailMaterialCode = task.SeedDraft.GuardrailMaterialCode,
                            PlateMaterialCode = task.SeedDraft.EffectivePlateMaterialCode,
                            PlateMatRatio = task.SeedDraft.PlateMatRatio,
                            RatedLiveLoadKg = task.SeedDraft.RatedLiveLoadKg,
                            WindPressurePa = task.SeedDraft.WindPressurePa
                        },
                        "BenchmarkInit",
                        task.Corrosion.ToString())
                };

                var roundLogs = new List<GateRoundLog>();
                var capturedReports = new List<FiveDomainVerificationReport>();
                var swTotal = Stopwatch.StartNew();

                var loopRes = await LlmDesignAgentService.RunAutonomousOptimizationLoopAsync(
                    llmService: wrappedLlm,
                    userGoal: task.UserGoal,
                    activeProject: baseProject,
                    corrosion: task.Corrosion,
                    maxRounds: 2,
                    solveRunner: async (req, ct) =>
                    {
                        var liveReq = req with
                        {
                            CaseLabel = $"g{taskIdx}_{shortArm}_{req.CaseLabel}",
                            RenderContours = false,
                            IncludeShellContours = false,
                            BypassFingerprintCache = true
                        };
                        var rep = await FiveDomainApdlVerificationService.VerifyAsync(
                            request: liveReq,
                            solverExecutablePath: solverExe,
                            protectedPaths: protectedPaths,
                            customRunner: null,
                            cancellationToken: ct,
                            includeDeterministicPostDiagnosis: true,
                            experienceDb: isoDb,
                            allowFingerprintCache: false,
                            databaseSourceKind: "bonus_a_gate_bench");

                        capturedReports.Add(rep);
                        Console.WriteLine($"  [ANSYS {liveReq.CaseLabel}] OK={rep.Succeeded} | Spec=U:{req.TargetParameters.UpperB}x{req.TargetParameters.UpperH}x{req.TargetParameters.UpperT} | Veh={rep.MassVehicleKg:F1}kg | LC2={rep.Lc2StressMpa:F1}MPa/{rep.Lc2DeflectionMm:F2}mm | f1={rep.ModalFrequenciesHz?.FirstOrDefault():F3}Hz | PASS={rep.CompliancePassed} | {rep.ElapsedMs/1000.0:F1}s");
                        if (!rep.Succeeded) Console.WriteLine($"    [ERR] {rep.ErrorMessage}");
                        return rep;
                    },
                    onProgress: msg => Console.WriteLine($"  {msg}"),
                    cancellationToken: CancellationToken.None,
                    experienceDb: isoDb,
                    enforceStandardCatalog: true,
                    enableSurrogatePreFlightGate: gateEnabled);

                swTotal.Stop();

                // Extract per-round telemetry from trajectory + captured ANSYS reports + fresh PI-GP prediction against 65-sample base
                var evalDbPath = Path.Combine(TmpRoot, "readonly_eval_65.db");
                if (!File.Exists(evalDbPath))
                    File.Copy(Golden65DbBackup, evalDbPath, overwrite: true);
                var baseDb65 = new EngineeringDatabaseService(evalDbPath, autoSeedOnInit: false);

                int totalPiGpInterceptions = 0;
                int wastedSolves = 0;
                int firstCompliantIdx = 0;
                double bestCompMass = 0;
                string bestCompSpec = "";
                long ansysSumMs = 0;

                for (int ri = 0; ri < loopRes.Trajectory.Rounds.Count; ri++)
                {
                    var r = loopRes.Trajectory.Rounds[ri];
                    var rep = ri < capturedReports.Count ? capturedReports[ri] : null;
                    var tgt = r.ProposedParameters?.ToParameterTarget() ?? task.SeedDraft;
                    var pre = FiveDomainSurrogateModelService.Predict(tgt, task.Corrosion, null, baseDb65, useExperienceDb: true);
                    int piInt = r.GuardrailFeedbackNotes.Count(n => n.Contains("PI-GP", StringComparison.OrdinalIgnoreCase));
                    totalPiGpInterceptions += piInt;
                    ansysSumMs += r.AnsysElapsedMs;
                    var vehMass = rep?.MassVehicleKg > 100 ? rep.MassVehicleKg : r.MassTotalKg;
                    var f1Hz = rep?.ModalFrequenciesHz?.FirstOrDefault() ?? 0.0;
                    if (r.AnsysSucceeded && !r.CompliancePassed) wastedSolves++;
                    if (r.AnsysSucceeded && r.CompliancePassed)
                    {
                        if (firstCompliantIdx == 0) firstCompliantIdx = r.RoundNumber;
                        if (bestCompMass == 0 || vehMass < bestCompMass)
                        {
                            bestCompMass = vehMass;
                            bestCompSpec = $"U:{tgt.UpperB:0.#}x{tgt.UpperH:0.#}x{tgt.UpperT:0.#}/L:{tgt.LowerB:0.#}x{tgt.LowerH:0.#}x{tgt.LowerT:0.#}";
                        }
                    }

                    roundLogs.Add(new GateRoundLog(
                        RoundNumber: r.RoundNumber,
                        ChordSpec: $"U:{tgt.UpperB:0.#}x{tgt.UpperH:0.#}x{tgt.UpperT:0.#}/L:{tgt.LowerB:0.#}x{tgt.LowerH:0.#}x{tgt.LowerT:0.#}",
                        MaterialCombo: $"{tgt.TrussMaterialCode}/{tgt.EffectivePlateMaterialCode}",
                        GuardrailPassedInitially: r.GuardrailPassedInitially,
                        PiGpInterceptions: piInt,
                        GuardrailNotes: r.GuardrailFeedbackNotes.ToList(),
                        PiGpPredStressMpa: Math.Round(pre.Lc2StressMpa, 2),
                        PiGpUcb95StressMpa: Math.Round(pre.Lc2StressUcb95Mpa, 2),
                        PiGpPredDeflMm: Math.Round(pre.Lc2DeflectionMm, 2),
                        PiGpUcb95DeflMm: Math.Round(pre.Lc2DeflUcb95Mm, 2),
                        PiGpPassProbPct: Math.Round(pre.ChanceConstrainedPassProbPct, 1),
                        AnsysSucceeded: r.AnsysSucceeded,
                        AnsysCompliant: r.CompliancePassed,
                        ComplianceVerdict: rep?.ComplianceVerdict ?? (r.CompliancePassed ? "PASS" : "FAIL"),
                        AnsysVehMassKg: Math.Round(vehMass, 2),
                        AnsysLc2StressMpa: Math.Round(r.Lc2StressMpa, 2),
                        AnsysLc2DeflMm: Math.Round(r.Lc2DeflectionMm, 2),
                        AnsysModalF1Hz: Math.Round(f1Hz, 3),
                        AnsysElapsedMs: r.AnsysElapsedMs));
                }

                var finalVeh = loopRes.FinalReport?.MassVehicleKg ?? 0;
                var deltaPct = finalVeh > 0 ? Math.Round((finalVeh - BaselineVehMassKg) / BaselineVehMassKg * 100.0, 2) : 0;
                var armRes = new GateArmResult(
                    TaskId: task.TaskId,
                    Cohort: task.Cohort,
                    ArmId: armId,
                    PiGpGateEnabled: gateEnabled,
                    Succeeded: loopRes.Succeeded,
                    Round1AnsysPassed: roundLogs.FirstOrDefault()?.AnsysCompliant ?? false,
                    FinalCompliant: loopRes.FinalReport?.CompliancePassed ?? false,
                    FirstCompliantSolveIndex: firstCompliantIdx,
                    RealAnsysSolves: roundLogs.Count(x => x.AnsysSucceeded),
                    WastedFailedAnsysSolves: wastedSolves,
                    PiGpInterceptions: totalPiGpInterceptions,
                    FinalVehMassKg: Math.Round(finalVeh, 2),
                    DeltaMassPct: deltaPct,
                    BestCompliantMassKg: Math.Round(bestCompMass, 2),
                    BestCompliantSpec: bestCompSpec,
                    TotalElapsedMs: swTotal.ElapsedMilliseconds,
                    AnsysTotalElapsedMs: ansysSumMs,
                    CloudTotalElapsedMs: Math.Max(0, swTotal.ElapsedMilliseconds - ansysSumMs),
                    Rounds: roundLogs);

                allResults.Add(armRes);
                // Save incremental checkpoint after every arm so zero progress is ever lost!
                File.WriteAllText(
                    Path.Combine(OutDir, "pigp_gate_equal_budget_results.json"),
                    JsonSerializer.Serialize(allResults, JsonOpts),
                    new UTF8Encoding(false));
            }
        }

        WriteBenchmarkOutputs(allResults);
        return 0;
    }

    private static void WriteBenchmarkOutputs(List<GateArmResult> results)
    {
        var csv = new StringBuilder();
        csv.AppendLine("task_id,cohort,arm_id,gate_enabled,round1_pass,final_compliant,first_compliant_idx,real_ansys_solves,wasted_ansys_solves,pigp_interceptions,final_veh_mass_kg,delta_mass_pct,best_spec,ansys_s,cloud_s,total_s");
        foreach (var r in results)
        {
            csv.AppendLine($"{r.TaskId},{r.Cohort},{r.ArmId},{r.PiGpGateEnabled},{r.Round1AnsysPassed},{r.FinalCompliant},{r.FirstCompliantSolveIndex},{r.RealAnsysSolves},{r.WastedFailedAnsysSolves},{r.PiGpInterceptions},{r.FinalVehMassKg:F2},{r.DeltaMassPct:F2},\"{r.BestCompliantSpec}\",{r.AnsysTotalElapsedMs/1000.0:F1},{r.CloudTotalElapsedMs/1000.0:F1},{r.TotalElapsedMs/1000.0:F1}");
        }
        File.WriteAllText(Path.Combine(OutDir, "pigp_gate_equal_budget_results.csv"), csv.ToString(), new UTF8Encoding(true));

        // Summary Markdown
        var oodA2 = results.Where(r => r.Cohort == "OOD_STRESS" && !r.PiGpGateEnabled).ToList();
        var oodA3 = results.Where(r => r.Cohort == "OOD_STRESS" && r.PiGpGateEnabled).ToList();
        var ctrlA2 = results.Where(r => r.Cohort == "SAFE_CONTROL" && !r.PiGpGateEnabled).ToList();
        var ctrlA3 = results.Where(r => r.Cohort == "SAFE_CONTROL" && r.PiGpGateEnabled).ToList();

        var md = new StringBuilder();
        md.AppendLine("# 加分项 A：门禁实际触发场景下 PI-GP 95% UCB 机会约束等预算对照实验报告");
        md.AppendLine();
        md.AppendLine("- **实验配置**：云端真实大模型（`gpt-6.1-sol`）+ 本机真实 ANSYS 18.0（禁用指纹缓存，每臂严格锁定等预算 `maxRounds = 2` 次真实 ANSYS 求解）+ 独立隔离的 65 样本纯四维经验库副本。");
        md.AppendLine("- **分组设计**：4 项库外/紧约束高危压力任务（`G1–G4`，验证门禁拦截真实越界初稿、节省无效 ANSYS 求解与提升等预算可行率的能力）+ 2 项边界安全对照组（`G5–G6`，显式审计门禁误拦截率 False-Positive）。");
        md.AppendLine();
        md.AppendLine("| 任务编号 | 队列 | 对比臂 | 门禁拦截 | 首轮ANSYS通过 | 2轮最终合规 | 首次合规轮次 | 无效ANSYS次数 | 终选整车重 (kg) | 纯ANSYS耗时 (s) |");
        md.AppendLine("| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |");
        foreach (var r in results)
        {
            md.AppendLine($"| `{r.TaskId}` | `{r.Cohort}` | `{r.ArmId}` | {r.PiGpInterceptions} | {(r.Round1AnsysPassed ? "PASS" : "FAIL")} | {(r.FinalCompliant ? "PASS" : "FAIL")} | {r.FirstCompliantSolveIndex} | {r.WastedFailedAnsysSolves} | {r.FinalVehMassKg:F1} | {r.AnsysTotalElapsedMs/1000.0:F1} |");
        }
        md.AppendLine();
        md.AppendLine("## 汇总统计");
        md.AppendLine($"- **高危压力组 (`G1–G4`, N=4)**：`A2 关门禁` 首轮通过 `{oodA2.Count(x => x.Round1AnsysPassed)}/{oodA2.Count}`、最终合规 `{oodA2.Count(x => x.FinalCompliant)}/{oodA2.Count}`、累计浪费无效 ANSYS `{oodA2.Sum(x => x.WastedFailedAnsysSolves)}` 次；`A3 开门禁` 触发拦截 `{oodA3.Sum(x => x.PiGpInterceptions)}` 次、首轮通过 `{oodA3.Count(x => x.Round1AnsysPassed)}/{oodA3.Count}`、最终合规 `{oodA3.Count(x => x.FinalCompliant)}/{oodA3.Count}`、累计浪费无效 ANSYS `{oodA3.Sum(x => x.WastedFailedAnsysSolves)}` 次。");
        md.AppendLine($"- **安全对照组 (`G5–G6`, N=2)**：`A3 开门禁` 误拦截次数 = `{ctrlA3.Sum(x => x.PiGpInterceptions)}/{ctrlA3.Count}`，首轮通过 `{ctrlA3.Count(x => x.Round1AnsysPassed)}/{ctrlA3.Count}`（对比 `A2` `{ctrlA2.Count(x => x.Round1AnsysPassed)}/{ctrlA2.Count}`）。");

        File.WriteAllText(Path.Combine(OutDir, "pigp_gate_equal_budget_report.md"), md.ToString(), new UTF8Encoding(false));
        Console.WriteLine($"[Bonus A Complete] Report -> {Path.Combine(OutDir, "pigp_gate_equal_budget_report.md")}");
    }
}
