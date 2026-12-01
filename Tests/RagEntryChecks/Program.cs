using System.IO;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Windows.Documents;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Presentation;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Project;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Simulation;
using LlmWpfPrototype.ViewModels;

Console.OutputEncoding = Encoding.UTF8;
Require(Path.TrimEndingDirectorySeparator(AppPaths.BaseDirectory) == Path.TrimEndingDirectorySeparator(AppPaths.ProjectRoot),
    "Use a separate test output outside the application source tree.");

if (args.Contains("--live-sw-material-sync", StringComparer.Ordinal))
{
    var liveOpts = WorkspacePathResolver.ResolveWorkspaceOptions(new SolidWorksWorkspaceOptions
    {
        InitialModelFolder = @"e:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型",
        WorkingModelFolder = Path.Combine(@"E:\SolidWorks_CAD_Workspace\tmp", $"sw_mat_live_{DateTime.Now:yyyyMMdd_HHmmss}"),
        AssemblyFileName = @"总装配\总装配体.SLDASM"
    });
    Require(Directory.Exists(liveOpts.InitialModelFolder), "InitialModelFolder not found: " + liveOpts.InitialModelFolder);

    Console.WriteLine($"[LIVE-SW] Preparing isolated E-drive test copy: {liveOpts.WorkingModelFolder}");
    var liveCad = new SolidWorksService(liveOpts);
    var liveWs = new ModelWorkspaceManager(liveOpts, liveCad);
    await liveWs.EnsureWorkspaceInitializedAsync(msg => Console.WriteLine(msg));
    var liveAsm = liveWs.GetWorkingAssemblyPath();
    Require(File.Exists(liveAsm), "Copied working assembly not found: " + liveAsm);

    try
    {
        // Preset A: All-Steel Q355B
        var allSteel = FiveDomainStateRecord.CreateBaseline();
        Console.WriteLine("\n=== LIVE-SW PASS 1: 全钢重载标准版 (Q355B) ===");
        var resSteel = await liveCad.SyncAssemblyMaterialsAsync(liveAsm, allSteel, msg => Console.WriteLine(msg));
        Console.WriteLine(resSteel.BuildMarkdownReceipt(null));
        Require(resSteel.Succeeded && resSteel.FailedPartCount == 0 && resSteel.UpdatedPartCount >= 100 && resSteel.AssemblyMassKg > 4000,
            $"Live SW Q355B sync failed: ok={resSteel.Succeeded}, upd={resSteel.UpdatedPartCount}, fail={resSteel.FailedPartCount}, mass={resSteel.AssemblyMassKg}, err={resSteel.FailureReason}");

        // Preset B: Aluminum 6061-T6 Truss + Q355B Steel Portal + 3003 Aluminum Plate
        var alHybrid = FiveDomainStateRecord.CreateBaseline();
        alHybrid.TrussMaterialCode = "6061-T6";
        alHybrid.PortalMaterialCode = "Q355B";
        alHybrid.GuardrailMaterialCode = "6061-T6";
        alHybrid.PlateMaterialCode = "3003";
        alHybrid.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel;
        Console.WriteLine("\n=== LIVE-SW PASS 2: 全铝桁架 + 钢门架超轻版 (6061-T6 / Q355B / 3003) ===");
        var resAl = await liveCad.SyncAssemblyMaterialsAsync(liveAsm, alHybrid, msg => Console.WriteLine(msg));
        Console.WriteLine(resAl.BuildMarkdownReceipt(null));
        Require(resAl.Succeeded && resAl.FailedPartCount == 0 && resAl.UpdatedPartCount == resSteel.UpdatedPartCount,
            $"Live SW 6061-T6 sync failed: ok={resAl.Succeeded}, upd={resAl.UpdatedPartCount}, fail={resAl.FailedPartCount}, err={resAl.FailureReason}");
        Require(resAl.AssemblyMassKg < resSteel.AssemblyMassKg * 0.65,
            $"Expected significant aluminum mass drop! Steel={resSteel.AssemblyMassKg:0.0} kg, Al={resAl.AssemblyMassKg:0.0} kg");

        var portalSteel = resSteel.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZonePortal);
        var portalAl = resAl.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZonePortal);
        Require(Math.Abs(portalSteel.TotalMassKg - portalAl.TotalMassKg) < 1.0 && portalAl.MaterialCode == "Q355B",
            $"Portal must remain Q355B steel with identical mass! Steel={portalSteel.TotalMassKg:0.00}, Al={portalAl.TotalMassKg:0.00}");

        var trussSteel = resSteel.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneTruss);
        var trussAl = resAl.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneTruss);
        var actualRatio = trussAl.TotalMassKg / trussSteel.TotalMassKg;
        var expectedRatio = 2700.0 / 7850.0;
        Require(Math.Abs(actualRatio - expectedRatio) < 0.015,
            $"Truss 6061-T6/Q355B mass ratio mismatch! Actual={actualRatio:0.0000}, Expected={expectedRatio:0.0000}");

        var plateSteel = resSteel.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneWalkwayPlate);
        var plateAl = resAl.ZoneBreakdown.First(z => z.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneWalkwayPlate);
        var plateRatio = plateAl.TotalMassKg / plateSteel.TotalMassKg;
        var expectedPlateRatio = 2730.0 / 7850.0;
        Require(Math.Abs(plateRatio - expectedPlateRatio) < 0.015,
            $"Walkway plate 3003/Q355B mass ratio mismatch! Actual={plateRatio:0.0000}, Expected={expectedPlateRatio:0.0000}");

        Console.WriteLine($"\nPASS LIVE SOLIDWORKS 2018 MATERIAL SYNC: Steel={resSteel.AssemblyMassKg:0.0} kg -> AlHybrid={resAl.AssemblyMassKg:0.0} kg (Delta={resAl.AssemblyMassKg - resSteel.AssemblyMassKg:0.0} kg / {(resAl.AssemblyMassKg - resSteel.AssemblyMassKg) / resSteel.AssemblyMassKg * 100.0:0.0}%), TrussRatio={actualRatio:0.0000} (Theory {expectedRatio:0.0000}), PlateRatio={plateRatio:0.0000} (Theory {expectedPlateRatio:0.0000}), PortalLocked={portalAl.TotalMassKg:0.0} kg");
    }
    finally
    {
        try { await liveCad.CloseDocumentsUnderFolderAsync(liveOpts.WorkingModelFolder, msg => Console.WriteLine(msg)); } catch { }
        try { Directory.Delete(liveOpts.WorkingModelFolder, recursive: true); } catch { }
    }
    return;
}

var workspaceRoot = Path.Combine(Path.GetTempPath(), "RagEntryChecks", Guid.NewGuid().ToString("N"));
var settings = AppConfigLoader.LoadSettings();
var configuredLlmOptions = JsonSerializer.Deserialize<LlmOptions>(JsonSerializer.Serialize(settings.Llm))!;
var configuredInitialModelFolder = settings.SolidWorksWorkspace?.InitialModelFolder ?? string.Empty;
settings.Llm.Mode = "Mock";
settings.SolidWorksWorkspace = new SolidWorksWorkspaceOptions
{
    ModelRootPath = workspaceRoot,
    InitialModelFolder = Path.Combine(workspaceRoot, "initial"),
    WorkingModelFolder = Path.Combine(workspaceRoot, "working"),
    AssemblyFileName = "test.SLDASM"
};
File.WriteAllText(AppConfigLoader.GetConfigPath(), JsonSerializer.Serialize(settings));
var workspaceOptions = settings.SolidWorksWorkspace;

var service = DispatchProxy.Create<ISolidWorksService, FakeCad>();
var cad = (FakeCad)(object)service;
var workspace = new ModelWorkspaceManager(workspaceOptions, service);
var chord = new TrussChordSectionConfigService();
var members = new EditableTrussMemberCatalogService();
var dictionary = new ParameterDictionaryService(chord);
var parser = new TrussMemberCommandParser(members);
var scans = new DimensionScanCatalogService();
var recommendation = new TrussParameterMappingRecommendationService(scans);
var dispatcher = new CommandDispatcher(service, workspace, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var llm = new FakeLlm();
var simulation = new SimulationOptions { LauncherPath = Path.Combine(workspaceRoot, "launcher.exe") };
Directory.CreateDirectory(workspaceRoot);
File.WriteAllText(simulation.LauncherPath, "Launcher stand-in. The test injects a recording start delegate.");
var launcherStarts = new List<string>();
var vm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add);

const string engineeringQuestion = "主梁的安全系数该怎么选？";
var reply = await SendAsync(vm, engineeringQuestion);
Require(reply.IsLocalKnowledgeReply && reply.LocalCitationStatus.Contains("有效引用编号：E1"),
    "The engineering query must use local knowledge and show a valid citation. " + reply.Text);
Require(reply.LocalSources.Any(source => source.Source.SourceDocument == "verified/08_safety_factor.md"),
    "The chat reply is missing the verified safety factor source.");
Require(llm.KnowledgeRequests.Count == 1 && llm.DesignRequests.Count == 0 && cad.MutatingCalls == 0,
    "The engineering query must only call the knowledge answer endpoint.");
using (var prompt = JsonDocument.Parse(llm.KnowledgeRequests.Single()))
{
    var transmitted = prompt.RootElement.GetProperty("evidence").EnumerateArray().ToArray();
    Require(transmitted.Any(source => source.GetProperty("filename").GetString() == "verified/08_safety_factor.md"),
        "The safety factor source did not reach the model context.");
    Require(transmitted.All(source =>
    {
        var mapped = reply.LocalSources.Single(record => record.Id == source.GetProperty("id").GetString());
        return mapped.SentText == source.GetProperty("text").GetString() &&
            source.GetProperty("source_ranges").GetArrayLength() > 0;
    }), "Citation sources do not match the selected evidence and source ranges.");
}
Console.WriteLine("PASS natural engineering question without a standard name retrieves protected evidence and produces a citation");

llm.KnowledgeAnswer = "未经验证的固定结论 [E999]。";
var invalid = await SendAsync(vm, engineeringQuestion);
Require(invalid.IsLocalKnowledgeReply && invalid.LocalCitationStatus.Contains("引用异常") &&
    !invalid.Text.Contains("未经验证的固定结论"), "An answer with an unbound citation was exposed. " + invalid.Text);
llm.KnowledgeAnswer = "没有引用的固定工程结论。";
var uncited = await SendAsync(vm, engineeringQuestion);
Require(uncited.IsLocalKnowledgeReply && uncited.LocalCitationStatus.Contains("引用缺失") &&
    !uncited.Text.Contains("没有引用的固定工程结论"), "An answer without citations was exposed. " + uncited.Text);
Require(llm.KnowledgeRequests.Count == 3 && llm.DesignRequests.Count == 0 && cad.MutatingCalls == 0,
    "Invalid citations fell through to a different reply or CAD path.");
Console.WriteLine("PASS unsupported model claims are suppressed on invalid or missing citations");

var noEvidence = await SendAsync(vm, "GB/T 999999-2099 的火星磁流体规范如何定义？");
Require(noEvidence.IsLocalKnowledgeReply && noEvidence.LocalSources.Count == 0 &&
    llm.KnowledgeRequests.Count == 3 && llm.DesignRequests.Count == 0 && cad.MutatingCalls == 0 &&
    noEvidence.Text.Contains("构件") && noEvidence.Text.Contains("使用工况"),
    "A query with no eligible evidence must return a local reply without model or CAD calls. " + noEvidence.Text);
Console.WriteLine("PASS missing evidence returns an answer locally without an unsupported model conclusion");

var ordinary = await SendAsync(vm, "给我讲一个笑话");
Require(!ordinary.IsLocalKnowledgeReply && llm.DesignRequests.Count == 1 && llm.KnowledgeRequests.Count == 3 &&
    cad.MutatingCalls == 0, "Non-engineering chat did not use the existing reply path.");
Require(llm.DesignRequests[0].History.All(item => item.KnowledgeProvenance is null &&
    !item.Content.Contains("[E1]") && !item.Content.Contains("verified/08_safety_factor.md")),
    "RAG evidence or its history entered the legacy model path.");
await SendAsync(vm, "不要打开检查车模型");
Require(cad.MutatingCalls == 0, "A negative model instruction reached a CAD action.");
Console.WriteLine("PASS ordinary chat remains intact and neither RAG history nor negation triggers CAD");

var designBeforeDimensionQuestion = llm.DesignRequests.Count;
llm.KnowledgeAnswer = "请按本轮相关规范资料核对 [E1]。";
var dimensionQuestion = await SendAsync(vm, "按 GB/T 3811-2008，上弦杆截面改成 60×60 是否符合要求？");
Require(dimensionQuestion.IsLocalKnowledgeReply && cad.MutatingCalls == 0 && cad.Updates.Count == 0 &&
    llm.DesignRequests.Count == designBeforeDimensionQuestion,
    "A dimension-bearing engineering question must stay in the evidence-backed RAG path and never dispatch CAD. " + dimensionQuestion.Text);
Console.WriteLine("PASS dimension-bearing engineering question stays in RAG and never dispatches CAD");

var upper = members.FindEnabledMemberById(EditableTrussMemberCatalogService.UpperChordMemberId)
    ?? throw new InvalidOperationException("The upper chord mapping is missing.");
var relativeParts = upper.PartMappings.Select(mapping =>
{
    // Use disposable fixture files with the same relative names as the existing model mapping.
    var legacyPath = mapping.PartFilePath;
    const string marker = "\\新模型\\";
    var start = legacyPath.IndexOf(marker, StringComparison.OrdinalIgnoreCase);
    var relative = !string.IsNullOrWhiteSpace(mapping.RelativePartPath)
        ? mapping.RelativePartPath
        : start >= 0
            ? legacyPath[(start + marker.Length)..]
            : !string.IsNullOrWhiteSpace(legacyPath) && !Path.IsPathRooted(legacyPath)
                ? legacyPath
                : throw new InvalidOperationException("No fixture relative path");
    mapping.RelativePartPath = relative;
    mapping.PartFilePath = "";
    return relative;
}).ToArray();
Require(relativeParts.Length == 4, "Expected four upper chord mappings.");
var reds = new[] { @"桁架1\10-方管70×70×5×1280.SLDPRT", @"桁架2\20-方管70×70×5-1280.SLDPRT" };
foreach (var relative in relativeParts.Concat(reds).Append(workspaceOptions.AssemblyFileName))
    WriteFixture(relative);

var previousDesignCount = llm.DesignRequests.Count;
var knowledgeCount = llm.KnowledgeRequests.Count;
await SendAsync(vm, "打开当前模型");
Require(cad.Opened.SequenceEqual(new[] { Path.Combine(workspaceOptions.WorkingModelFolder, workspaceOptions.AssemblyFileName) }),
    "An explicit model-open request did not reach the existing workspace and CAD route. " + vm.ChatMessages.Last().Text);
Require(llm.KnowledgeRequests.Count == knowledgeCount && llm.DesignRequests.Count <= previousDesignCount + 1,
    "A model-open request was routed to knowledge chat.");

var cadCallsBeforeNegation = cad.MutatingCalls;
var codReadsBeforeNegation = cad.DimensionReadCalls;
var dimensionNegation = await SendAsync(vm, "不要把上弦杆截面改成 60×60");
Require(cad.MutatingCalls == cadCallsBeforeNegation && cad.DimensionReadCalls == codReadsBeforeNegation &&
    llm.KnowledgeRequests.Count == knowledgeCount && !dimensionNegation.Text.Contains("修改成功"),
    "A dimension-bearing negation must not dispatch CAD or claim success. " + dimensionNegation.Text);
Console.WriteLine("PASS dimension-bearing negation reads and writes no CAD dimensions on an open model");

const string sectionEdit = "把桁架上弦杆截面改成 60×60";
var pending = await SendAsync(vm, sectionEdit);
Require(pending.Text.Contains("确认") && cad.Updates.Count == 0, "The edit did not stop at confirmation. " + pending.Text);
await SendAsync(vm, "取消");
await SendAsync(vm, "确认修改");
Require(cad.Updates.Count == 0, "A cancelled edit was dispatched on a later confirmation.");
Console.WriteLine("PASS cancel clears the pending CAD plan and later confirmation cannot execute it");

var designCountBeforeEdit = llm.DesignRequests.Count;
pending = await SendAsync(vm, sectionEdit);
Require(pending.Text.Contains("确认") && cad.Updates.Count == 0, "The resubmitted edit did not stop at confirmation. " + pending.Text);
await SendAsync(vm, "确认修改");
Require(llm.KnowledgeRequests.Count == knowledgeCount && llm.DesignRequests.Count == designCountBeforeEdit,
    "The deterministic 60×60 edit went to an LLM.");
Require(cad.Updates.Count == 1 && cad.Updates[0].Count == 12, "The confirmed edit did not send one complete 12-item CAD plan.");
var plan = cad.Updates.Single();
Require(plan.Count(item => item.Value == "60") == 8, "Expected eight outer dimensions at 60 mm.");
Require(plan.Count(item => item.PartFilePath.EndsWith("-379.SLDPRT", StringComparison.OrdinalIgnoreCase) &&
    item.Value == "50" && item.DimensionName.Contains("@草图2@", StringComparison.Ordinal)) == 2,
    "The 379 inner profile did not retain the measured 5 mm wall.");
Require(plan.Count(item => item.Value == "1290" && item.ParameterName == "upper_chord.linked_red_tube_length") == 2,
    "The plan did not compensate both red tubes.");
Console.WriteLine("PASS model-open and confirmed 60x60 commands reach CAD sandbox fakes with all 12 dimensions");

var beforeSimulation = (llm.DesignRequests.Count, llm.KnowledgeRequests.Count, cad.MutatingCalls, cad.DimensionReadCalls);
var launch = await SendAsync(vm, "打开 ANSYS APDL");
Require(launcherStarts.SequenceEqual(new[] { simulation.LauncherPath }) &&
    launch.Text.Contains("启动器已启动") && !launch.Text.Contains("仿真完成"), "APDL launch route failed.");
var blockedStudy = await SendAsync(vm, "运行轻量化仿真");
Require(blockedStudy.Text.Contains("还没有配置") && !blockedStudy.Text.Contains("正在"), "Unconfigured study was not rejected.");
var baseline = await SendAsync(vm, "读取轻量化基线");
Require(baseline.Text.Contains("用户提供") && !baseline.Text.Contains("实测"), "No verified baseline must be distinguished from the reference.");
Require(beforeSimulation == (llm.DesignRequests.Count, llm.KnowledgeRequests.Count, cad.MutatingCalls, cad.DimensionReadCalls),
    "An explicit simulation command incorrectly reached the model or CAD.");
await SendAsync(vm, "不要打开 ANSYS APDL");
await SendAsync(vm, "怎么打开 ANSYS APDL？");
Require(launcherStarts.Count == 1 && cad.MutatingCalls == beforeSimulation.Item3,
    "An APDL question or negation launched an executable or reached CAD.");

foreach (var naturalLaunch in new[] { "打开仿真软件", "我看下仿真软件", "你先打开 apdl", "你可以打开 apdl 吗", "APDL" })
{
    var startCount = launcherStarts.Count;
    var requestCount = llm.DesignRequests.Count;
    var result = await SendAsync(vm, naturalLaunch);
    Require(launcherStarts.Count == startCount + 1 && llm.DesignRequests.Count == requestCount + 1 &&
        llm.LastOptions?.AllowApdlLauncherAction == true &&
        launcherStarts.LastOrDefault() == simulation.LauncherPath &&
        result.Text.Contains("启动器已启动") && !result.Text.Contains("仿真完成"),
        $"Natural-language APDL launch intent failed for '{naturalLaunch}'. {result.Text}");
}

var launchesAfterNaturalLanguage = launcherStarts.Count;
foreach (var nonLaunch in new[] { "APDL 是什么？", "不要打开 APDL", "帮我写 APDL 脚本", "怎么运行 APDL 求解？", "我只是问问你能不能打开 APDL" })
{
    await SendAsync(vm, nonLaunch);
}
Require(launcherStarts.Count == launchesAfterNaturalLanguage && cad.MutatingCalls == beforeSimulation.Item3,
    "An APDL information request, script request, solver question, or negation launched an executable or reached CAD.");

Require(ApdlLaunchIntentPolicy.IsCandidate("APDL") &&
    ApdlLaunchIntentPolicy.IsCandidate("我看下仿真软件") &&
    !ApdlLaunchIntentPolicy.IsCandidate("APDL 是什么？") &&
    !ApdlLaunchIntentPolicy.IsCandidate("我只是问问你能不能打开 APDL") &&
    !ApdlLaunchIntentPolicy.IsCandidate("帮我写 APDL 脚本"),
    "The local APDL intent boundary accepted an information or script request.");

llm.ForceMixedApdlAction = true;
var mixedIntent = await SendAsync(vm, "打开仿真软件");
Require(launcherStarts.Count == launchesAfterNaturalLanguage && mixedIntent.Text.Contains("其他操作"),
    "A mixed APDL launcher and CAD action was not rejected as a whole.");
llm.ForceMixedApdlAction = false;

llm.ForceApdlAction = true;
await SendAsync(vm, "帮我写 APDL 脚本");
foreach (var negative in new[] { "不打开APDL", "不用启动APDL", "不要帮我打开APDL", "别给我打开APDL", "不需要启动ANSYS" })
{
    Require(!ApdlLaunchIntentPolicy.IsCandidate(negative), "A negated request became a launcher candidate: " + negative);
    await SendAsync(vm, negative);
}
Require(launcherStarts.Count == launchesAfterNaturalLanguage,
    "A model-proposed launcher action bypassed the local user-intent safety check.");
llm.ForceApdlAction = false;

foreach (var pendingInput in new[] { "APDL", "我看下仿真软件" })
{
    vm.Parameters.Clear();
    vm.Parameters.Add(new ParameterItem { Name = "pending-test", MappingStatus = "OK", SolidWorksTargets = [new SolidWorksTarget()] });
    typeof(MainViewModel).GetProperty(nameof(MainViewModel.DesignStatus))!.SetValue(vm, "待确认");
    var beforePendingLaunch = launcherStarts.Count;
    var beforePendingCad = cad.MutatingCalls;
    var pendingLaunch = await SendAsync(vm, pendingInput);
    Require(launcherStarts.Count == beforePendingLaunch + 1 && cad.MutatingCalls == beforePendingCad &&
        pendingLaunch.Text.Contains("启动器已启动"),
        "The real primary-action entry in pending-confirmation state went to CAD instead of APDL.");
}
vm.Parameters.Clear();
typeof(MainViewModel).GetProperty(nameof(MainViewModel.DesignStatus))!.SetValue(vm, "待输入");

var productionLlm = new LlmService(settings.Llm, dictionary);
var normalizeLlmReply = typeof(LlmService).GetMethod("NormalizeModelResponseWithDiagnostics",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
LlmParseResult NormalizeApdlReply(string json, bool allow) =>
    JsonSerializer.Deserialize<LlmParseResult>((string)normalizeLlmReply.Invoke(productionLlm,
        new object?[] { json, "我看下仿真软件", new LlmChatRequestOptions(AllowApdlLauncherAction: allow) })!)!;
const string launchJson = """{"reply":"准备启动。","actions":["open_apdl_launcher"],"commands":["open_apdl_launcher"],"parameters":[],"needConfirmation":false,"questions":[]}""";
Require(NormalizeApdlReply(launchJson, true).Actions.SequenceEqual(new[] { "open_apdl_launcher" }) &&
    NormalizeApdlReply(launchJson, false).Actions.Count == 0,
    "The production LLM parser did not preserve the explicitly allowed APDL action or exposed it to ordinary CAD requests.");
const string mixedJson = """{"reply":"已打开且修改。","actions":["update_solidworks_dimensions"],"commands":["open_apdl_launcher"],"parameters":[],"needConfirmation":false,"questions":[]}""";
var rejectedMixed = NormalizeApdlReply(mixedJson, true);
Require(rejectedMixed.Actions.Count == 0 && rejectedMixed.NeedConfirmation &&
    !rejectedMixed.Reply.Contains("已打开"), "The production parser hid a mixed action and allowed the launcher.");
var buildPrompt = typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt", BindingFlags.Static | BindingFlags.NonPublic)!;
var launchPrompt = (string)buildPrompt.Invoke(null, new object?[] { new LlmChatRequestOptions(AllowApdlLauncherAction: true) })!;
Require(launchPrompt.Contains("open_apdl_launcher") && launchPrompt.Contains("我看下仿真软件") &&
    launchPrompt.Contains("does not connect to a solver"), "The real model request did not expose the bounded launcher capability.");
Console.WriteLine("PASS APDL launcher uses bounded natural-language intent and keeps information, script, negation, and solver questions action-free");
Console.WriteLine("PASS production LLM prompt and response parser accept only the scoped APDL action and reject mixed actions");

// Plan B regression checks: runtime capability awareness, unified memory, side-question preservation,
// unified lower-chord / lower-truss confirmation, polite read-only queries, and LLM-powered greeting.
var beforeGreetingRequests = llm.DesignRequests.Count;
var greetingReply = await SendAsync(vm, "你好");
Require(llm.DesignRequests.Count == beforeGreetingRequests + 1 &&
    llm.LastOptions?.ReplyOnlyMode == true &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("本地 ANSYS APDL 启动器：已配置且本机可用") ?? false) &&
    !string.IsNullOrWhiteSpace(greetingReply.Text),
    "Greeting must call the LLM with live runtime capabilities instead of returning a hardcoded local template. " + greetingReply.Text);

var knowledgeBeforeApdlQuestions = llm.KnowledgeRequests.Count;
var launchesBeforeApdlQuestions = launcherStarts.Count;
await SendAsync(vm, "仿真软件是什么呢？");
var apdlQuestionOptions = llm.LastOptions ?? throw new InvalidOperationException("Missing LLM options for simulation question.");
Require(llm.KnowledgeRequests.Count == knowledgeBeforeApdlQuestions &&
    launcherStarts.Count == launchesBeforeApdlQuestions &&
    apdlQuestionOptions.ReplyOnlyMode &&
    !apdlQuestionOptions.AllowApdlLauncherAction &&
    (apdlQuestionOptions.RuntimeContextSummary?.Contains("本地 ANSYS APDL 启动器：已配置且本机可用") ?? false) &&
    !(apdlQuestionOptions.RuntimeContextSummary?.Contains(":\\") ?? false),
    "Simulation question did not carry privacy-safe live APDL capability context.");

var replyOnlyPrompt = (string)buildPrompt.Invoke(null, new object?[] { apdlQuestionOptions })!;
Require(replyOnlyPrompt.Contains("本地 ANSYS APDL 启动器：已配置且本机可用") &&
    replyOnlyPrompt.Contains("不要输出 JSON") &&
    !replyOnlyPrompt.Contains("reaction-frame") &&
    !replyOnlyPrompt.Contains("unless the program has explicitly connected a real solver"),
    "Reply-only system prompt still contains stale contradictions or misses live runtime context.");

var normalizeMethod = typeof(LlmService).GetMethod("NormalizeModelResponseWithDiagnostics",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
var plainReplyJson = (string)normalizeMethod.Invoke(productionLlm,
    new object?[] { "本程序已配置本地 ANSYS APDL 启动器，可以直接说打开 APDL。", "这里面不是有ansys apdl吗？", apdlQuestionOptions })!;
var plainParsed = JsonSerializer.Deserialize<LlmParseResult>(plainReplyJson)!;
Require(plainParsed.Actions.Count == 0 && plainParsed.Reply.Contains("已配置本地 ANSYS APDL 启动器"),
    "Plain-text reply-only response was not wrapped cleanly.");

var launchesBeforeDirectApdl = launcherStarts.Count;
await SendAsync(vm, "打开apdl");
Require(launcherStarts.Count == launchesBeforeDirectApdl + 1, "Direct '打开apdl' did not start launcher.");
await SendAsync(vm, "刚才启动器打开了吗？");
var historyAfterApdl = llm.DesignRequests.Last().History;
Require(historyAfterApdl.Any(item => item.Role == "user" && item.Content == "打开apdl") &&
    historyAfterApdl.Any(item => item.Role == "assistant" && item.Content.Contains("启动器已启动")) &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("本会话 APDL 启动器记录：已启动") ?? false) &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("open_apdl_launcher") ?? false),
    "Direct '打开apdl' action was lost from unified conversation memory or runtime action audit.");

// Ensure unified history remains completely compliant with KnowledgeDisclosureGuard.RejectKnowledgeOnLegacyPath.
var rejectLegacy = typeof(KnowledgeDisclosureGuard).GetMethod("RejectKnowledgeOnLegacyPath",
    BindingFlags.Static | BindingFlags.NonPublic)!;
rejectLegacy.Invoke(null, new object?[] { historyAfterApdl, "刚才启动器打开了吗？" });

// Polite editable-parameter query must NOT be blocked by '?' or '吗', and must present plain 8-zone table + 4 quick chips + annotated vehicle diagram.
var politeQueryReply = await SendAsync(vm, "能帮我查一下可编辑参数吗？");
Require(llm.LastOptions?.ReplyOnlyMode == false &&
        politeQueryReply.Text.Contains("当前可编辑项", StringComparison.Ordinal) &&
        politeQueryReply.Text.Contains("悬臂端塔架与爬梯", StringComparison.Ordinal) &&
        politeQueryReply.SuggestedActions.Count == 4 &&
        politeQueryReply.AttachedImages.Count == 1 &&
        !politeQueryReply.AttachedImages[0].RelativePath.Contains(":\\", StringComparison.Ordinal),
    $"Polite editable-parameter query missing plain table / chips / diagram (chips={politeQueryReply.SuggestedActions.Count}, imgs={politeQueryReply.AttachedImages.Count}). {politeQueryReply.Text}");

// Lower chord & lower truss MUST now require explicit confirmation, and side questions must preserve the pending plan.
var updatesBeforeLowerChord = cad.Updates.Count;
var lowerChordPending = await SendAsync(vm, "把下弦杆截面改成 80x80x6");
Require(lowerChordPending.Text.Contains("待确认修改") && cad.Updates.Count == updatesBeforeLowerChord &&
    vm.HasPendingCadConfirmation && vm.ConfirmBusinessCommand.CanExecute(null),
    "Lower chord edit bypassed confirmation gate or left ConfirmBusinessCommand disabled. " + lowerChordPending.Text);

await SendAsync(vm, "这里面不是有ansys apdl吗？");
Require((llm.LastOptions?.RuntimeContextSummary?.Contains("当前有待确认的尺寸修改计划") ?? false) &&
    cad.Updates.Count == updatesBeforeLowerChord,
    "Side question wiped the pending lower-chord confirmation plan.");
await SendAsync(vm, "取消");
await SendAsync(vm, "确认修改");
Require(cad.Updates.Count == updatesBeforeLowerChord, "Cancelled lower-chord edit still executed on confirmation.");

var lowerTrussPending = await SendAsync(vm, "把下桁架改成 60x60x6");
Require(lowerTrussPending.Text.Contains("待确认修改") && cad.Updates.Count == updatesBeforeLowerChord &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Lower truss edit bypassed confirmation gate or left ConfirmBusinessCommand disabled. " + lowerTrussPending.Text);
await SendAsync(vm, "取消");

var invalidLowerThickness = await SendAsync(vm, "把下弦杆壁厚改成 15");
Require(invalidLowerThickness.Text.Contains("超出允许范围") && cad.Updates.Count == updatesBeforeLowerChord,
    "Invalid lower-chord wall thickness was not rejected before confirmation. " + invalidLowerThickness.Text);

Console.WriteLine("PASS Plan B runtime context injection, unified memory across APDL/CAD/RAG, polite parameter query, and unified lower-chord/lower-truss confirmation");

// =========================================================================
// Continuous Intelligent Design Upgrade Checks:
// 1) Deterministic Q355B Section Mechanics & 3-Tier Safety Domain
// 2) Live Structure Dimension Snapshot & Engineering Advisor Context
// 3) Multi-Project / Multi-Conversation Persistence Across Simulated Restarts
// =========================================================================
var baseCalc = SectionMechanicsCalculator.CalculateRectangularTube(70m, 70m, 5m);
Require(baseCalc.IsGeometryValid && baseCalc.AreaMm2 == 1300m && baseCalc.LineMassKgPerM == 10.205m &&
    Math.Round(baseCalc.IxMm4 / 100000m, 2) == 9.21m &&
    baseCalc.LinkedUpperRedTubeLengthMm == 1280m &&
    baseCalc.EffectiveHorizontalWalkwayWidthMm == 1270m &&
    baseCalc.DomainTier == SectionSafetyDomainTier.GeometricExecutable,
    "Baseline 70x70x5 mechanics calculation mismatch.");

var optCalc = SectionMechanicsCalculator.CalculateRectangularTube(80m, 80m, 4m);
Require(optCalc.IsGeometryValid && optCalc.MassDeltaPercentVsBase == -6.5m && optCalc.IxDeltaPercentVsBase == 27.5m &&
    optCalc.LinkedUpperRedTubeLengthMm == 1270m && optCalc.EffectiveHorizontalWalkwayWidthMm == 1260m &&
    optCalc.DomainTier == SectionSafetyDomainTier.GeometricExecutable,
    "Optimized 80x80x4 stiffening-while-lightening calculation mismatch.");

var thinCalc = SectionMechanicsCalculator.CalculateRectangularTube(70m, 70m, 4m);
Require(thinCalc.MassDeltaPercentVsBase == -18.8m && thinCalc.IxDeltaPercentVsBase == -16.4m,
    "70x70x4 wall-thinning calculation mismatch.");

var lightSmallCalc = SectionMechanicsCalculator.CalculateRectangularTube(50m, 50m, 4m);
Require(lightSmallCalc.IsGeometryValid && lightSmallCalc.DomainTier == SectionSafetyDomainTier.GeometricExecutable &&
    lightSmallCalc.EngineeringNote.Contains("仿真", StringComparison.Ordinal),
    "50x50x4 lightweighting candidate should remain open to simulation-driven verification.");

var degenerateCalc = SectionMechanicsCalculator.CalculateRectangularTube(40m, 40m, 20m);
Require(!degenerateCalc.IsGeometryValid && degenerateCalc.DomainTier == SectionSafetyDomainTier.InvalidGeometry,
    "40x40x20 zero-cavity tube must be rejected as InvalidGeometry.");
Console.WriteLine("PASS Q355B section mechanics calculator & simulation-driven evaluation");

// In vm above, upper chord was already confirmed at 60x60 (V1)! Verify natural read-only structure queries & advisor math:
var dimQueryCallsBefore = cad.MutatingCalls;
await SendAsync(vm, "现在的尺寸是多少？目前下桁架的截面尺寸是多少？");
var dimSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(llm.LastOptions?.ReplyOnlyMode == true && cad.MutatingCalls == dimQueryCallsBefore,
    "Read-only structure dimension question must stay in ReplyOnlyMode with zero CAD mutations.");
Require(dimSummary.Contains("【当前项目结构截面尺寸状态", StringComparison.Ordinal) &&
    dimSummary.Contains("上弦杆截面尺寸：外宽 60 mm × 外高 60 mm × 壁厚 5 mm", StringComparison.Ordinal) &&
    dimSummary.Contains("下弦杆截面尺寸：外宽 70 mm × 外高 70 mm × 壁厚 5 mm", StringComparison.Ordinal) &&
    dimSummary.Contains("上弦横向联动红管长度 = 1290 mm", StringComparison.Ordinal),
    "Structure dimension query did not inject live unified upper/lower chord snapshot: " + dimSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, dimSummary });

await SendAsync(vm, "上弦杆的取值范围是多少？如果改成 80x80x4 怎么样？");
var advisorSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(advisorSummary.Contains("有限元仿真", StringComparison.Ordinal) &&
    !advisorSummary.Contains("减重 -6.5%", StringComparison.Ordinal) &&
    advisorSummary.Contains("80×80×4", StringComparison.Ordinal) &&
    advisorSummary.Contains("1270 mm", StringComparison.Ordinal),
    "Engineering advisor guidance did not keep pre-simulation advice free of premature weight-reduction percentages: " + advisorSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, advisorSummary });
Console.WriteLine("PASS live structure dimension snapshot & engineering advisor guidance pass disclosure guard");

// Cross-restart multi-project & multi-conversation persistence test
var persistStoreDir = Path.Combine(workspaceRoot, "persisted_projects_store");
var workspace1 = new ModelWorkspaceManager(workspaceOptions, service);
var dispatcher1 = new CommandDispatcher(service, workspace1, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var store1 = new DesignProjectStoreService(persistStoreDir, workspaceOptions);
var vm1 = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher1, workspace1,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, store1);

Require(vm1.CurrentVersionTag == "V0" && vm1.FilteredProjects.Count == 1, "Fresh project store must start at V0 with 1 default project.");
await SendAsync(vm1, "打开当前模型");
await SendAsync(vm1, "把桁架上弦杆截面改成 60×60");
await SendAsync(vm1, "确认修改");
Require(vm1.CurrentVersionTag == "V1" && vm1.CurrentUpperChordHud.Contains("60×60×5", StringComparison.Ordinal),
    "Confirmed CAD edit did not advance project version to V1 (60x60x5). " + vm1.CurrentUpperChordHud);

// Create a 2nd follow-up conversation inside the same project; verify it shares V1 snapshot
await vm1.CreateNewConversationCommand.ExecuteAsync();
Require(vm1.ActiveProject?.Conversations.Count == 2, "Expected 2 conversations in default project.");
await SendAsync(vm1, "跟进一下，目前上弦杆尺寸是多少？");
Require((llm.LastOptions?.RuntimeContextSummary ?? string.Empty).Contains("上弦杆截面尺寸：外宽 60 mm × 外高 60 mm × 壁厚 5 mm", StringComparison.Ordinal),
    "Second conversation in same project did not inherit V1 structural state.");

// Fork a derived project from V1; verify isolated workspace path & inherited V1 state
var defaultProjVm = vm1.FilteredProjects.Single(p => p.Id == "proj-default");
await vm1.ForkProjectCommand.ExecuteAsync(defaultProjVm);
var forkedProjectId = vm1.ActiveProject?.Id ?? throw new InvalidOperationException("Forked project missing.");
Require(forkedProjectId != "proj-default" && vm1.CurrentVersionTag == "V1" &&
    vm1.CurrentUpperChordHud.Contains("60×60×5", StringComparison.Ordinal) &&
    !string.Equals(workspace1.WorkingModelFolder, workspaceOptions.WorkingModelFolder, StringComparison.OrdinalIgnoreCase),
    "Forked project did not inherit V1 state or switch to an isolated workspace directory.");

// Queue rollback to V0 checkpoint and verify confirmation gate is enforced, then cancel
var v0Checkpoint = vm1.ActiveVersionHistory.Last(cp => cp.VersionNumber == 0);
var updatesBeforeRollback = cad.Updates.Count;
await vm1.RollbackToVersionCommand.ExecuteAsync(v0Checkpoint);
Require(vm1.ChatMessages.Last().Text.Contains("待确认修改", StringComparison.Ordinal) && cad.Updates.Count == updatesBeforeRollback,
    "Version rollback bypassed confirmation gate.");
await SendAsync(vm1, "取消");

// Export thesis experiment Markdown report
var reportDir = Path.Combine(workspaceRoot, "exported_reports");
var reportPath = store1.ExportProjectMarkdownReport("proj-default", reportDir);
Require(File.Exists(reportPath) && File.ReadAllText(reportPath, Encoding.UTF8).Contains("60×60×5", StringComparison.Ordinal),
    "Exported Markdown report missing V1 60x60x5 record.");

// Save unsent draft and simulate full process exit + cold restart on disk!
vm1.UserInput = "重启后继续优化下弦杆 80x80x4";
vm1.FlushActiveSessionOnExit();

var workspace2 = new ModelWorkspaceManager(workspaceOptions, service);
var dispatcher2 = new CommandDispatcher(service, workspace2, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var store2 = new DesignProjectStoreService(persistStoreDir, workspaceOptions);
var vm2 = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher2, workspace2,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, store2);

Require(vm2.ActiveProject?.Id == forkedProjectId &&
    vm2.CurrentVersionTag == "V1" &&
    vm2.CurrentUpperChordHud.Contains("60×60×5", StringComparison.Ordinal) &&
    vm2.UserInput == "重启后继续优化下弦杆 80x80x4" &&
    vm2.FilteredProjects.Count == 2,
    "Cold-restarted ViewModel did not restore active project, V1 snapshot, draft input, or project list.");

// Switch back to proj-default in vm2 and verify its 2 conversations and history survived restart
var restoredDefaultVm = vm2.FilteredProjects.Single(p => p.Id == "proj-default");
await vm2.SelectProjectCommand.ExecuteAsync(restoredDefaultVm);
Require(vm2.ActiveProject?.Id == "proj-default" &&
    vm2.ActiveProject.Conversations.Count == 2 &&
    vm2.ChatMessages.Any(m => m.Text.Contains("跟进一下", StringComparison.Ordinal)) &&
    string.Equals(workspace2.WorkingModelFolder, workspaceOptions.WorkingModelFolder, StringComparison.OrdinalIgnoreCase),
    "Switching back to proj-default after restart did not restore conversations or default workspace folder.");

// Verify unique project numbering after deleting earlier projects (regression for duplicate "检查车设计方案 2")
await vm2.DeleteProjectCommand.ExecuteAsync(restoredDefaultVm);
Require(vm2.FilteredProjects.Count == 1 && vm2.FilteredProjects[0].RawName == "检查车设计方案 1",
    "Expected single remaining project named 检查车设计方案 1, got: " + string.Join(", ", vm2.FilteredProjects.Select(p => p.RawName)));
await vm2.CreateProjectCommand.ExecuteAsync();
Require(vm2.FilteredProjects.Count == 2 && vm2.ActiveProject?.Name == "检查车设计方案 2",
    "Expected second project named 检查车设计方案 2, got: " + string.Join(", ", vm2.FilteredProjects.Select(p => p.RawName)));
var scheme1Vm = vm2.FilteredProjects.Single(p => p.RawName == "检查车设计方案 1");
await vm2.DeleteProjectCommand.ExecuteAsync(scheme1Vm);
// Now only "检查车设计方案 2" remains (Count == 1); creating another MUST produce "检查车设计方案 3", NOT a duplicate "检查车设计方案 2"!
await vm2.CreateProjectCommand.ExecuteAsync();
Require(vm2.FilteredProjects.Count == 2 &&
    vm2.FilteredProjects.Select(p => p.RawName).Distinct(StringComparer.OrdinalIgnoreCase).Count() == 2 &&
    vm2.ActiveProject?.Name == "检查车设计方案 3",
    "Creating a project after deleting an older one caused duplicate numbering: " + string.Join(", ", vm2.FilteredProjects.Select(p => p.RawName)));

// Verify deleting ALL projects including the very last one enters Option 1A clean empty state (0 messages, HasActiveProject == false)
foreach (var projItem in vm2.FilteredProjects.ToArray())
{
    await vm2.DeleteProjectCommand.ExecuteAsync(projItem);
}
Require(vm2.FilteredProjects.Count == 0 && vm2.ActiveProject is null && vm2.HasZeroProjects && !vm2.HasActiveProject && vm2.ChatMessages.Count == 0,
    "Deleting the last remaining project did not enter clean Option 1A empty state.");

var workspace3 = new ModelWorkspaceManager(workspaceOptions, service);
var dispatcher3 = new CommandDispatcher(service, workspace3, members, parser, scans, recommendation,
    new TrussParameterSetupStateService(service, scans, members));
var store3 = new DesignProjectStoreService(persistStoreDir, workspaceOptions);
var vm3 = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher3, workspace3,
    settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, store3);
Require(vm3.FilteredProjects.Count == 0 && vm3.ActiveProject is null && !vm3.HasActiveProject && vm3.ChatMessages.Count == 0,
    "Cold restart unexpectedly resurrected a deleted project or fake chat bubble.");

// Creating a new project from Option 1A empty state cleanly creates "检查车设计方案 1" with welcome message (no hardcoded 60~90)
await vm3.CreateProjectCommand.ExecuteAsync();
Require(vm3.FilteredProjects.Count == 1 && vm3.ActiveProject?.Name == "检查车设计方案 1" && vm3.HasActiveProject &&
    vm3.ChatMessages.Count == 1 && !vm3.ChatMessages[0].Text.Contains("60~90", StringComparison.Ordinal),
    "Creating project from Option 1A empty state failed: " + vm3.ActiveProject?.Name);

// Verify 4-state LLM status machine notifies both text AND dot color flags (regression for yellow dot staying stuck after online)
var notifiedProps = new List<string>();
vm3.PropertyChanged += (_, e) => { if (!string.IsNullOrEmpty(e.PropertyName)) notifiedProps.Add(e.PropertyName); };
llm.TestConnectionHandler = () => new LlmConnectionTestResult(
    true, "https://local.test", "gpt-test", true, 200, 120,
    null, "models_probe", "gpt-test", 0, 0, 0, "ok", "pong", "pong", null, null, null, null);
await vm3.TestLlmConnectionCommand.ExecuteAsync();
Require(vm3.GptStatusSummary.Contains("在线", StringComparison.Ordinal) &&
    vm3.IsLlmStatusOnline && !vm3.IsLlmStatusConnecting && !vm3.IsLlmStatusError &&
    notifiedProps.Contains(nameof(MainViewModel.IsLlmStatusOnline)),
    "TestLlmConnectionCommand updated text without flipping IsLlmStatusOnline green-dot flag.");

llm.TestConnectionHandler = () => new LlmConnectionTestResult(
    false, "https://local.test", "gpt-test", true, null, 50,
    null, null, null, null, null, null, null, "", "", null, "TimeoutException", "连接超时", null);
await vm3.TestLlmConnectionCommand.ExecuteAsync();
Require(vm3.IsLlmStatusError && !vm3.IsLlmStatusOnline && vm3.GptStatusSummary.Contains("异常", StringComparison.Ordinal),
    "Failed connection test did not transition to error red-dot state.");
llm.TestConnectionHandler = null;
Console.WriteLine("PASS 4-state LLM connectivity status machine, green/red dot synchronization, and reconnect probe");
Console.WriteLine("PASS multi-project lazy/forked workspaces, unique numbering, zero-project deletion, auto-creation, report export, and cold-restart persistence");

// --- Per-conversation log isolation, persistence, and SaveFileDialog + clipboard .txt export checks ---
Require(vm3.LogEntries.Count > 0, "Expected TestLlmConnectionCommand logs in vm3 current conversation.");
var conv1Id = vm3.ActiveProject!.ActiveConversationId;
var conv1LogCount = vm3.LogEntries.Count;
Require(vm3.Logs.Contains("[LLM Test]", StringComparison.Ordinal), "Expected LLM test logs in conversation 1.");

// Test ExportLogsCommand cancel path (must not write or touch clipboard)
string? copiedByExport = null;
vm3.ClipboardWriterOverride = text => { copiedByExport = text; return Task.FromResult(true); };
vm3.SelectLogExportPathHandler = (_, _) => null;
await vm3.ExportLogsCommand.ExecuteAsync();
Require(copiedByExport is null && vm3.StatusMessage.Contains("已取消导出日志", StringComparison.Ordinal),
    "Cancelling log export unexpectedly wrote clipboard or wrong status: " + vm3.StatusMessage);

// Test ExportLogsCommand save + sync clipboard copy path
var exportedLogDir = Path.Combine(workspaceRoot, "exported_logs");
string? capturedSuggestedName = null;
string? exportedTxtPath = null;
vm3.SelectLogExportPathHandler = (suggestedName, _) =>
{
    capturedSuggestedName = suggestedName;
    exportedTxtPath = Path.Combine(exportedLogDir, suggestedName);
    return exportedTxtPath;
};
await vm3.ExportLogsCommand.ExecuteAsync();
Require(!string.IsNullOrWhiteSpace(capturedSuggestedName) && capturedSuggestedName.EndsWith(".txt", StringComparison.OrdinalIgnoreCase),
    "Log export did not suggest a .txt file name: " + capturedSuggestedName);
Require(!string.IsNullOrWhiteSpace(exportedTxtPath) && File.Exists(exportedTxtPath),
    "Log export did not create the chosen .txt file.");
var exportedFileText = File.ReadAllText(exportedTxtPath!, Encoding.UTF8);
Require(exportedFileText.Contains("单对话运行日志", StringComparison.Ordinal) &&
    exportedFileText.Contains("检查车设计方案 1", StringComparison.Ordinal) &&
    exportedFileText.Contains("[LLM Test]", StringComparison.Ordinal) &&
    string.Equals(copiedByExport, exportedFileText, StringComparison.Ordinal) &&
    vm3.StatusMessage.Contains("并已同步复制到剪贴板", StringComparison.Ordinal),
    "Exported .txt log content or synced clipboard copy did not match expectations: " + vm3.StatusMessage);

// Creating a new conversation MUST start with clean 0 logs (no accumulation from conv1!)
await vm3.CreateNewConversationCommand.ExecuteAsync();
var conv2Id = vm3.ActiveProject!.ActiveConversationId;
Require(conv2Id != conv1Id && vm3.LogEntries.Count == 0 && string.IsNullOrEmpty(vm3.Logs),
    $"New conversation did not isolate logs cleanly (count={vm3.LogEntries.Count}).");

await SendAsync(vm3, "解释当前能力");
Require(vm3.LogEntries.Count > 0 && !vm3.Logs.Contains("[LLM Test]", StringComparison.Ordinal),
    "Conversation 2 logs were polluted by Conversation 1 logs.");
var conv2LogCount = vm3.LogEntries.Count;

// Switching back to conv1 MUST restore conv1's saved logs!
var conv1VmItem = vm3.FilteredProjects.Single().Conversations.Single(c => c.Id == conv1Id);
await vm3.SelectConversationCommand.ExecuteAsync(conv1VmItem);
Require(vm3.LogEntries.Count == conv1LogCount && vm3.Logs.Contains("[LLM Test]", StringComparison.Ordinal),
    "Switching back to Conversation 1 did not restore its persisted logs.");

// ClearLogsCommand clears ONLY conv1 and persists cleared state; conv2 remains intact
await vm3.ClearLogsCommand.ExecuteAsync();
Require(vm3.LogEntries.Count == 0, "ClearLogsCommand did not clear Conversation 1 logs.");
var conv2VmItem = vm3.FilteredProjects.Single().Conversations.Single(c => c.Id == conv2Id);
await vm3.SelectConversationCommand.ExecuteAsync(conv2VmItem);
Require(vm3.LogEntries.Count == conv2LogCount, "Clearing Conversation 1 logs unexpectedly affected Conversation 2.");
conv1VmItem = vm3.FilteredProjects.Single().Conversations.Single(c => c.Id == conv1Id);
await vm3.SelectConversationCommand.ExecuteAsync(conv1VmItem);
Require(vm3.LogEntries.Count == 0, "Cleared state of Conversation 1 did not persist after switching away and back.");
Console.WriteLine("PASS per-conversation log isolation, persistence, and SaveFileDialog + clipboard .txt log export");

// --- Phase 1 LLM parsing & safety guard regression checks ---
// 1. "打开模型，我看一下，我看看最初的模型是什么样子的" must NOT be trapped in PureQuestion / ReplyOnlyMode!
var openBeforeNatural = cad.Opened.Count;
var naturalOpenReply = await SendAsync(vm3, "打开模型，我看一下，我看看最初的模型是什么样子的");
Require(llm.LastOptions?.ReplyOnlyMode == false && cad.Opened.Count == openBeforeNatural + 1 &&
    naturalOpenReply.Text.Contains("模型已打开", StringComparison.Ordinal),
    $"Natural open-model command was blocked by PureQuestion: ReplyOnly={llm.LastOptions?.ReplyOnlyMode}, Opened={cad.Opened.Count}, Text={naturalOpenReply.Text}");

// 2. "解释当前能力" and "你这个智能设计系统可以做什么?" route to CapabilityQuestion ReplyOnlyMode (no JSON repair needed)
//    AND when SolidWorks IS genuinely open, factual "当前 SolidWorks 模型已打开..." reply is preserved (no false-positive kill or double rewrite!)
llm.CustomDesignReply = """{"reply":"当前 SolidWorks 模型已打开，我可以协助你查询截面尺寸、评估上/下弦杆调整方案并启动 APDL。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
var explainOpenReply = await SendAsync(vm3, "解释当前能力");
Require(llm.LastOptions?.ReplyOnlyMode == true && llm.LastOptions.IntentLabel == "CapabilityQuestion" &&
    explainOpenReply.Text.Contains("当前 SolidWorks 模型已打开", StringComparison.Ordinal) &&
    !explainOpenReply.Text.Contains("我没有解析到可执行动作", StringComparison.Ordinal),
    "Capability explanation while model is open was falsely killed or misrouted: " + explainOpenReply.Text);

var systemCanDoReply = await SendAsync(vm3, "你这个智能设计系统可以做什么?");
Require(llm.LastOptions?.ReplyOnlyMode == true && llm.LastOptions.IntentLabel == "CapabilityQuestion" &&
    systemCanDoReply.Text.Contains("当前 SolidWorks 模型已打开", StringComparison.Ordinal),
    "System capability question was not routed to CapabilityQuestion or falsely killed: " + systemCanDoReply.Text);

// 3. Even while SolidWorks is open, explicit hallucinated execution claims ("已为你打开并已完成修改，已保存") MUST still be blocked
//    AND must fall back to CapabilityQuestion guidance (NEVER to "我没有解析到可执行动作..." via double rewrite!).
llm.CustomDesignReply = """{"reply":"已为你打开并已完成修改，已保存模型。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
var blockedHallucinationReply = await SendAsync(vm3, "你可以做什么？");
Require(!blockedHallucinationReply.Text.Contains("已完成修改", StringComparison.Ordinal) &&
    !blockedHallucinationReply.Text.Contains("我没有解析到可执行动作", StringComparison.Ordinal) &&
    blockedHallucinationReply.Text.Contains("可以协助您完成以下工作", StringComparison.Ordinal) &&
    blockedHallucinationReply.Text.Contains("工程规范与附图查证", StringComparison.Ordinal),
    "Hallucinated execution claim was not safely rewritten to CapabilityQuestion fallback: " + blockedHallucinationReply.Text);

// 4. When SolidWorks is CLOSED, claiming "模型已打开" on a reply-only turn MUST still be blocked!
cad.Opened.Clear();
llm.CustomDesignReply = """{"reply":"当前 SolidWorks 模型已打开，你可以直接修改。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
var blockedClosedOpenClaim = await SendAsync(vm3, "你可以做什么？");
Require(!blockedClosedOpenClaim.Text.Contains("你可以直接修改", StringComparison.Ordinal) &&
    !blockedClosedOpenClaim.Text.Contains("我没有解析到可执行动作", StringComparison.Ordinal),
    "False model-open claim while SolidWorks is closed was not blocked: " + blockedClosedOpenClaim.Text);
llm.CustomDesignReply = null;
Console.WriteLine("PASS Phase 1 LLM parsing & state-aware safety guard regression checks");

// --- Extensible Multi-Standard Knowledge Base checks (GB/T 3811 + JT/T 1430 + GB 50017 + GB/T 6728 + GB/T 1591 + GB 50661 + live dynamic drop-in) ---
var kbSearch = LocalKnowledgeSearchService.CreateForApplication();
var catalogSummary = kbSearch.BuildKnowledgeBaseCatalogSummary();
Require(catalogSummary.Contains("GB/T 3811-2008", StringComparison.Ordinal) &&
    catalogSummary.Contains("JT/T 1430-2022", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB 50017-2017", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB/T 6728-2025", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB/T 1591-2018", StringComparison.Ordinal) &&
    catalogSummary.Contains("GB 50661-2011", StringComparison.Ordinal),
    "Multi-standard knowledge base catalog did not discover all 6 standards: " + catalogSummary);

// 1. JT/T 1430-2022 end-to-end RAG query & DisclosureGuard pass
llm.KnowledgeAnswer = "依据检查车规范，钢桁架悬臂端最大竖向挠度不应大于 L'/400 [E1]。";
var jttReply = await SendAsync(vm3, "按 JT/T 1430-2022，钢桁架检查车悬臂端竖向挠度限值是多少？");
Require(jttReply.IsLocalKnowledgeReply &&
    jttReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
    jttReply.LocalSources.Any(s => s.Source.SourceDocument == "JT_T_1430_2022/verified/02_deflection_and_load_capacity.md" &&
                                   s.Source.Standard == "JT/T 1430-2022"),
    "JT/T 1430-2022 deflection query failed RAG retrieval or disclosure check: " + jttReply.Text);

// 2. GB 50017-2017 end-to-end RAG query & DisclosureGuard pass
llm.KnowledgeAnswer = "依据钢结构设计标准，轴心受压箱形截面壁板不出现局部失稳的宽厚比限值为 b/t <= 40εk [E1]。";
var gb50017Reply = await SendAsync(vm3, "按 GB 50017-2017，轴心受压箱形方管壁板宽厚比限值是多少？");
Require(gb50017Reply.IsLocalKnowledgeReply &&
    gb50017Reply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
    gb50017Reply.LocalSources.Any(s => s.Source.Standard == "GB 50017-2017" &&
                                       s.Source.SourceDocument.StartsWith("GB_50017_2017/verified/", StringComparison.Ordinal)),
    "GB 50017-2017 width-thickness query failed RAG retrieval or disclosure check: " + gb50017Reply.Text);

// 3. Previously locked GB/T 3811-2008 deflection/stiffness card now passes DisclosureGuard too
llm.KnowledgeAnswer = "依据 GB/T 3811-2008，有效悬臂位置挠度推荐不大于 L1/350 [E1]。";
var gb3811StiffnessReply = await SendAsync(vm3, "按 GB/T 3811-2008，主梁悬臂静挠度 L1/350 的刚度要求是什么？");
Require(gb3811StiffnessReply.IsLocalKnowledgeReply &&
    gb3811StiffnessReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
    gb3811StiffnessReply.LocalSources.Any(s => s.Source.SourceDocument is "verified/02_main_girder_stiffness.md" or "verified/09_deflection_requirement.md"),
    "Unlocked GB/T 3811-2008 stiffness/deflection rule failed RAG or disclosure check: " + gb3811StiffnessReply.Text);

// 3b. Audited & expanded GB/T 3811-2008 structural/simulation rules end-to-end RAG + DisclosureGuard verification
var gb3811UpgradedChecks = new (string Query, string ExpectedFile, string ExpectedClauseFragment, string MockAnswer)[]
{
    ("按 GB/T 3811-2008 表28，主要承载桁架弦杆受压和受拉容许长细比是多少？",
        "verified/02_main_girder_stiffness.md", "表28",
        "依据 GB/T 3811-2008 表28，主要承载桁架弦杆受压容许长细比为 150、受拉为 180 [E1]。"),
    ("按 GB/T 3811-2008 第5.8节应力比法和附录O，结构疲劳校核怎么确定K2和K4等级？",
        "verified/04_fatigue_check.md", "附录O",
        "依据 GB/T 3811-2008 第5.8节与附录O，结构疲劳采用应力比法，E4级及以上应校核，推荐K2并尽量避免K4 [E1]。"),
    ("按 GB/T 3811-2008 表34，闭口截面方管的最小防腐蚀壁厚是多少？",
        "verified/13_structural_detailing_and_minimum_thickness.md", "表34",
        "依据 GB/T 3811-2008 表34，闭口截面在微弱、中等、严重腐蚀环境下的最小厚度分别为 2.5 mm、4 mm、6 mm [E1]。"),
    ("按 GB/T 3811-2008 附录I，如何通过 ZA、ZB、ZC 评价脆性破坏并选择钢材质量组别？",
        "verified/14_brittle_fracture_and_steel_grade.md", "附录I",
        "依据 GB/T 3811-2008 附录I，按焊缝类别ZA、厚度ZB与最低环境温度ZC之和确定钢材质量组别 1~4 [E1]。"),
    ("按 GB/T 3811-2008 第6.3.4节，车轮在工字钢下翼缘运行时的有效接触宽度和允许轮压怎么校核？",
        "verified/15_wheel_rail_and_mechanical_parts.md", "6.3.4",
        "依据 GB/T 3811-2008 第6.3.4节，车轮在工字钢下翼缘运行有效接触宽度 l = w - r，静强校核 Pmax <= 1.9 k D l [E1]。"),
    ("按 GB/T 3811-2008 第9.3.4节，安全栏杆的水平集中载荷 F=300L 和最大位移限值是多少？",
        "verified/16_structural_safety_clearance_and_guardrails.md", "9.3.4",
        "依据 GB/T 3811-2008 第9.3.4节，手扶栏杆应承受水平集中载荷 F = 300L 且无永久变形、最大位移不超过 30 mm [E1]。")
};

foreach (var check in gb3811UpgradedChecks)
{
    llm.KnowledgeAnswer = check.MockAnswer;
    var checkReply = await SendAsync(vm3, check.Query);
    Require(checkReply.IsLocalKnowledgeReply &&
        checkReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
        checkReply.LocalSources.Any(s =>
            s.Source.SourceDocument == check.ExpectedFile &&
            s.Source.Clause.Contains(check.ExpectedClauseFragment, StringComparison.Ordinal)),
        $"Upgraded GB/T 3811 check failed for '{check.ExpectedFile}': status={checkReply.LocalCitationStatus}, sources={string.Join(",", checkReply.LocalSources.Select(x => x.Source.SourceDocument))}, reply={checkReply.Text}");
}
Console.WriteLine("PASS audited & expanded GB/T 3811-2008 structural/simulation rules (表28/附录O/表34/附录I/6.3.4/9.3.4)");

// 3b-2. Newly integrated GB/T 6728-2025, GB/T 1591-2018 & GB 50661-2011 end-to-end RAG + DisclosureGuard + evidence table/figure verification
var newStandardChecks = new (string Query, string ExpectedStandard, string ExpectedFile, string MustContainInEvidence, string MockAnswer)[]
{
    ("按 GB/T 6728-2025 表1，70×70×5 方管的理论重量和惯性矩是多少？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/01_square_hollow_sections.md", "87.363",
        "依据 GB/T 6728-2025 表1，70×70×5 方管理论重量 9.700 kg/m，惯性矩 Ix = 87.363 cm⁴ [E1]。"),
    ("按 GB/T 6728-2025 表2，80×60×5 和 120×80×5 矩管的惯性矩和回转半径是多少？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/02_rectangular_hollow_sections.md", "106.009",
        "依据 GB/T 6728-2025 表2，80×60×5 矩管强弱轴惯性矩为 106.009 / 68.395 cm⁴ [E1]。"),
    ("按 GB/T 6728-2025 表4 和 附录B，Q355B 低合金钢方管的外圆弧半径和壁厚允许偏差是多少？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/03_tolerances_corner_radius_and_formulas.md", "±0.32",
        "依据 GB/T 6728-2025 表4与表B.1，3<t<=6 mm 低合金钢外圆弧半径为 (2.0~3.0)t，4<t<=5 mm 壁厚偏差为 ±0.32 mm [E1]。"),
    ("按 GB/T 6728-2025 表25 和 6.11，355 级冷弯方管的力学性能和热浸镀锌层重量要求是什么？",
        "GB/T 6728-2025", "GB_T_6728_2025/verified/04_material_mechanical_and_weld_quality.md", "200 g/m²",
        "依据 GB/T 6728-2025 表25与6.11，355级冷弯型钢 ReH>=355 MPa、闭口热浸镀锌层重量 >=200 g/m² [E1]。"),
    ("按 GB/T 1591-2018 表1 和 表2，热轧 Q355B 钢材的碳当量 CEV 计算公式和上限是多少？",
        "GB/T 1591-2018", "GB_T_1591_2018/verified/01_grade_designation_and_chemical_composition.md", "0.45",
        "依据 GB/T 1591-2018 第7.1.4条与表2，厚度 <=30 mm 热轧 Q355B 碳当量 CEV 不大于 0.45% [E1]。"),
    ("按 GB/T 1591-2018 表7 和 表8，厚度不大于 16 mm 的 Q355B 上屈服强度和抗拉强度是多少？",
        "GB/T 1591-2018", "GB_T_1591_2018/verified/02_mechanical_properties_tensile_and_bending.md", "470~630",
        "依据 GB/T 1591-2018 表7与表8，t<=16 mm 热轧 Q355B 上屈服强度 ReH>=355 MPa、抗拉强度 470~630 MPa [E1]。"),
    ("按 GB/T 1591-2018 表11 和 7.4.2.2，Q355B、Q355C、Q355ND 的夏比低温冲击吸收能量和小尺寸试样怎么规定？",
        "GB/T 1591-2018", "GB_T_1591_2018/verified/03_impact_toughness_surface_and_inspection.md", "75%",
        "依据 GB/T 1591-2018 表11与7.4.2.2，Q355B 为 +20℃ 34 J，Q355ND 为 -20℃ 40 J，公称厚度 >=6 mm 应做冲击试验 [E1]。"),
    ("按 GB 50661-2011 第5.1.5条，承受动荷载且需要疲劳验算的构件横向对接焊缝质量等级怎么选用？",
        "GB 50661-2011", "GB_50661_2011/verified/01_weld_quality_grades_and_designations.md", "受拉时应为一级",
        "依据 GB 50661-2011 第5.1.5条，承受动荷载且需疲劳验算构件的横向对接焊缝受拉应为一级、受压不应低于二级 [E1]。"),
    ("按 GB 50661-2011 第5.3.4条和表5.3.4，斜角角焊缝两面角 30°~60° 时的计算厚度和锐角折减值 z 怎么取？",
        "GB 50661-2011", "GB_50661_2011/verified/02_weld_effective_throat_calculation.md", "fig_5_3_4_skew_fillet_weld.png",
        "依据 GB 50661-2011 第5.3.4条与表5.3.4，两面角 30°<=Ψ<60° 时需减去折减值 z [E1]。"),
    ("按 GB 50661-2011 第5.3.6条和表5.3.6-2，Q355B 矩形管相贯节点焊缝怎么分区以及角焊缝计算厚度取多少？",
        "GB 50661-2011", "GB_50661_2011/verified/03_hollow_section_tube_joint_welds.md", "fig_5_3_6_5_rhs_fillet_details.png",
        "依据 GB 50661-2011 第5.3.6条与表5.3.6-2，Q355B 矩形管相贯节点角焊缝计算厚度取主管壁厚与 1.07 tb 的较小值 [E1]。"),
    ("按 GB 50661-2011 表5.4.2 和 5.4.3，承受动荷载的角焊缝最小焊脚尺寸和搭接接头沿母材棱边最大焊脚是多少？",
        "GB 50661-2011", "GB_50661_2011/verified/04_fillet_size_lap_transition_and_inspection.md", "fig_5_4_3_lap_and_max_fillet.png",
        "依据 GB 50661-2011 表5.4.2与5.4.3，承受动荷载的角焊缝最小焊脚尺寸为 5 mm，板厚 <=6 mm 时沿棱边最大焊脚为 t [E1]。"),
    ("按 GB 50661-2011 第8.2.1条和表8.2.1，一级焊缝和二级焊缝的咬边、未焊满和表面气孔外观质量限值是多少？",
        "GB 50661-2011", "GB_50661_2011/verified/04_fillet_size_lap_transition_and_inspection.md", "0.05t",
        "依据 GB 50661-2011 表8.2.1，一级焊缝不允许咬边、未焊满和表面气孔；二级焊缝咬边深度不大于 0.05t 且不大于 0.5 mm [E1]。")
};

foreach (var check in newStandardChecks)
{
    llm.KnowledgeAnswer = check.MockAnswer;
    var checkReply = await SendAsync(vm3, check.Query);
    var matchedSource = checkReply.LocalSources.FirstOrDefault(s =>
        s.Source.SourceDocument == check.ExpectedFile &&
        s.Source.Standard == check.ExpectedStandard);
    Require(checkReply.IsLocalKnowledgeReply &&
        checkReply.LocalCitationStatus.Contains("有效引用编号：E1", StringComparison.Ordinal) &&
        matchedSource is not null &&
        matchedSource.SentText.Contains(check.MustContainInEvidence, StringComparison.Ordinal),
        $"New standard KB check failed for '{check.ExpectedFile}': isLocal={checkReply.IsLocalKnowledgeReply}, status={checkReply.LocalCitationStatus}, sources={string.Join(",", checkReply.LocalSources.Select(x => x.Source.SourceDocument))}, reply={checkReply.Text}, sentSnippet={matchedSource?.SentText?[..Math.Min(200, matchedSource.SentText.Length)]}");
}

foreach (var naturalNewKbQuery in new[]
{
    "70×70×5 方管的惯性矩和理论重量是多少？",
    "Q355B 的碳当量上限和低温冲击功要求是多少？",
    "冷弯方管外圆弧半径和壁厚允许偏差怎么规定？",
    "承受动荷载的角焊缝最小焊脚尺寸和二级焊缝咬边限值是多少？",
    "矩形管相贯节点趾部、侧部、跟部焊缝怎么分区？",
    "不等厚板材受拉对接的最大允许坡度和斜角角焊缝折减值怎么规定？"
})
{
    Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
            naturalNewKbQuery, naturalNewKbQuery, false, false, false, false, false, false, [], null),
        "Natural query for GB/T 6728 / GB/T 1591 / GB 50661 did not route to RAG: " + naturalNewKbQuery);
}

foreach (var newFormula in new[]
{
    @"\text{CEV}(\%) = C + \frac{Mn}{6} + \frac{Cr + Mo + V}{5} + \frac{Ni + Cu}{15}",
    @"A = \frac{2t(B + H - 2t) - (4 - \pi)(R^2 - r^2)}{10^2}\;(\text{cm}^2)",
    @"I_x = \frac{1}{10^4}\left[\frac{BH^3}{12} - \frac{(B-2t)(H-2t)^3}{12} - 4(I_z + A_z h_z^2) + 4(I_s + A_s' h_s^2)\right]\;(\text{cm}^4)",
    @"h_e = h_f \cos\frac{\Psi}{2}",
    @"h_e = \left[h_f - \frac{b(\text{或 }b_1, b_2)}{\sin\Psi}\right]\cos\frac{\Psi}{2}"
})
{
    Require(RagFormulaText.TryFormat(newFormula, out var renderedFormula) && !renderedFormula.Contains('\\'),
        $"New standard LaTeX formula failed clean formatting: '{newFormula}' -> '{renderedFormula}'");
}
Console.WriteLine("PASS GB/T 6728-2025, GB/T 1591-2018 & GB 50661-2011 knowledge packs (11 verified rules, disclosure guard, natural routing & formula typography)");

// 3b-3. Exact user figure-lookup query ("我先看一下钢结构焊接规范，这里面的具体的规范图的是什么样子的呢？")
//       must route to RAG, pass DisclosureGuard, retrieve all 9 GB 50661 vector figures, expose DirectReplyFigures
//       (deduplicating inline markdown figures), and discover all 19 embedded figures for the gallery window.
const string exactUserFigureQuery = "我先看一下钢结构焊接规范，这里面的具体的规范图的是什么样子的呢？";
Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
        exactUserFigureQuery, exactUserFigureQuery, false, false, false, false, false, false, [], null),
    "Exact user GB 50661 figure-lookup query did not route to RAG.");
llm.KnowledgeAnswer =
    "以下为 GB 50661-2011《钢结构焊接规范》内置的高清矢量构造规范图 [E1][E2][E3][E4]：\n\n![图 5.2.1 管结构节点形式](GB_50661_2011/assets/fig_5_2_1_tube_joint_types.png)";
var figureLookupReply = await SendAsync(vm3, exactUserFigureQuery);
var retrievedGb50661FigurePaths = figureLookupReply.LocalSources
    .SelectMany(s => s.Figures)
    .Select(f => f.RelativeAssetPath)
    .Distinct(StringComparer.OrdinalIgnoreCase)
    .ToList();
Require(figureLookupReply.IsLocalKnowledgeReply &&
    !figureLookupReply.Text.Contains("现有资料不足", StringComparison.Ordinal) &&
    figureLookupReply.LocalSources.All(s => s.Source.Standard == "GB 50661-2011") &&
    retrievedGb50661FigurePaths.Count == 9 &&
    figureLookupReply.HasDirectReplyFigures &&
    figureLookupReply.DirectReplyFigures.Count == 8 &&
    !figureLookupReply.DirectReplyFigures.Any(f => f.RelativeAssetPath.EndsWith("fig_5_2_1_tube_joint_types.png", StringComparison.OrdinalIgnoreCase)),
    $"GB 50661 figure-lookup query failed: isLocal={figureLookupReply.IsLocalKnowledgeReply}, sources={figureLookupReply.LocalSources.Count}, totalFigs={retrievedGb50661FigurePaths.Count}, directFigs={figureLookupReply.DirectReplyFigures.Count}, reply={figureLookupReply.Text}");

var allGalleryFigures = LocalKnowledgeSearchService.CreateForApplication().DiscoverAllEmbeddedFigures();
var updatedCatalogSummary = LocalKnowledgeSearchService.CreateForApplication().BuildKnowledgeBaseCatalogSummary();
Require(allGalleryFigures.Count == 19 &&
    allGalleryFigures.Count(f => f.StandardLabel == "GB 50661-2011") == 9 &&
    updatedCatalogSummary.Contains("含 9 张高清规范图", StringComparison.Ordinal) &&
    updatedCatalogSummary.Contains("共内置 19 张高清矢量工程图", StringComparison.Ordinal),
    $"Figure gallery discovery or catalog summary incomplete: count={allGalleryFigures.Count}, summary={updatedCatalogSummary}");
Console.WriteLine("PASS standard-figure RAG retrieval (9/9 GB 50661 plates), DirectReplyFigures deduplication, and 19-figure gallery discovery");

// 3c. Formula typography, Markdown table FlowDocument rendering, visible verified clauses, and multi-line formula/table evidence preservation
var engineeringFormulas = new (string Latex, string MustContain, string MustNotContain)[]
{
    (@"\sqrt{\sigma^2 + \sigma_m^2 - \sigma\sigma_m + 3\tau^2} \le [\sigma]", "√(", @"\sqrt"),
    (@"\frac{N}{\varphi A} + \frac{1}{1 - \frac{N}{N_{Ex}}} \cdot \frac{M_x}{W_x} \le [\sigma]", "N_Ex", @"\frac"),
    (@"\left(\frac{\sigma_{x\max}}{[\sigma_{xr}]}\right)^2 + \left(\frac{\tau_{xy\max}}{[\tau_{xyr}]}\right)^2 \le 1.1", "(σₓₘₐₓ / [σₓᵣ])²", @"(("),
    (@"K_P = \sum_{i=1}^{n} \frac{C_i}{C_T} \left[\frac{P_{Qi}}{P_{Q\max}}\right]^3", "∑", @"\sum"),
    (@"\sigma_E = 18.62\left(\frac{100t}{b}\right)^2 \text{ MPa}", "MPa", @"\text"),
    (@"40^\circ \sim 70^\circ,\; f_1 \le \frac{L^\prime}{400}", "40°", @"\circ"),
    (@"\sqrt[3]{K_m}", "∛(Kₘ)", @"\sqrt"),
    (@"\begin{cases} [\sigma_{rt}] = \frac{5}{3-2r}[\sigma_{-1}], & -1 \le r \le 0 \\ [\sigma_{rc}] = \frac{2}{1-r}[\sigma_{-1}], & -1 \le r \le 0 \end{cases}", "\n", @"\begin")
};

foreach (var (latex, mustContain, mustNotContain) in engineeringFormulas)
{
    Require(RagFormulaText.TryFormat(latex, out var formatted) &&
        formatted.Contains(mustContain, StringComparison.Ordinal) &&
        !formatted.Contains(mustNotContain, StringComparison.Ordinal) &&
        !formatted.Contains('\\'),
        $"Formula formatting failed for '{latex}': got '{formatted}'");
}

Exception? staError = null;
var staThread = new Thread(() =>
{
    try
    {
        var sampleEvidence = new[]
        {
            new LocalChatEvidence(
                "E1",
                new LocalKnowledgeHit(1, "结构疲劳强度校核", "verified/04_fatigue_check.md", "5.8, 附录O", "verified-rule-0004", 10.0, "依据测试片段", "疲劳"),
                "依据测试片段")
        };
        const string sampleMarkup = """
            依据 GB/T 3811—2008 第 5.8 节与附录 O，当$\lambda \le 150$且\(\sigma_{\max} \le [\sigma]\)时 [E1]：

            \[\left(\frac{\sigma_{x\max}}{[\sigma_{xr}]}\right)^2 + \left(\frac{\tau_{xy\max}}{[\tau_{xyr}]}\right)^2 \le 1.1\]

            | 载荷组合 | 安全系数 n | 基本许用应力 |
            |---|---:|---|
            | 组合 A | 1.48 | \(\sigma_s / 1.48\) |
            | 组合 B | 1.34 | \(\sigma_s / 1.34\) |

            > 工程提示：焊接接头推荐采用 K2，避免 K4。
            """;

        var doc = RagFormattedText.BuildDocument(sampleMarkup, sampleEvidence, hideSourceReferences: false);
        var tables = doc.Blocks.OfType<Table>().ToArray();
        Require(tables.Length == 1 && tables[0].RowGroups.Count == 2 &&
            tables[0].RowGroups[0].Rows.Count == 1 && tables[0].RowGroups[1].Rows.Count == 2,
            $"Expected 1 rendered FlowDocument Table with 1 header row and 2 body rows, got {tables.Length}.");

        var plainText = new TextRange(doc.ContentStart, doc.ContentEnd).Text;
        Require(plainText.Contains("第 5.8 节", StringComparison.Ordinal) &&
            plainText.Contains("附录 O", StringComparison.Ordinal) &&
            !plainText.Contains("相关章节", StringComparison.Ordinal) &&
            !plainText.Contains("相关条文", StringComparison.Ordinal) &&
            plainText.Contains("λ ≤ 150", StringComparison.Ordinal) &&
            plainText.Contains("σₘₐₓ ≤ [σ]", StringComparison.Ordinal) &&
            plainText.Contains("(σₓₘₐₓ / [σₓᵣ])²", StringComparison.Ordinal) &&
            plainText.Contains("〔依据 1〕", StringComparison.Ordinal) &&
            !plainText.Contains(@"\frac", StringComparison.Ordinal) &&
            !plainText.Contains(@"\left", StringComparison.Ordinal) &&
            !plainText.Contains("|---|", StringComparison.Ordinal),
            "Rendered FlowDocument lost verified clause text, failed Chinese-adjacent/display formula formatting, or left raw table separators: " + plainText);

        // Verify all 19 high-res 240 DPI vector engineering plates across 6 standards + JC-GD-NG render cleanly into BlockUIContainer + BitmapImage
        var expectedVectorPlates = new[]
        {
            "JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png",
            "JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png",
            "GB_T_6728_2025/assets/fig_rhs_section_and_tolerances.png",
            "GB_T_1591_2018/assets/fig_q355_impact_and_cev.png",
            "GB_50017_2017/assets/fig_3_5_1_box_width_thickness.png",
            "GB_50017_2017/assets/fig_7_4_truss_effective_length.png",
            "GB_50017_2017/assets/fig_13_1_rhs_tube_joint_params.png",
            "GB_T_3811_2008/assets/fig_appendix_o_fatigue_k_grades.png",
            "GB_T_3811_2008/assets/fig_6_3_4_wheel_rail_contact.png",
            "GB_T_3811_2008/assets/fig_9_3_4_guardrail_load.png",
            "GB_50661_2011/assets/fig_5_2_1_tube_joint_types.png",
            "GB_50661_2011/assets/fig_5_3_1_full_pen_throat.png",
            "GB_50661_2011/assets/fig_5_3_2_partial_pen_grooves.png",
            "GB_50661_2011/assets/fig_5_3_4_skew_fillet_weld.png",
            "GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png",
            "GB_50661_2011/assets/fig_5_3_6_3_tube_full_pen_grooves.png",
            "GB_50661_2011/assets/fig_5_3_6_5_rhs_fillet_details.png",
            "GB_50661_2011/assets/fig_5_4_3_lap_and_max_fillet.png",
            "GB_50661_2011/assets/fig_5_4_4_thickness_transition.png"
        };
        foreach (var plateRelPath in expectedVectorPlates)
        {
            var plateDoc = RagFormattedText.BuildDocument($"![高清矢量工程图]({plateRelPath})", null, hideSourceReferences: false);
            var uiContainers = plateDoc.Blocks.OfType<BlockUIContainer>().ToArray();
            Require(uiContainers.Length == 1 &&
                uiContainers[0].Child is System.Windows.Controls.Border border &&
                border.Child is System.Windows.Controls.StackPanel stack &&
                stack.Children.OfType<System.Windows.Controls.Image>().FirstOrDefault() is { Source: System.Windows.Media.Imaging.BitmapImage bmp } &&
                bmp.PixelWidth >= 2000 && bmp.PixelHeight >= 1100,
                $"Expected high-res 240 DPI vector plate for '{plateRelPath}', got containers={uiContainers.Length}.");
        }

        // Verify LocalChatEvidence figure-badge metadata
        var figEvidence = new LocalChatEvidence(
            "E1",
            new LocalKnowledgeHit(1, "矩形管相贯节点", "GB_50661_2011/verified/03_hollow_section_tube_joint_welds.md", "5.3.6", "gb_50661_2011-rule-0003", 10.0, "全文", "相贯节点") { Standard = "GB 50661-2011" },
            "说明正文\n\n![图 5.3.6-1 分区](GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png)\n\n![图 5.3.6-5 角焊缝](GB_50661_2011/assets/fig_5_3_6_5_rhs_fillet_details.png)");
        Require(figEvidence.HasFigures && figEvidence.FigureCount == 2 &&
            figEvidence.FigureBadgeText == "含 2 张高清图" &&
            figEvidence.FooterSummary.Contains("含高清矢量附图", StringComparison.Ordinal),
            $"LocalChatEvidence figure badge mismatch: count={figEvidence.FigureCount}, badge={figEvidence.FigureBadgeText}");

        // Verify unsafe or external image paths are strictly rejected (zero BlockUIContainer loaded)
        const string unsafeFigureMarkup = """
            ![traversal](../appsettings.json)
            ![external](https://example.com/evil.png)
            ![missing](GB_50661_2011/assets/does_not_exist.png)
            """;
        var unsafeDoc = RagFormattedText.BuildDocument(unsafeFigureMarkup, null, hideSourceReferences: false);
        Require(!unsafeDoc.Blocks.OfType<BlockUIContainer>().Any(),
            "Unsafe, external, or missing image paths must never render a BlockUIContainer image.");
    }
    catch (Exception ex)
    {
        staError = ex;
    }
});
staThread.SetApartmentState(ApartmentState.STA);
staThread.Start();
staThread.Join();
if (staError is not null) throw new InvalidOperationException("STA FlowDocument check failed.", staError);

// Verify LocalKnowledgeEvidenceSelector retains indented multi-line formulas under bullets AND trailing Markdown tables
var strengthSearch = kbSearch.Search("式 32 局部压应力 复合应力");
var strengthSelected = LocalKnowledgeEvidenceSelector.Select("式 32 局部压应力 复合应力", strengthSearch.Hits, LocalKnowledgeChatService.MaxFragmentCharacters);
var strengthEvidence = strengthSelected.FirstOrDefault(s => s.Source.SourceDocument == "verified/01_main_girder_strength.md");
Require(strengthEvidence is not null &&
    strengthEvidence.Text.Contains("sqrt(σ² + σ_m² - σ·σ_m + 3τ²) ≤ [σ]", StringComparison.Ordinal),
    "Evidence selector dropped indented formula line under bullet in 01_main_girder_strength.md: " + strengthEvidence?.Text);

var thicknessSearch = kbSearch.Search("闭口截面 最小厚度 表 34");
var thicknessSelected = LocalKnowledgeEvidenceSelector.Select("闭口截面 最小厚度 表 34", thicknessSearch.Hits, LocalKnowledgeChatService.MaxFragmentCharacters);
var thicknessEvidence = thicknessSelected.FirstOrDefault(s => s.Source.SourceDocument == "verified/13_structural_detailing_and_minimum_thickness.md");
Require(thicknessEvidence is not null &&
    thicknessEvidence.Text.Contains("| 中等 |", StringComparison.Ordinal) &&
    thicknessEvidence.Text.Contains("**4**", StringComparison.Ordinal),
    "Evidence selector dropped Markdown table in 13_structural_detailing_and_minimum_thickness.md: " + thicknessEvidence?.Text);

Console.WriteLine("PASS formula typography, Markdown Table rendering, visible verified clauses, and multi-line formula/table evidence selection");

// 4. True dynamic extensibility: drop a brand-new folder + Markdown doc at runtime -> auto-discovered & indexed without code changes!
var dynamicPackDir = Path.Combine(AppContext.BaseDirectory, "KnowledgeBase", "Dynamic_Test_Pack");
try
{
    Directory.CreateDirectory(dynamicPackDir);
    File.WriteAllText(
        Path.Combine(dynamicPackDir, "custom_boundary_note.md"),
        """
        # 自定义企业检查车焊缝探伤补充边界

        Source: Q/SL-2026
        Topic: 企业检查车焊缝探伤补充边界
        Clause: 4.2

        ## 适用范围

        本补充资料规定企业内部特有超长悬臂检查车关键折线法兰焊缝采用 100% 超声波探伤与磁粉复检。
        """,
        Encoding.UTF8);

    var dynamicSearch = kbSearch.Search("Q/SL-2026 超长悬臂检查车 折线法兰 磁粉复检");
    Require(!dynamicSearch.HasError &&
        dynamicSearch.Hits.Any(h => h.SourceDocument == "Dynamic_Test_Pack/custom_boundary_note.md" &&
                                    h.Standard == "Q/SL-2026"),
        "Dynamically dropped Markdown pack was not auto-discovered and indexed at runtime.");
}
finally
{
    if (Directory.Exists(dynamicPackDir))
    {
        Directory.Delete(dynamicPackDir, recursive: true);
    }
}

var postCleanupSearch = kbSearch.Search("Q/SL-2026 磁粉复检");
Require(!postCleanupSearch.HasError &&
    !postCleanupSearch.Hits.Any(h => h.SourceDocument == "Dynamic_Test_Pack/custom_boundary_note.md"),
    "Removed dynamic pack still lingered in stale RAG index.");
Console.WriteLine("PASS extensible multi-standard knowledge base (GB/T 3811 + JT/T 1430 + GB 50017 + live dynamic drop-in auto-indexing)");

// =========================================================================
// Phase 2 Checks: Model-Anchored Multi-Standard Design Boundary Integration
// 1) Externalized Config/design-boundary-profile.json loading
// 2) Deterministic model-anchored three-standard section evaluation
// 3) Updated RAG routing triggers (without standard code) & model-anchored design routing
// 4) Main design advisor live-model + candidate + wall-only three-standard guidance
// 5) Pre-confirmation CAD edit boundary advisories (non-blocking & disclosure-safe)
// =========================================================================
var boundaryProfilePath = DesignBoundaryProfileLoader.ResolveProfilePath();
Require(!string.IsNullOrWhiteSpace(boundaryProfilePath) && File.Exists(boundaryProfilePath),
    "Externalized Config/design-boundary-profile.json was not copied/resolved.");
var loadedProfile = DesignBoundaryProfileLoader.Load();
Require(loadedProfile.Vehicle.CantileverLengthMm == 7350m &&
    loadedProfile.Vehicle.MaterialGrade == "Q355B" &&
    loadedProfile.GbT3811.ClosedSectionMinWallModerateMm == 4.0m &&
    loadedProfile.JtT1430.SteelCantileverDeflectionDivisor == 400 &&
    loadedProfile.Gb50017.AxialCompressionLocalStabilityFactor == 40.0m,
    "Loaded design-boundary-profile.json values mismatch.");

var baseEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    70m, 70m, 5m, DesignBoundaryMemberRole.UpperChord,
    MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆"), loadedProfile);
Require(!baseEval.HasBoundaryWarning &&
    baseEval.SectionWidthThicknessClass == "S1 级" &&
    baseEval.NetFlatWidthThicknessRatio == 12.0m &&
    baseEval.OuterWidthThicknessRatio == 14.0m &&
    baseEval.CorrosionWallRisk == DesignBoundaryRiskLevel.Ok,
    "Baseline 70x70x5 UpperChord boundary evaluation mismatch.");

var thinLowerEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    60m, 60m, 3m, DesignBoundaryMemberRole.LowerChord,
    MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆"), loadedProfile);
Require(thinLowerEval.HasBoundaryWarning &&
    thinLowerEval.CorrosionWallRisk == DesignBoundaryRiskLevel.Warning &&
    thinLowerEval.CorrosionWallSummary.Contains("表34", StringComparison.Ordinal) &&
    thinLowerEval.ModelLinkageSummary.Contains("13.2.1", StringComparison.Ordinal) &&
    thinLowerEval.SimulationChecklistSummary.Contains("150", StringComparison.Ordinal) &&
    thinLowerEval.SimulationChecklistSummary.Contains("18.4 mm", StringComparison.Ordinal),
    "60x60x3 LowerChord boundary evaluation missed table-34 corrosion warning or lower-chord compression checklist.");

var slenderEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    120m, 120m, 3m, DesignBoundaryMemberRole.LowerChord,
    MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆"), loadedProfile);
Require(slenderEval.HasBoundaryWarning &&
    slenderEval.ExceedsAxialLocalBucklingLimit &&
    slenderEval.ExceedsTubeJointOuterRatioLimit &&
    slenderEval.SectionWidthThicknessClass.Contains("S5", StringComparison.Ordinal),
    "120x120x3 slender box section must flag GB 50017 local buckling & tube-joint outer ratio warnings.");

var wallOnlyEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
    70m, 70m, 4m, DesignBoundaryMemberRole.LowerChord,
    MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆"), loadedProfile);
Require(!wallOnlyEval.HasBoundaryWarning &&
    wallOnlyEval.ModelLinkageSummary.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    wallOnlyEval.CorrosionWallRisk == DesignBoundaryRiskLevel.Ok,
    "70x70x4 wall-only adjustment should preserve outer geometry and meet Table 34 moderate corrosion >= 4 mm.");

// New RAG trigger keywords without explicit standard codes must route to RAG
foreach (var pureNormQuery in new[]
{
    "车轮允许轮压怎么算？",
    "闭口方管最小壁厚是多少？",
    "静载试验和动载试验载荷系数怎么取？",
    "钢材抗脆断质量组别怎么选？"
})
{
    Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
            pureNormQuery, pureNormQuery, false, false, false, false, false, false, [], null),
        "Updated strong normative query did not route to RAG: " + pureNormQuery);
}

// Model-anchored design evaluations stay on main design advisor even when mentioning stiffness/deflection/wall thickness
foreach (var modelEvalQuery in new[]
{
    "把上弦杆改成 80x80x4，刚度和挠度怎么样？",
    "下弦杆壁厚减到 3 mm 行不行？",
    "我这台车的上弦杆最小壁厚改成 3 合适吗？"
})
{
    Require(!ChatTurnRouter.ShouldRouteToKnowledgeChat(
            modelEvalQuery, modelEvalQuery, false, false, false, false, false, false, [], null),
        "Model-anchored design evaluation was mistakenly diverted to RAG away from live model context: " + modelEvalQuery);
}

// Explicit standard compliance queries MUST still route to RAG
Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
        "按 GB/T 3811-2008，上弦杆截面改成 60×60 是否符合要求？",
        "按GB/T3811-2008上弦杆截面改成60×60是否符合要求",
        false, false, false, false, false, false, [], null),
    "Explicit standard compliance question stopped routing to RAG.");

// End-to-end main design advisor checks (using vm where upper chord is already modified to 60x60x5!)
await SendAsync(vm, "把上弦杆改成 80x80x4，刚度和挠度怎么样？");
var modelBoundSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(llm.LastOptions?.ReplyOnlyMode == true &&
    modelBoundSummary.Contains("当前上弦杆（60×60×5 mm", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("80×80×4", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("1270 mm", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("表34", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("表3.5.1", StringComparison.Ordinal) &&
    modelBoundSummary.Contains("18.4 mm", StringComparison.Ordinal) &&
    !modelBoundSummary.Contains("减重 -6.5%", StringComparison.Ordinal),
    "Model-anchored design advisor missed live model dimensions or concrete three-standard boundaries: " + modelBoundSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, modelBoundSummary });

await SendAsync(vm, "下弦杆壁厚减到 3 mm 行不行？");
var wallConsultSummary = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
Require(llm.LastOptions?.ReplyOnlyMode == true &&
    wallConsultSummary.Contains("70×70×3", StringComparison.Ordinal) &&
    wallConsultSummary.Contains("低于 GB/T 3811-2008 表34", StringComparison.Ordinal) &&
    wallConsultSummary.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    wallConsultSummary.Contains("受压长细比 ≤150", StringComparison.Ordinal),
    "Standalone wall-thickness consultation did not anchor to active model lower chord (70x70) and Table 34 warning: " + wallConsultSummary);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, wallConsultSummary });

// End-to-end CAD pre-confirmation boundary advisory checks (non-blocking & disclosure-safe)
var cadUpdatesBeforePhase2 = cad.Updates.Count;
var thinUpperPending = await SendAsync(vm, "把上弦杆改成 60x60x3");
Require(thinUpperPending.Text.Contains("待确认修改", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("含规范风险提示", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("表34", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("1290 mm", StringComparison.Ordinal) &&
    thinUpperPending.Text.Contains("18.4 mm", StringComparison.Ordinal) &&
    cad.Updates.Count == cadUpdatesBeforePhase2 &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Pre-confirmation CAD edit did not surface model-anchored three-standard advisory or blocked confirmation: " + thinUpperPending.Text);
rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, thinUpperPending.Text });
await SendAsync(vm, "取消");

var widerUpperPending = await SendAsync(vm, "把上弦杆改成 80x80x3");
Require(widerUpperPending.Text.Contains("待确认修改", StringComparison.Ordinal) &&
    widerUpperPending.Text.Contains("自动补偿至 1270 mm", StringComparison.Ordinal) &&
    widerUpperPending.Text.Contains("1260 / 1190 mm", StringComparison.Ordinal) &&
    widerUpperPending.Text.Contains("表34", StringComparison.Ordinal) &&
    cad.Updates.Count == cadUpdatesBeforePhase2 &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Outer-width changing CAD pre-confirmation did not surface linked red-tube compensation + walkway clearance: " + widerUpperPending.Text);
await SendAsync(vm, "取消");

var thinLowerWallPending = await SendAsync(vm, "把下弦杆壁厚改成 3");
Require(thinLowerWallPending.Text.Contains("待确认修改", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("70×70×3 mm", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("仅调整壁厚", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("表34", StringComparison.Ordinal) &&
    thinLowerWallPending.Text.Contains("受压长细比 ≤150", StringComparison.Ordinal) &&
    cad.Updates.Count == cadUpdatesBeforePhase2 &&
    vm.ConfirmBusinessCommand.CanExecute(null),
    "Wall-only CAD pre-confirmation advisory did not combine active lower chord 70x70 with Table 34 & compression checklist: " + thinLowerWallPending.Text);
await SendAsync(vm, "取消");

Console.WriteLine("PASS Phase 2 model-anchored three-standard design boundaries, updated RAG triggers, and CAD pre-confirmation advisories");

// =========================================================================
// Plan A Checks: Live Workbench Welcome Dashboard, 2x2 Scenario Cards & Chief-Engineer Greeting
// =========================================================================
await vm3.CreateProjectCommand.ExecuteAsync();
Require(vm3.ShowWelcomeDashboard && !vm3.ShowChatMessageStream,
    "Fresh V0 project must show the live workbench welcome dashboard before the user's first message.");
var dashV0 = vm3.WelcomeDashboard;
Require(dashV0.ModelCodeBadge.Contains("不可伸缩单层桥梁检查车", StringComparison.Ordinal) &&
    dashV0.VehicleSubtitle.Contains("JC-GD-NG", StringComparison.Ordinal) &&
    dashV0.VehicleSubtitle.Contains("梁底固定轨道", StringComparison.Ordinal) &&
    dashV0.UpperChord.SpecText == "70×70×5 mm" &&
    dashV0.LowerChord.SpecText == "70×70×5 mm" &&
    !dashV0.UpperChord.HasWarning &&
    dashV0.RedlineItems.Any(r => r.Contains("18.4 mm", StringComparison.Ordinal)) &&
    dashV0.KbStatusText == "6 本规范已挂载（43 项）" &&
    dashV0.ScenarioCards.Count == 4 &&
    vm3.PreviewVehicleLinkageDiagramCommand.CanExecute(null) &&
    vm3.PreviewVehicleDeflectionDiagramCommand.CanExecute(null),
    "V0 welcome dashboard snapshot missing clear vehicle name / standard mapping / live metrics.");

// Verify every scenario card routes to its intended pipeline
var cardConsult = dashV0.ScenarioCards[0];
var cardRag = dashV0.ScenarioCards[2];
Require(!ChatTurnRouter.ShouldRouteToKnowledgeChat(
        cardConsult.Prompt, cardConsult.Prompt, false, false, false, false, false, false, [], null),
    "Scenario Card 1 (model+standard consultation) was mistakenly diverted to RAG: " + cardConsult.Prompt);
Require(ChatTurnRouter.ShouldRouteToKnowledgeChat(
        cardRag.Prompt, cardRag.Prompt, false, false, false, false, false, false, [], null),
    "Scenario Card 3 (cross-standard formula lookup) did not route to RAG: " + cardRag.Prompt);

// Verify welcome anchor message is hidden as a fake AI bubble (IsSystemWelcomeAnchor == true)
Require(vm3.ChatMessages[0].IsSystemWelcomeAnchor &&
    !vm3.ChatMessages[0].Text.Contains("您好，我是桥梁检查车智能设计助手", StringComparison.Ordinal) &&
    vm3.ChatMessages[0].Text.Contains("不可伸缩单层桥梁检查车", StringComparison.Ordinal) &&
    vm3.ChatMessages[0].Text.Contains("JC-GD-NG", StringComparison.Ordinal),
    "Welcome anchor message missing IsSystemWelcomeAnchor flag or clear vehicle naming: " + vm3.ChatMessages[0].Text);

// Clicking/sending Scenario Card 1 on fresh V0 switches to chat stream + compact context bar + collapsible briefing
await SendAsync(vm3, cardConsult.Prompt);
Require(!vm3.ShowWelcomeDashboard && vm3.ShowChatMessageStream &&
    vm3.ShowCompactChatContextBar && !vm3.ShowExpandedInlineBriefing &&
    vm3.CompactChatContextText.Contains("不可伸缩单层桥梁检查车", StringComparison.Ordinal) &&
    vm3.CompactChatContextText.Contains("上/下弦 70×70×5 mm", StringComparison.Ordinal) &&
    !vm3.CompactChatContextText.Contains("本规范已挂载", StringComparison.Ordinal) &&
    vm3.CompactChatContextTooltip.Contains("本规范已挂载", StringComparison.Ordinal) &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("表34", StringComparison.Ordinal) ?? false) &&
    (llm.LastOptions?.RuntimeContextSummary?.Contains("JT/T 1430-2022", StringComparison.Ordinal) ?? false) &&
    dashV0.ScenarioCards[1].Tag == "SolidWorks 建模与材质" &&
    dashV0.ScenarioCards[3].Tag == "ANSYS 四维仿真",
    "Scenario Card 1 did not switch cleanly to chat stream, Plan 1A compact bar, or 4-domain card layout.");

vm3.ToggleChatBriefingCommand.Execute(null);
Require(vm3.ShowExpandedInlineBriefing && vm3.BriefingToggleButtonText.Contains("收起", StringComparison.Ordinal),
    "ToggleChatBriefingCommand did not expand inline briefing card.");
// Clicking a scenario card inside the expanded inline briefing must auto-collapse the briefing & execute
await vm3.SendQuickPromptCommand.ExecuteAsync(dashV0.ScenarioCards[0].Prompt);
Require(!vm3.ShowExpandedInlineBriefing && vm3.BriefingToggleButtonText.Contains("展开", StringComparison.Ordinal),
    "SendQuickPromptCommand from expanded inline briefing did not auto-collapse briefing.");

// On iterated V1 project (vm1), creating a fresh follow-up conversation displays V1 live snapshot + follow-up banner
await vm1.CreateNewConversationCommand.ExecuteAsync();
Require(vm1.ShowWelcomeDashboard &&
    vm1.WelcomeDashboard.VersionTag == "V1" &&
    vm1.WelcomeDashboard.HasFollowUpNote &&
    vm1.WelcomeDashboard.UpperChord.SpecText == "60×60×5 mm" &&
    vm1.WelcomeDashboard.UpperChord.Line1.Contains("1290 mm", StringComparison.Ordinal),
    "Iterated V1 follow-up conversation welcome dashboard did not reflect 60x60x5 and 1290 mm linked red tube.");

// Sending first message in that conversation switches cleanly from Welcome Dashboard to Chat Stream
// and uses Plan 1A asymmetric chord compact bar + Plan 2A Greeting intent options & fallback
await SendAsync(vm1, "你好");
var buildGreetingMethod = typeof(MainViewModel).GetMethod("BuildDynamicGreetingReply",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
var dynamicGreeting = (string)buildGreetingMethod.Invoke(vm1, null)!;
var buildPromptMethod = typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt",
    BindingFlags.Static | BindingFlags.NonPublic)!;
var greetingPrompt = (string)buildPromptMethod.Invoke(null, new object?[]
{
    new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "Greeting", AllowApdlLauncherAction: false)
})!;
Require(!vm1.ShowWelcomeDashboard && vm1.ShowChatMessageStream &&
    vm1.CompactChatContextText.Contains("上 60×60×5 mm / 下 70×70×5 mm", StringComparison.Ordinal) &&
    llm.LastOptions?.ReplyOnlyMode == true &&
    string.Equals(llm.LastOptions?.IntentLabel, "Greeting", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("欢迎使用**桥梁检查车智能设计平台**", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("工程规范与附图查证", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("SolidWorks 参数化改模", StringComparison.Ordinal) &&
    dynamicGreeting.Contains("ANSYS APDL 仿真协同", StringComparison.Ordinal) &&
    greetingPrompt.Contains("工程规范与附图查证", StringComparison.Ordinal) &&
    greetingPrompt.Contains("GB 50661", StringComparison.Ordinal),
    "Welcome dashboard transition, Plan 1A asymmetric chord bar, or Plan 2A greeting welcome/capabilities did not match expected format.");
Console.WriteLine("PASS Plan A live workbench welcome dashboard, Plan 1A compact bar, Plan 2A greeting welcome, and V1 follow-up sync");

// =========================================================================
// SolidWorks 4-State Connection & Attachment Diagnostics Regression Checks
// =========================================================================
var buildModelStatusMethod = typeof(MainViewModel).GetMethod("BuildModelStatusReply",
    BindingFlags.Instance | BindingFlags.NonPublic)!;
try
{
    // 1) Process running but COM unavailable (0x800401E3) -> both LLM runtime context & local status reply must report real COM reason
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.ProcessRunningComUnavailable,
        HasRunningProcess: true,
        RunningProcessCount: 1,
        IsComAttached: false,
        ActiveDocumentPath: string.Empty,
        ActiveDocumentName: string.Empty,
        ActiveDocumentIsAssembly: false,
        HasOpenWorkingAssemblyInSession: false,
        OpenWorkingAssemblyPath: string.Empty,
        ExpectedWorkingFolder: workspaceOptions.WorkingModelFolder,
        LastAttachHResult: unchecked((int)0x800401E3),
        DetailMessage: "检测到本机已有 1 个 SolidWorks 进程正在运行，但当前程序无法附着其 COM 会话（HRESULT=0x800401E3）。");
    await vm3.CreateNewConversationCommand.ExecuteAsync();
    Require(vm3.WelcomeDashboard.SolidWorksStatusText.Contains("COM 待重连", StringComparison.Ordinal),
        "Welcome dashboard badge did not surface COM-unavailable state: " + vm3.WelcomeDashboard.SolidWorksStatusText);
    await SendAsync(vm3, "我现在模型打开了，你看不到吗？");
    var comCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    var comLocal = (string)buildModelStatusMethod.Invoke(vm3, null)!;
    Require(comCtx.Contains("0x800401E3", StringComparison.Ordinal) && comCtx.Contains("COM", StringComparison.Ordinal) &&
        comLocal.Contains("0x800401E3", StringComparison.Ordinal) && comLocal.Contains("COM", StringComparison.Ordinal),
        "Model status under 0x800401E3 did not explain COM attachment failure. Ctx=" + comCtx + " | Local=" + comLocal);

    // 2) Connected to a different document (e.g., user opened initial model or another project)
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.ConnectedDifferentDocument,
        HasRunningProcess: true,
        RunningProcessCount: 1,
        IsComAttached: true,
        ActiveDocumentPath: Path.Combine(workspaceOptions.InitialModelFolder, @"总装配\总装配体.SLDASM"),
        ActiveDocumentName: "总装配体.SLDASM",
        ActiveDocumentIsAssembly: true,
        HasOpenWorkingAssemblyInSession: false,
        OpenWorkingAssemblyPath: string.Empty,
        ExpectedWorkingFolder: workspaceOptions.WorkingModelFolder,
        LastAttachHResult: 0,
        DetailMessage: "已连接到 SolidWorks，当前打开的是「总装配体.SLDASM」，但该文件位于只读初始模型目录。");
    await SendAsync(vm3, "当前模型打开了吗？");
    var wrongDocCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    var wrongDocLocal = (string)buildModelStatusMethod.Invoke(vm3, null)!;
    Require(wrongDocCtx.Contains("不属于当前项目工作副本", StringComparison.Ordinal) &&
        wrongDocLocal.Contains("只读初始模型目录", StringComparison.Ordinal) &&
        wrongDocLocal.Contains("打开当前模型", StringComparison.Ordinal),
        "Model status did not warn about non-working-copy document. Ctx=" + wrongDocCtx + " | Local=" + wrongDocLocal);

    // 3) Connected while user clicked into a sub-part tab, with working assembly still open in session
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.ConnectedDifferentDocument,
        HasRunningProcess: true,
        RunningProcessCount: 1,
        IsComAttached: true,
        ActiveDocumentPath: Path.Combine(workspaceOptions.WorkingModelFolder, @"桁架1\4-方管70×70×5-1603.SLDPRT"),
        ActiveDocumentName: "4-方管70×70×5-1603.SLDPRT",
        ActiveDocumentIsAssembly: false,
        HasOpenWorkingAssemblyInSession: true,
        OpenWorkingAssemblyPath: Path.Combine(workspaceOptions.WorkingModelFolder, @"总装配\总装配体.SLDASM"),
        ExpectedWorkingFolder: workspaceOptions.WorkingModelFolder,
        LastAttachHResult: 0,
        DetailMessage: "已连接到 SolidWorks：当前激活窗口是「4-方管70×70×5-1603.SLDPRT」，本项目工作总装配（总装配体.SLDASM）已在后台打开（执行改模时会自动切回）。");
    await SendAsync(vm3, "模型现在开着吗？");
    var partTabCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    var partTabLocal = (string)buildModelStatusMethod.Invoke(vm3, null)!;
    Require(partTabCtx.Contains("自动切回", StringComparison.Ordinal) &&
        partTabLocal.Contains("自动切回", StringComparison.Ordinal) &&
        partTabLocal.Contains("4-方管70×70×5-1603.SLDPRT", StringComparison.Ordinal),
        "Model status did not detect open background working assembly while viewing part tab. Ctx=" + partTabCtx + " | Local=" + partTabLocal);
}
finally
{
    cad.CustomDiagnostics = null;
}

Console.WriteLine("PASS SolidWorks 4-state COM diagnostics, non-working-copy alerts, and part-tab background assembly detection");

// =========================================================================
// Module A Checks: Per-Conversation Task Isolation, Unified Cancel, Zero Cross-Talk & CAD Exclusive Lock
// =========================================================================
{
    // 1) Pure LLM request in Conv 1 -> create & switch to a brand-new Project 2 while Conv 1 is STILL in flight:
    //    Project 2 must be completely unlocked (IsAssistantBusy == false), StatusMessage must NOT leak into BusyBannerText,
    //    and Conv 1's reply must persist back into Conv 1 with ZERO cross-talk into Project 2!
    var conv1IdBefore = vm3.ActiveProject!.ActiveConversationId;
    var proj1IdBefore = vm3.ActiveProject!.Id;
    var slowLlmTcs = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
    var slowLlmStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    llm.AsyncDesignHandler = async (inputText, ct) =>
    {
        slowLlmStarted.TrySetResult();
        using var reg = ct.Register(() => slowLlmTcs.TrySetCanceled(ct));
        return await slowLlmTcs.Task;
    };

    try
    {
        vm3.UserInput = "请分析我当前模型减重方案";
        var inFlightTask = vm3.PrimaryActionCommand.ExecuteAsync();
        await slowLlmStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));

        Require(vm3.IsCurrentConversationBusy && vm3.IsAssistantBusy &&
            vm3.CanCancelActiveTask && vm3.CancelChatCommand.CanExecute(null) &&
            vm3.CanSwitchProjectOrConversation && vm3.CreateProjectCommand.CanExecute(null) &&
            !vm3.BusyBannerText.Contains("已新建项目", StringComparison.Ordinal),
            "In-flight pure LLM task did not expose cancelable non-CAD-exclusive state properly.");

        // Switch away by creating a brand-new project while Conv 1 is STILL waiting on the LLM!
        await vm3.CreateProjectCommand.ExecuteAsync();
        var proj2Id = vm3.ActiveProject!.Id;
        Require(proj2Id != proj1IdBefore &&
            !vm3.IsCurrentConversationBusy &&
            !vm3.IsAssistantBusy &&
            vm3.SendQuickPromptCommand.CanExecute("test") &&
            vm3.ShowWelcomeDashboard,
            "Brand-new project was falsely frozen/busy by Conv 1's background LLM request! IsAssistantBusy=" + vm3.IsAssistantBusy + " Banner=" + vm3.BusyBannerText);

        vm3.UserInput = "项目2的新问题";
        Require(vm3.PrimaryActionCommand.CanExecute(null),
            "Send button remained disabled in fresh Project 2 while Conv 1 ran in background.");
        vm3.UserInput = string.Empty;

        // Complete Conv 1's background LLM call and verify ZERO pollution of Project 2 + clean persistence in Conv 1
        slowLlmTcs.TrySetResult("""{"reply":"这是归属对话1的后台完成回复_UNIQUE_TAG","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""");
        await inFlightTask.WaitAsync(TimeSpan.FromSeconds(5));

        Require(!vm3.ChatMessages.Any(m => m.Text.Contains("UNIQUE_TAG", StringComparison.Ordinal)),
            "Conv 1 background reply polluted Project 2's active ChatMessages!");

        // Switch back to Project 1 / Conv 1 and verify the background reply was persisted cleanly!
        var proj1Vm = vm3.FilteredProjects.Single(p => p.Id == proj1IdBefore);
        await vm3.SelectProjectCommand.ExecuteAsync(proj1Vm);
        Require(vm3.ActiveProject!.ActiveConversationId == conv1IdBefore &&
            vm3.ChatMessages.Any(m => m.Text.Contains("UNIQUE_TAG", StringComparison.Ordinal)),
            "Conv 1 background reply was lost instead of persisting into Conv 1.");
    }
    finally
    {
        llm.AsyncDesignHandler = null;
    }

    // 2) Unified Cancel ('停止等待') on a slow main LLM request must cancel cleanly without red error dot
    var cancelLlmTcs = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
    var cancelLlmStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    llm.AsyncDesignHandler = async (_, ct) =>
    {
        cancelLlmStarted.TrySetResult();
        using var reg = ct.Register(() => cancelLlmTcs.TrySetCanceled(ct));
        return await cancelLlmTcs.Task;
    };
    try
    {
        vm3.UserInput = "请帮我评估上弦杆方案";
        var cancelableTask = vm3.PrimaryActionCommand.ExecuteAsync();
        await cancelLlmStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Require(vm3.CanCancelActiveTask && vm3.CancelChatCommand.CanExecute(null),
            "Main LLM request did not enable '停止等待' cancel button.");
        await vm3.CancelChatCommand.ExecuteAsync();
        await cancelableTask.WaitAsync(TimeSpan.FromSeconds(5));
        Require(!vm3.IsAssistantBusy && !vm3.IsLlmStatusError &&
            vm3.ChatMessages.Last().Text.Contains("已取消等待", StringComparison.Ordinal),
            "Canceling main LLM request left app busy, flagged false LLM error, or missed cancel notice.");
    }
    finally
    {
        llm.AsyncDesignHandler = null;
    }

    // 3) CAD-exclusive operation ('打开当前模型') MUST lock project switching AND allow immediate cancel via '停止等待'
    var slowCadTcs = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
    var slowCadStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    cad.AsyncOpenHandler = async (_, ct) =>
    {
        slowCadStarted.TrySetResult();
        using var reg = ct.Register(() => slowCadTcs.TrySetCanceled(ct));
        return await slowCadTcs.Task;
    };
    try
    {
        var openTask = vm3.OpenCurrentProjectModelCommand.ExecuteAsync();
        await slowCadStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Require(vm3.IsCadExclusiveOperationRunning && vm3.IsAssistantBusy &&
            !vm3.CanSwitchProjectOrConversation &&
            !vm3.CreateProjectCommand.CanExecute(null) &&
            !vm3.CreateNewConversationCommand.CanExecute(null) &&
            vm3.CanCancelActiveTask && vm3.CancelChatCommand.CanExecute(null),
            "CAD-exclusive open operation did not lock project/conversation switching or enable cancel button.");

        await vm3.CancelChatCommand.ExecuteAsync();
        await openTask.WaitAsync(TimeSpan.FromSeconds(5));
        Require(!vm3.IsCadExclusiveOperationRunning && !vm3.IsAssistantBusy &&
            vm3.CanSwitchProjectOrConversation && vm3.CreateProjectCommand.CanExecute(null),
            "Canceling CAD-exclusive open operation did not release exclusive lock cleanly.");
    }
    finally
    {
        cad.AsyncOpenHandler = null;
    }

    Console.WriteLine("PASS Module A per-conversation task isolation, zero cross-talk persistence, unified cancel, and CAD-exclusive switching lock");

    // =========================================================================
    // 4-Step Runtime Quality Hardening Checks:
    // 1) Strip external OpenAI web-search citation URLs in LlmService & RagFormattedText
    // 2) Pass real SolidWorks open failure reason through CommandDispatcher (no generic license blame)
    // 3) Unified 6-level wind speed wording in BridgeCarDesignKnowledgeService
    // 4) Tail-preserving log path redaction, structured debug JSON mode, and streaming metadata preservation
    // =========================================================================
    var pollutedPlain = "钢结构设计需要同时满足承载力、刚度和稳定要求。([jncc.jinan.gov.cn](https://jncc.jinan.gov.cn/api-gateway/download?fileName=abc.pdf&utm_source=openai)) " +
                        "JT/T 1430 适用于本类公路桥梁悬挂式检查车。([std.samr.gov.cn](https://std.samr.gov.cn/hb/search/stdHBDetailed?id=123&utm_source=openai)) " +
                        "保留公式 \\(b_0/t \\le 32.5\\) 与本地证据 [E1]。";
    var cleanedReplyJson = (string)normalizeMethod.Invoke(productionLlm,
        new object?[] { pollutedPlain, "后续我要做轻量化要做什么？", new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "PureQuestion") })!;
    var cleanedParsed = JsonSerializer.Deserialize<LlmParseResult>(cleanedReplyJson)!;
    Require(!cleanedParsed.Reply.Contains("http", StringComparison.OrdinalIgnoreCase) &&
        !cleanedParsed.Reply.Contains("utm_source", StringComparison.OrdinalIgnoreCase) &&
        !cleanedParsed.Reply.Contains("jncc.jinan.gov.cn", StringComparison.OrdinalIgnoreCase) &&
        !cleanedParsed.Reply.Contains("std.samr.gov.cn", StringComparison.OrdinalIgnoreCase) &&
        cleanedParsed.Reply.Contains("\\(b_0/t \\le 32.5\\)", StringComparison.Ordinal) &&
        cleanedParsed.Reply.Contains("[E1]", StringComparison.Ordinal),
        "External web-search citation URLs were not stripped cleanly or damaged formula/citation. " + cleanedParsed.Reply);

    var pollutedStructuredJson = """{"reply":"建议校核宽厚比。([std.samr.gov.cn](https://std.samr.gov.cn/hb?utm_source=openai))","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
    var cleanedStructured = JsonSerializer.Deserialize<LlmParseResult>((string)normalizeMethod.Invoke(productionLlm,
        new object?[] { pollutedStructuredJson, "分析方案", new LlmChatRequestOptions(ReplyOnlyMode: false) })!)!;
    Require(!cleanedStructured.Reply.Contains("http", StringComparison.OrdinalIgnoreCase) &&
        cleanedStructured.Reply.Contains("建议校核宽厚比。", StringComparison.Ordinal),
        "Structured JSON reply did not strip external web-search URL. " + cleanedStructured.Reply);

    var systemPromptCheck = (string)buildPrompt.Invoke(null, new object?[] { new LlmChatRequestOptions(ReplyOnlyMode: true) })!;
    Require(systemPromptCheck.Contains("严禁联网搜索与外部网页链接", StringComparison.Ordinal),
        "System prompt missing explicit prohibition on external web search / URL citations.");

    // Streaming metadata merge must NOT overwrite valid ResponseId/ResponseModel with empty trailing chunk strings.
    var metaType = typeof(LlmService).GetNestedType("LlmResponseMetadata", BindingFlags.NonPublic)!;
    var emptyMeta = metaType.GetProperty("Empty", BindingFlags.Public | BindingFlags.Static)!.GetValue(null)!;
    var updateMeta = typeof(LlmService).GetMethod("MergeStreamingMetadata", BindingFlags.Static | BindingFlags.NonPublic)!;
    using var firstChunk = JsonDocument.Parse("""{"id":"resp_real_123","object":"chat.completion.chunk","model":"gpt-6.1-sol","choices":[{"delta":{"content":"hi"},"finish_reason":null}]}""");
    using var lastChunk = JsonDocument.Parse("""{"id":"","object":"chat.completion.chunk","model":"","choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":5,"total_tokens":15}}""");
    var m1 = updateMeta.Invoke(null, new[] { emptyMeta, (object)firstChunk.RootElement })!;
    var m2 = updateMeta.Invoke(null, new[] { m1, (object)lastChunk.RootElement })!;
    Require((string?)metaType.GetProperty("ResponseId")!.GetValue(m2) == "resp_real_123" &&
        (string?)metaType.GetProperty("ResponseModel")!.GetValue(m2) == "gpt-6.1-sol" &&
        (string?)metaType.GetProperty("FinishReason")!.GetValue(m2) == "stop",
        "Streaming metadata was overwritten by blank trailing chunk fields.");

    // Wind speed 6-level unification wording check
    var windSummary = BridgeCarDesignKnowledgeService.BuildVehicleBaselineAndRangeSummary();
    Require(windSummary.Contains("6 级风口径", StringComparison.Ordinal) &&
        windSummary.Contains("13.8 m/s 包络校核", StringComparison.Ordinal),
        "Wind speed 6-level unified explanation missing from BridgeCarDesignKnowledgeService.");

    // SanitizeLogText must keep last 3 path segments without drive letter and MUST NOT corrupt normal Chinese prose mentioning .SLDASM
    var sanitizeLogMethod = typeof(MainViewModel).GetMethod("SanitizeLogText", BindingFlags.Instance | BindingFlags.NonPublic)!;
    var sanitizedErrLine = (string)sanitizeLogMethod.Invoke(vm3,
        new object?[] { @"打开 SolidWorks 装配体失败。装配引用既不在工作副本也不在初始模型目录：E:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\项目工作区\proj-20261126-211855-71a0ce\桁架2\桁架2(3-3).SLDASM (0x80131509)" })!;
    Require(!sanitizedErrLine.Contains("E:\\", StringComparison.OrdinalIgnoreCase) &&
        sanitizedErrLine.Contains(@"<redacted-path>\proj-20261126-211855-71a0ce\桁架2\桁架2(3-3).SLDASM", StringComparison.Ordinal) &&
        sanitizedErrLine.Contains("(0x80131509)", StringComparison.Ordinal),
        "SanitizeLogText failed to preserve tail segments or leaked drive letter: " + sanitizedErrLine);
    var sanitizedProseLine = (string)sanitizeLogMethod.Invoke(vm3,
        new object?[] { "SolidWorks 已连接，当前打开的是“总装配体.SLDASM”，工作区也已初始化。" })!;
    Require(!sanitizedProseLine.Contains("<redacted-path>", StringComparison.Ordinal) &&
        sanitizedProseLine.Contains("当前打开的是“总装配体.SLDASM”", StringComparison.Ordinal),
        "SanitizeLogText falsely corrupted plain Chinese prose mentioning .SLDASM: " + sanitizedProseLine);

    // Debug JSON output must expose mode & intentLabel cleanly on pure-question turns
    llm.CustomDesignReply = """{"reply":"评估建议正文。([jncc.jinan.gov.cn](https://jncc.jinan.gov.cn/doc.pdf?utm_source=openai))","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
    try
    {
        await SendAsync(vm3, "请问轻量化应该先关注哪个构件？");
        Require(vm3.JsonOutput.Contains("ReplyOnly", StringComparison.Ordinal) &&
            vm3.JsonOutput.Contains("intentLabel", StringComparison.Ordinal) &&
            !vm3.JsonOutput.Contains("utm_source", StringComparison.OrdinalIgnoreCase),
            "Debug JsonOutput did not expose mode/intentLabel or leaked external citation URL: " + vm3.JsonOutput);
    }
    finally
    {
        llm.CustomDesignReply = null;
    }

    // CommandDispatcher must surface SolidWorksService.GetLastOpenFailureMessage instead of generic license blame
    cad.CustomOpenFailureMessage = "SolidWorks 当前打开了其他目录的同名或关联模型（总装配体.SLDASM），且存在未保存修改。请先保存并关闭旧模型后重试。";
    cad.AsyncOpenHandler = (_, _) => Task.FromResult(false);
    try
    {
        var openFailResult = await dispatcher.ExecuteAsync(
            new LlmParseResult { Actions = ["open_working_model"], Commands = ["open_working_model"] },
            [],
            "打开当前模型",
            _ => { });
        Require(!openFailResult.Succeeded &&
            openFailResult.AssistantMessages.Any(m => m.Contains("其他目录的同名或关联模型", StringComparison.Ordinal)) &&
            !openFailResult.AssistantMessages.Any(m => m.Contains("许可证", StringComparison.Ordinal)),
            "CommandDispatcher swallowed real open failure message or fell back to misleading license blame.");
    }
    finally
    {
        cad.AsyncOpenHandler = null;
        cad.CustomOpenFailureMessage = null;
    }

    Console.WriteLine("PASS 4-step runtime hardening: external URL citation sanitizer, real open-failure passthrough, unified 6-level wind wording, tail-preserving log sanitization, and debug JSON mode");

    // =========================================================================
    // Workspace Slimming, Verified Rebind Cache & Fork-Origin Rebind Checks
    // =========================================================================
    var cacheRoot = Path.Combine(Path.GetTempPath(), "rebind-cache-check-" + Guid.NewGuid().ToString("N")[..8]);
    try
    {
        var cacheInitial = Path.Combine(cacheRoot, "初始模型");
        var cacheWorkA = Path.Combine(cacheRoot, "项目工作区", "proj-a");
        var cacheWorkB = Path.Combine(cacheRoot, "项目工作区", "proj-b");
        Directory.CreateDirectory(Path.Combine(cacheInitial, "总装配"));
        Directory.CreateDirectory(Path.Combine(cacheInitial, "桁架1"));
        Directory.CreateDirectory(Path.Combine(cacheInitial, "初始模型", "桁架1")); // stray nested duplicate
        File.WriteAllText(Path.Combine(cacheInitial, "总装配", "总装配体.SLDASM"), "asm-root-v1");
        File.WriteAllText(Path.Combine(cacheInitial, "桁架1", "part1.SLDPRT"), "part-1-v1");
        File.WriteAllText(Path.Combine(cacheInitial, "初始模型", "桁架1", "duplicate.SLDPRT"), "stray-duplicate");

        var slimMgr = new ModelWorkspaceManager(new SolidWorksWorkspaceOptions
        {
            ModelRootPath = cacheRoot,
            InitialModelFolder = cacheInitial,
            WorkingModelFolder = cacheWorkA,
            AssemblyFileName = @"总装配\总装配体.SLDASM"
        });
        await slimMgr.EnsureWorkspaceInitializedAsync();
        var workAAsm = Path.Combine(cacheWorkA, "总装配", "总装配体.SLDASM");
        var workAPart = Path.Combine(cacheWorkA, "桁架1", "part1.SLDPRT");
        Require(File.Exists(workAAsm) && File.Exists(workAPart) &&
            !Directory.Exists(Path.Combine(cacheWorkA, "初始模型")),
            "ModelWorkspaceManager copied stray nested '初始模型' subfolder into working directory.");

        // Cache must miss before first write, hit after WriteRebindCache, and invalidate on edit or path move
        Require(!CadReferenceBoundary.TryValidateRebindCache(workAAsm, cacheWorkA, cacheInitial, out _),
            "Rebind cache unexpectedly hit before stamp was written.");
        CadReferenceBoundary.WriteRebindCache(workAAsm, cacheWorkA, reboundCount: 1);
        Require(CadReferenceBoundary.TryValidateRebindCache(workAAsm, cacheWorkA, cacheInitial, out var cachedCount) &&
            cachedCount == 1,
            "Rebind cache did not hit immediately after verified write.");

        // Simulate editing the assembly -> cache must invalidate
        File.WriteAllText(workAAsm, "asm-root-v2-modified");
        Require(!CadReferenceBoundary.TryValidateRebindCache(workAAsm, cacheWorkA, cacheInitial, out _),
            "Rebind cache failed to invalidate after assembly content/length changed.");
        CadReferenceBoundary.WriteRebindCache(workAAsm, cacheWorkA, reboundCount: 0);

        // Forked workspace: must reject copied cache stamp, and cleanly rebind references from verified fork source
        Directory.CreateDirectory(Path.Combine(cacheWorkB, "总装配"));
        Directory.CreateDirectory(Path.Combine(cacheWorkB, "桁架1"));
        var workBAsm = Path.Combine(cacheWorkB, "总装配", "总装配体.SLDASM");
        var workBPart = Path.Combine(cacheWorkB, "桁架1", "part1.SLDPRT");
        File.Copy(workAAsm, workBAsm, overwrite: true);
        File.Copy(workAPart, workBPart, overwrite: true);
        File.Copy(Path.Combine(cacheWorkA, ".workspace-rebind-verified.json"), Path.Combine(cacheWorkB, ".workspace-rebind-verified.json"), overwrite: true);
        Require(!CadReferenceBoundary.TryValidateRebindCache(workBAsm, cacheWorkB, cacheInitial, out _),
            "Copied rebind cache stamp from another project directory must NOT validate in forked workspace.");

        CadReferenceBoundary.WriteForkOrigin(cacheWorkB, cacheWorkA);
        var forkDeps = new Dictionary<string, string[]>(StringComparer.OrdinalIgnoreCase)
        {
            [Path.GetFullPath(workBAsm)] = ["part1", Path.GetFullPath(workAPart)]
        };
        var forkRebound = CadReferenceBoundary.RebindWorkingAssembly(
            workBAsm, cacheWorkB, cacheInitial,
            owner => forkDeps[Path.GetFullPath(owner)],
            (owner, oldP, newP) =>
            {
                forkDeps[Path.GetFullPath(owner)] = ["part1", newP];
                return true;
            },
            _ => false,
            _ => { });
        Require(forkRebound == 1 &&
            string.Equals(forkDeps[Path.GetFullPath(workBAsm)][1], Path.GetFullPath(workBPart), StringComparison.OrdinalIgnoreCase),
            "Forked workspace failed to rebind verified source-workspace references into forked folder.");
        CadReferenceBoundary.WriteRebindCache(workBAsm, cacheWorkB, forkRebound);
        Require(!File.Exists(Path.Combine(cacheWorkB, ".workspace-fork-origin.json")) &&
            CadReferenceBoundary.TryValidateRebindCache(workBAsm, cacheWorkB, cacheInitial, out _),
            "Fork origin marker was not cleaned up or new rebind cache failed after fork rebind.");
    }
    finally
    {
        if (Directory.Exists(cacheRoot))
        {
            try { Directory.Delete(cacheRoot, recursive: true); } catch { }
        }
    }

    Console.WriteLine("PASS workspace slimming (skips stray 初始模型), verified rebind cache hit/invalidation, and SHA-256 fork-origin rebinding");

    // =========================================================================
    // Conversation Continuity Checks (Discuss -> Open Model -> Deviated Edit -> Button Confirm -> Versioned Receipt)
    // =========================================================================
    await vm3.CreateProjectCommand.ExecuteAsync();
    llm.CustomDesignReply = """{"reply":"建议首轮方案：上弦杆由当前的70×70×5 mm改为70×70×4 mm；下弦杆保持70×70×5 mm。先输入“打开当前模型”。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
    try
    {
        await SendAsync(vm3, "我想做轻量化设计，先给我一个具体方案");
    }
    finally
    {
        llm.CustomDesignReply = null;
    }

    var openedContinuityReply = await SendAsync(vm3, "打开当前模型");
    Require(openedContinuityReply.Text.Contains("模型已打开", StringComparison.Ordinal) &&
        openedContinuityReply.Text.Contains("70×70×4 mm", StringComparison.Ordinal) &&
        openedContinuityReply.Text.Contains("把上弦杆壁厚改成 4", StringComparison.Ordinal) &&
        !openedContinuityReply.Text.Contains("修改指令示例：", StringComparison.Ordinal) &&
        !openedContinuityReply.Text.Contains("60x60", StringComparison.Ordinal),
        "Open-model reply lost prior 70x70x4 plan context or fell back to rigid 60x60 tutorial template: " + openedContinuityReply.Text);

    // Submitting a different target (60x60) must gently flag the deviation from the discussed 70x70x4 plan
    var deviatedPendingReply = await SendAsync(vm3, "把桁架上弦杆截面改成 60x60");
    Require(deviatedPendingReply.Text.Contains("待确认修改", StringComparison.Ordinal) &&
        deviatedPendingReply.Text.Contains("【方案衔接提醒】", StringComparison.Ordinal) &&
        deviatedPendingReply.Text.Contains("70×70×4 mm", StringComparison.Ordinal) &&
        deviatedPendingReply.Text.Contains("60×60×5 mm", StringComparison.Ordinal),
        "Pending confirmation missed gentle deviation notice from prior discussed plan: " + deviatedPendingReply.Text);

    // Clicking the Confirm button must record a user confirmation bubble AND emit a rich versioned receipt (V1 + 1290 mm)
    await vm3.ConfirmBusinessCommand.ExecuteAsync();
    var continuityMessages = vm3.ChatMessages.TakeLast(2).ToList();
    Require(continuityMessages.Count == 2 &&
        continuityMessages[0].IsUser &&
        continuityMessages[0].Text.Contains("确认执行改模", StringComparison.Ordinal) &&
        !continuityMessages[1].IsUser &&
        continuityMessages[1].Text.Contains("已完成：", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("V1", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("60×60×5 mm", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("1290 mm", StringComparison.Ordinal) &&
        continuityMessages[1].Text.Contains("把上弦杆截面改成 70x70x4", StringComparison.Ordinal),
        "Button confirmation did not leave user bubble or emit rich versioned CAD completion receipt: " +
        string.Join(" || ", continuityMessages.Select(m => $"{(m.IsUser ? "U" : "A")}:{m.Text}")));

    // Also verify IsUnderWorkingModelPath=True is NOT corrupted by WorkingModelPath regex
    var safetyBoolLine = (string)sanitizeLogMethod.Invoke(vm3, new object?[] { "[Safety] IsUnderWorkingModelPath=True" })!;
    Require(safetyBoolLine == "[Safety] IsUnderWorkingModelPath=True",
        "SanitizeLogText corrupted IsUnderWorkingModelPath=True: " + safetyBoolLine);

    Console.WriteLine("PASS conversation continuity across discuss -> open model -> deviation notice -> button confirmation bubble -> versioned CAD receipt");

    // =========================================================================
    // UI Clarity & Multi-Standard Provenance Checks:
    // 1) Status badges distinguish '未打开' vs running (no false green APDL badge when not running)
    // 2) Welcome cards & redlines explicitly include standard codes (no bare '表34'/'表28'/'节点13.1.2')
    // 3) LocalChatEvidence exposes StandardLabel/ClauseLabel/FooterSummary for RagReplyView headers
    // =========================================================================
    cad.CustomDiagnostics = new SolidWorksSessionDiagnostics(
        SolidWorksSessionState.NotRunning, false, 0, false,
        string.Empty, string.Empty, false, false, string.Empty, string.Empty, 0,
        "当前未检测到运行中的 SolidWorks 进程。");
    try
    {
        await vm3.CreateProjectCommand.ExecuteAsync();
        var freshDash = vm3.WelcomeDashboard;
        Require(freshDash.SolidWorksStatusText == "SolidWorks 未打开" && !freshDash.IsSolidWorksOpened,
            "Fresh dashboard should clearly show 'SolidWorks 未打开' when SW is not running: " + freshDash.SolidWorksStatusText);
        Require(!freshDash.IsApdlRunning && freshDash.ApdlStatusText == "ANSYS APDL 未打开",
            "Fresh dashboard should show 'ANSYS APDL 未打开' (not a misleading green ready badge) when APDL is not running: " + freshDash.ApdlStatusText);
        Require(freshDash.UpperChord.StatusBadgeText == "壁厚 / 宽厚比合格" &&
            freshDash.UpperChord.StatusBadgeTooltip.Contains("GB/T 3811-2008 表34", StringComparison.Ordinal) &&
            freshDash.UpperChord.Line1.Contains("JT/T 1430-2022", StringComparison.Ordinal) &&
            freshDash.UpperChord.Line2.Contains("GB 50017-2017", StringComparison.Ordinal) &&
            freshDash.LowerChord.Line1.Contains("GB/T 3811-2008 表28", StringComparison.Ordinal) &&
            freshDash.LowerChord.Line2.Contains("GB 50017-2017 13.1.2", StringComparison.Ordinal),
            "Welcome member cards still contain ambiguous bare table/clause numbers without standard codes.");
        Require(freshDash.RedlineBadges is { Count: 4 } &&
            freshDash.RedlineBadges.All(b =>
                (b.Text.Contains("JT/T 1430", StringComparison.Ordinal) ||
                 b.Text.Contains("GB/T 3811", StringComparison.Ordinal) ||
                 b.Text.Contains("GB 50017", StringComparison.Ordinal) ||
                 b.Text.Contains("GB 50429", StringComparison.Ordinal)) &&
                !b.Text.Contains("表3", StringComparison.Ordinal) &&
                !b.Text.Contains("表22", StringComparison.Ordinal) &&
                !b.Text.Contains("表34", StringComparison.Ordinal) &&
                !b.Text.Contains("40εk", StringComparison.Ordinal) &&
                !string.IsNullOrWhiteSpace(b.Tooltip)),
            "Every redline badge must carry a concise standard code without bare table jargon, with full clause tooltip: " + string.Join(" | ", freshDash.RedlineItems));
    }
    finally
    {
        cad.CustomDiagnostics = null;
    }

    var sampleEvidence = new LocalChatEvidence(
        "E5",
        new LocalKnowledgeHit(1, "钢材与连接许用应力（表22至表27）", "verified/04_allowable_stress.md", "表22~表27", "chunk-5", 10, "原文内容", "许用应力")
        {
            Standard = "GB/T 3811-2008"
        },
        "原文内容");
    Require(sampleEvidence.StandardLabel == "GB/T 3811-2008" &&
        sampleEvidence.ClauseLabel == "条款 表22~表27" &&
        sampleEvidence.Heading.Contains("[GB/T 3811-2008]", StringComparison.Ordinal) &&
        sampleEvidence.FooterSummary.Contains("GB/T 3811-2008", StringComparison.Ordinal),
        "LocalChatEvidence did not expose StandardLabel / ClauseLabel / FooterSummary for evidence headers.");

    Console.WriteLine("PASS UI clarity: truthful unopened SW/APDL badges, explicit standard codes on all dashboard cards/redlines, and standard-prefixed evidence metadata");
}

// =========================================================================
// Comprehensive P0/P1/P2 Upgrades Regression Checks:
//   1. PersistedChatMessage retains LocalSources & DirectReplyFigures across cold restart
//   2. Dual-chord rollback queues BOTH upper & lower chord steps cleanly
//   3. Dynamic KnowledgeFigureGalleryButtonText ("规范图库 (19)")
//   4. 6-standard boundary engine + GB/T 6728-2025 rounded-corner exact math & catalog check
//   5. Illustrated Word (.docx) engineering report package integrity + 3 embedded PNG figures
//   6. AppConfigLoader.SaveSettings atomic JSON persistence
// =========================================================================
{
    // 1. Persistence of RAG LocalSources & DirectReplyFigures across JSON serialization
    var sampleFigureEvidence = new LocalChatEvidence(
        "E1",
        new LocalKnowledgeHit(1, "矩形管相贯节点焊缝", "GB_50661_2011/verified/03_hollow_section_tube_joint_welds.md", "5.3.6", "gb_50661_2011-rule-0003", 10,
            "![图 5.3.6-1 焊缝分区](GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png)", "焊缝分区")
        {
            Standard = "GB 50661-2011"
        },
        "![图 5.3.6-1 焊缝分区](GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png)");
    var runtimeRagMsg = new ChatMessage
    {
        IsUser = false,
        RoleDisplay = "智能设计助手",
        Text = "请参考相贯节点分区 [E1]。",
        IsLocalKnowledgeReply = true,
        LocalSources = [sampleFigureEvidence],
        LocalCitationStatus = "有效引用编号：E1。"
    };
    var persistedJson = JsonSerializer.Serialize(PersistedChatMessage.FromRuntimeChatMessage(runtimeRagMsg));
    var restoredRagMsg = JsonSerializer.Deserialize<PersistedChatMessage>(persistedJson)!.ToRuntimeChatMessage();
    Require(restoredRagMsg.IsLocalKnowledgeReply &&
        restoredRagMsg.LocalSources.Count == 1 &&
        restoredRagMsg.LocalSources[0].StandardLabel == "GB 50661-2011" &&
        restoredRagMsg.HasDirectReplyFigures &&
        restoredRagMsg.DirectReplyFigures.Count == 1 &&
        restoredRagMsg.DirectReplyFigures[0].RelativeAssetPath == "GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png",
        "PersistedChatMessage did not preserve LocalSources or DirectReplyFigures across JSON round-trip.");

    // 2. Dual-chord rollback queues BOTH upper chord & lower chord steps
    var rbStoreRoot = Path.Combine(Path.GetTempPath(), "LlmWpfRollbackTest_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(rbStoreRoot);
    try
    {
        var rbStore = new DesignProjectStoreService(rbStoreRoot, workspaceOptions);
        var rbVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, null, rbStore);
        var rbProj = rbStore.ActiveProject!;
        var rbV0Checkpoint = rbProj.VersionHistory[0];
        rbProj.UpperChord = new MemberSectionSpecRecord { MemberId = "upper_chord", MemberName = "上弦杆", WidthMm = 60m, HeightMm = 60m, ThicknessMm = 5m, Source = "测试" };
        rbProj.LowerChord = new MemberSectionSpecRecord { MemberId = "lower_chord", MemberName = "下弦杆", WidthMm = 70m, HeightMm = 70m, ThicknessMm = 4m, Source = "测试" };
        await rbVm.RollbackToVersionCommand.ExecuteAsync(rbV0Checkpoint);
        var followUpField = typeof(MainViewModel).GetField("_pendingFollowUpRollbackSteps", BindingFlags.Instance | BindingFlags.NonPublic)!;
        var queuedSteps = (System.Collections.ICollection)followUpField.GetValue(rbVm)!;
        var lastRollbackBubble = rbVm.ChatMessages.Last().Text;
        Require(rbVm.HasPendingCadConfirmation &&
            queuedSteps.Count == 1 &&
            lastRollbackBubble.Contains("随后自动执行：下弦杆 -> 70×70×5", StringComparison.Ordinal),
            $"Dual-chord rollback did not queue both upper and lower chord steps: queued={queuedSteps.Count}, bubble={lastRollbackBubble}");

        // 3. Dynamic KnowledgeFigureGalleryButtonText
        Require(rbVm.WelcomeDashboard.KnowledgeFigureGalleryButtonText == "规范图库 (19)",
            "Dynamic gallery button text mismatch: " + rbVm.WelcomeDashboard.KnowledgeFigureGalleryButtonText);

        // 4. 6-standard boundary engine + GB/T 6728-2025 rounded-corner exact math & catalog check
        var base6728 = GbT6728SectionCatalogService.Evaluate(70m, 70m, 5m);
        Require(base6728.IsStandardCatalogSpec &&
            base6728.RoundedAreaCm2 == 12.356m &&
            base6728.RoundedLineMassKgPerM == 9.700m &&
            Math.Abs(base6728.RoundedIxCm4 - 87.363m) <= 0.05m &&
            base6728.WallToleranceMm == 0.32m &&
            base6728.MinAllowableWallMm == 4.68m,
            $"GB/T 6728-2025 70x70x5 exact rounded properties mismatch: A={base6728.RoundedAreaCm2}, M={base6728.RoundedLineMassKgPerM}, Ix={base6728.RoundedIxCm4}");

        var nonStd6728 = GbT6728SectionCatalogService.Evaluate(65m, 65m, 4.5m);
        Require(!nonStd6728.IsStandardCatalogSpec && nonStd6728.NearestStandardSpecs.Count == 2,
            "Non-standard 65x65x4.5 was not flagged or missing nearest catalog recommendations.");

        var eval6Std = DesignBoundaryEvaluationService.EvaluateMemberSection(65m, 65m, 4.5m, DesignBoundaryMemberRole.UpperChord);
        Require(eval6Std.Highlights.Count == 7 &&
            eval6Std.StandardSectionSummary.Contains("非 GB/T 6728-2025", StringComparison.Ordinal) &&
            eval6Std.WeldingDetailingSummary.Contains("表5.4.2", StringComparison.Ordinal) &&
            eval6Std.WeldingDetailingSummary.Contains("1:2.5", StringComparison.Ordinal) &&
            eval6Std.SteelMaterialSummary.Contains("CEV≤0.45%", StringComparison.Ordinal),
            "6-standard deterministic boundary evaluation missing GB/T 6728, GB 50661, or GB/T 1591 outputs.");

        // 5. Illustrated Word (.docx) engineering report package integrity + 3 embedded PNG figures
        var docxOutDir = Path.Combine(rbStoreRoot, "reports");
        var docxPath = rbStore.ExportProjectWordReport(rbProj.Id, docxOutDir);
        Require(File.Exists(docxPath) && docxPath.EndsWith(".docx", StringComparison.OrdinalIgnoreCase),
            "Word report (.docx) was not created.");
        using (var zip = System.IO.Compression.ZipFile.OpenRead(docxPath))
        {
            var entryNames = zip.Entries.Select(e => e.FullName).ToHashSet(StringComparer.OrdinalIgnoreCase);
            Require(entryNames.Contains("[Content_Types].xml") &&
                entryNames.Contains("_rels/.rels") &&
                entryNames.Contains("word/document.xml") &&
                entryNames.Contains("word/styles.xml") &&
                entryNames.Contains("word/_rels/document.xml.rels") &&
                entryNames.Contains("word/media/figure_1.png") &&
                entryNames.Contains("word/media/figure_2.png") &&
                entryNames.Contains("word/media/figure_3.png"),
                "Generated .docx archive missing required OOXML parts or embedded figures: " + string.Join(", ", entryNames));
            using var docReader = new StreamReader(zip.GetEntry("word/document.xml")!.Open());
            var docXmlText = docReader.ReadToEnd();
            var parsedDoc = System.Xml.Linq.XDocument.Parse(docXmlText);
            Require(parsedDoc.Root is not null &&
                docXmlText.Contains("六大核心工程规范边界核对清单", StringComparison.Ordinal) &&
                docXmlText.Contains("GB/T 6728-2025", StringComparison.Ordinal) &&
                docXmlText.Contains("GB 50661-2011", StringComparison.Ordinal) &&
                docXmlText.Contains("GB/T 1591-2018", StringComparison.Ordinal),
                "Generated word/document.xml missing expected 6-standard report sections.");
        }

        // 6. AppConfigLoader.SaveSettings atomic JSON persistence
        var tempCfgPath = Path.Combine(rbStoreRoot, "appsettings.test.json");
        AppConfigLoader.SaveSettings(new AppSettings
        {
            Llm = new LlmOptions { Mode = "Cloud", Provider = "OpenAI", ApiBaseUrl = "https://example.invalid/v1", ApiKeyEnvName = "OPENAI_API_KEY", Model = "gpt-6.1-sol", TimeoutSeconds = 120 },
            Simulation = new SimulationOptions { LauncherPath = @"C:\ANSYS\launcher.exe", SolverPath = @"C:\ANSYS\ANSYS.exe", StudyFile = @"C:\ANSYS\study.json" },
            SolidWorksWorkspace = new SolidWorksWorkspaceOptions { ModelRootPath = @"C:\Models", InitialModelFolder = @"C:\Models\Init", WorkingModelFolder = @"C:\Models\Work", AssemblyFileName = "asm.SLDASM" }
        }, tempCfgPath);
        var savedCfgJson = File.ReadAllText(tempCfgPath);
        Require(savedCfgJson.Contains("\"Model\": \"gpt-6.1-sol\"", StringComparison.Ordinal) &&
            savedCfgJson.Contains("study.json", StringComparison.Ordinal) &&
            savedCfgJson.Contains("asm.SLDASM", StringComparison.Ordinal),
            "AppConfigLoader.SaveSettings output missing saved fields.");
    }
    finally
    {
        try { Directory.Delete(rbStoreRoot, true); } catch { }
    }

    Console.WriteLine("PASS P0/P1/P2 upgrades: RAG figure persistence, dual-chord rollback, 6-standard GB/T 6728/GB 50661/GB/T 1591 evaluator, illustrated .docx export, and settings save");
}

// =========================================================================
// Cross-Machine & Cross-Version Portability + Privacy Hardening Checks:
//   - Plaintext Config/appsettings.json & editable-truss-members.json contain ZERO private URLs, model names, or E:\ paths
//   - AppConfigLoader resolves compiled-in LLM defaults + auto-detects ANSYS 18.0 (AWP_ROOT180) & SW workspace on this PC
//   - AnsysInstallationDetector supports ANSYS 18.0 (v180) and modern 2021~2025 R1+ (v212/v242/v251)
//   - ApdlBatchRunner.ResolveVersionedBatchWrapper supports both legacy 18.0 and modern 2024 R2 / 2025 R1
//   - WorkspacePathResolver discovers portable bundled <App>\Models\初始模型 on any arbitrary drive/folder
// =========================================================================
{
    var repoConfigDir = Path.GetFullPath(Path.Combine(
        Path.GetDirectoryName(typeof(Program).Assembly.Location) is not null &&
        Directory.Exists(Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "LlmWpfPrototype", "Config")))
            ? Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..", "LlmWpfPrototype", "Config"))
            : @"e:\反力架\反力架\三六重工v2\LlmWpfPrototype\Config"));
    var rawAppSettingsText = File.ReadAllText(Path.Combine(repoConfigDir, "appsettings.json"));
    Require(!rawAppSettingsText.Contains("api.kgnas.top", StringComparison.OrdinalIgnoreCase) &&
        !rawAppSettingsText.Contains("gpt-6.1-sol", StringComparison.OrdinalIgnoreCase) &&
        !rawAppSettingsText.Contains(@"E:\", StringComparison.OrdinalIgnoreCase),
        "Bundled appsettings.json still leaks private URL, model name, or developer E:\\ path.");

    var rawTrussMembersText = File.ReadAllText(Path.Combine(repoConfigDir, "editable-truss-members.json"));
    Require(!rawTrussMembersText.Contains(@"E:\", StringComparison.OrdinalIgnoreCase) &&
        rawTrussMembersText.Contains(@"桁架1\\4-方管70×70×5-1603.SLDPRT", StringComparison.Ordinal),
        "Bundled editable-truss-members.json still contains hardcoded E:\\ paths.");

    var loadedAll = AppConfigLoader.LoadSettings();
    Require((loadedAll.Llm.Mode is "Cloud" or "Mock") &&
        !string.IsNullOrWhiteSpace(loadedAll.Llm.ApiBaseUrl) &&
        !string.IsNullOrWhiteSpace(loadedAll.Llm.Model) &&
        StartupValidator.Validate().IsValid,
        "AppConfigLoader built-in defaults or StartupValidator failed.");

    // On this PC, ANSYS 18.0 (AWP_ROOT180) must be auto-detected automatically even with empty appsettings.json
    if (!string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("AWP_ROOT180")))
    {
        Require(!string.IsNullOrWhiteSpace(loadedAll.Simulation.LauncherPath) &&
            File.Exists(loadedAll.Simulation.LauncherPath) &&
            loadedAll.Simulation.LauncherPath.Contains("v180", StringComparison.OrdinalIgnoreCase),
            "Failed to auto-detect local ANSYS 18.0 via AWP_ROOT180: " + loadedAll.Simulation.LauncherPath);
    }

    // Simulated multi-version ANSYS environment detection (18.0 vs 2021 R2 vs 2024 R2 / 2025 R1)
    var detectEnvMethod = typeof(AnsysInstallationDetector).GetMethod("DetectFromEnvironmentVariables",
        BindingFlags.Static | BindingFlags.NonPublic)!;
    var simEnv = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
    {
        ["AWP_ROOT180"] = @"E:\ANSYS\v180",
        ["AWP_ROOT212"] = @"C:\Program Files\ANSYS Inc\v212",
        ["AWP_ROOT242"] = @"D:\Ansys2024\v242"
    };
    Func<string, bool> fakeExists = p =>
        p.Equals(@"D:\Ansys2024\v242\ANSYS\bin\winx64\launcher.exe", StringComparison.OrdinalIgnoreCase) ||
        p.Equals(@"D:\Ansys2024\v242\ANSYS\bin\winx64\ANSYS242.exe", StringComparison.OrdinalIgnoreCase) ||
        p.Equals(@"E:\ANSYS\v180\ANSYS\bin\winx64\launcher.exe", StringComparison.OrdinalIgnoreCase);
    var detectedMulti = (AnsysInstallationInfo?)detectEnvMethod.Invoke(null, [simEnv, fakeExists]);
    Require(detectedMulti is not null &&
        detectedMulti.VersionTag == "v242" &&
        detectedMulti.LauncherPath.EndsWith(@"v242\ANSYS\bin\winx64\launcher.exe", StringComparison.OrdinalIgnoreCase) &&
        detectedMulti.SolverPath.EndsWith("ANSYS242.exe", StringComparison.OrdinalIgnoreCase),
        "Multi-version ANSYS env detection failed to prefer highest installed version (v242).");

    Require(AnsysInstallationDetector.IsAnsysProcessName("ansys180") &&
        AnsysInstallationDetector.IsAnsysProcessName("ansys242") &&
        AnsysInstallationDetector.IsAnsysProcessName("ansys251") &&
        AnsysInstallationDetector.IsAnsysProcessName("launcher") &&
        AnsysInstallationDetector.IsAnsysProcessName("mapdl") &&
        !AnsysInstallationDetector.IsAnsysProcessName("notepad"),
        "Dynamic ANSYS process-name recognition failed for v180/v242/v251.");

    // Batch wrapper resolution for both ANSYS 18.0 and ANSYS 2024 R2 / 2025 R1
    var wrapperTestDir = Path.Combine(Path.GetTempPath(), "LlmWpfAnsysWrap_" + Guid.NewGuid().ToString("N")[..8]);
    var v242Bin = Path.Combine(wrapperTestDir, "v242", "ANSYS", "bin", "winx64");
    var v180Bin = Path.Combine(wrapperTestDir, "v180", "ANSYS", "bin", "winx64");
    var portableRoot = Path.Combine(wrapperTestDir, "PortableRelease");
    Directory.CreateDirectory(v242Bin);
    Directory.CreateDirectory(v180Bin);
    Directory.CreateDirectory(Path.Combine(portableRoot, "Models", "初始模型", "总装配"));
    try
    {
        File.WriteAllText(Path.Combine(v180Bin, "ANSYS180.exe"), "");
        File.WriteAllText(Path.Combine(v242Bin, "ANSYS242.exe"), "");
        File.WriteAllText(Path.Combine(portableRoot, "Models", "初始模型", "总装配", "总装配体.SLDASM"), "");

        var resolveWrapperMethod = typeof(ApdlBatchRunner).GetMethod("ResolveVersionedBatchWrapper",
            BindingFlags.Static | BindingFlags.NonPublic)!;
        var w180 = (string?)resolveWrapperMethod.Invoke(null, [v180Bin, "Mechanical APDL Release 18.0"]);
        var w242 = (string?)resolveWrapperMethod.Invoke(null, [v242Bin, "2024 R2"]);
        Require(w180 is not null && w180.EndsWith("ANSYS180.exe", StringComparison.OrdinalIgnoreCase) &&
            w242 is not null && w242.EndsWith("ANSYS242.exe", StringComparison.OrdinalIgnoreCase),
            $"ResolveVersionedBatchWrapper failed: w180={w180}, w242={w242}");

        var discoverInitialMethod = typeof(WorkspacePathResolver).GetMethod("DiscoverInitialModelFolder",
            BindingFlags.Static | BindingFlags.NonPublic)!;
        var discoveredPortable = (string?)discoverInitialMethod.Invoke(null, [@"总装配\总装配体.SLDASM", new[] { portableRoot }]);
        Require(!string.IsNullOrWhiteSpace(discoveredPortable) &&
            discoveredPortable.EndsWith(Path.Combine("Models", "初始模型"), StringComparison.OrdinalIgnoreCase),
            "WorkspacePathResolver failed to discover bundled portable Models\\初始模型 folder.");

        // Out-of-tree build output simulation: <SubRoot>\构建输出\AppBin\Debug\net8.0-windows -> sibling <SubRoot>\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型
        var outOfTreeRoot = Path.Combine(wrapperTestDir, "OutOfTreeTest");
        var outOfTreeBin = Path.Combine(outOfTreeRoot, "构建输出", "LlmWpfPrototype_bin", "Debug", "net8.0-windows");
        var siblingInitial = Path.Combine(outOfTreeRoot, "反力架", "三六重工v2", "不伸缩单层检查车", "Solidworks模型", "初始模型", "总装配");
        Directory.CreateDirectory(outOfTreeBin);
        Directory.CreateDirectory(siblingInitial);
        File.WriteAllText(Path.Combine(siblingInitial, "总装配体.SLDASM"), "");
        var discoveredOutOfTree = (string?)discoverInitialMethod.Invoke(null, [@"总装配\总装配体.SLDASM", new[] { outOfTreeBin }]);
        Require(!string.IsNullOrWhiteSpace(discoveredOutOfTree) &&
            discoveredOutOfTree.EndsWith(Path.Combine("Solidworks模型", "初始模型"), StringComparison.OrdinalIgnoreCase),
            "WorkspacePathResolver failed to discover out-of-tree sibling repo 初始模型 folder: " + discoveredOutOfTree);

        // Verify real official build output path on this PC resolves real InitialModelFolder!
        var realOfficialBase = @"E:\反力架\构建输出\LlmWpfPrototype_bin\Debug\net8.0-windows";
        if (Directory.Exists(realOfficialBase))
        {
            var discoveredReal = (string?)discoverInitialMethod.Invoke(null, [@"总装配\总装配体.SLDASM", new[] { realOfficialBase }]);
            Require(!string.IsNullOrWhiteSpace(discoveredReal) &&
                File.Exists(Path.Combine(discoveredReal, @"总装配\总装配体.SLDASM")),
                "WorkspacePathResolver failed to discover real 初始模型 from official build output directory: " + discoveredReal);
        }
    }
    finally
    {
        try { Directory.Delete(wrapperTestDir, true); } catch { }
    }

    Console.WriteLine("PASS cross-machine portability & privacy: zero plaintext leaks, SW 2018-2025+ relative workspace, and ANSYS 18.0-2025+ auto-detection");
}

// =========================================================================
// Multimodal Image Recognition (Method 2 + Max 4 Images) Regression Checks:
//   1. Image preprocessing: oversized >1600px image scaled down cleanly, small crisp PNG stays lossless, path traversal blocked
//   2. Max 4 images limit & zero-typing send enabled when HasPendingImages=true
//   3. OpenAI multimodal payload wire format (content array with text + image_url data URI + detail=high + rule #8 safety prompt)
//   4. Method-2 quick scene preset ("contour") sends UserImages, clears pending queue, renders user bubble thumbnails & persists round-trip
//   5. Image edit safety guard (explicit edit directive vs analysis/negation)
// =========================================================================
{
    var visionTempRoot = Path.Combine(Path.GetTempPath(), "LlmWpfVisionTest_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(visionTempRoot);
    try
    {
        // Create a small crisp PNG (200x80) and an oversized PNG (2400x1200) using WPF imaging
        string CreateSamplePng(string name, int w, int h)
        {
            var stride = w * 3;
            var pixels = new byte[stride * h];
            for (var i = 0; i < pixels.Length; i += 3)
            {
                pixels[i] = 240;
                pixels[i + 1] = 248;
                pixels[i + 2] = 255;
            }
            var bmp = System.Windows.Media.Imaging.BitmapSource.Create(
                w, h, 96, 96, System.Windows.Media.PixelFormats.Bgr24, null, pixels, stride);
            var encoder = new System.Windows.Media.Imaging.PngBitmapEncoder();
            encoder.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(bmp));
            var outPath = Path.Combine(visionTempRoot, name);
            using var fs = File.Create(outPath);
            encoder.Save(fs);
            return outPath;
        }

        var smallPng = CreateSamplePng("small_spec.png", 200, 80);
        var bigPng = CreateSamplePng("big_contour.png", 2400, 1200);
        var badFile = Path.Combine(visionTempRoot, "not_an_image.exe");
        File.WriteAllText(badFile, "fake");

        var attachRoot = Path.Combine(visionTempRoot, "attachments");
        var savedSmall = ChatImageAttachmentService.SaveFromFile(smallPng, "conv-vision-test", attachRoot);
        var savedBig = ChatImageAttachmentService.SaveFromFile(bigPng, "conv-vision-test", attachRoot);
        Require(savedSmall.Width == 200 && savedSmall.Height == 80 && savedSmall.MimeType == "image/png",
            $"Small crisp PNG should stay lossless 200x80: {savedSmall.Width}x{savedSmall.Height} {savedSmall.MimeType}");
        Require(Math.Max(savedBig.Width, savedBig.Height) <= ChatImageAttachmentService.MaxLongEdgePixels && savedBig.Width == 1600 && savedBig.Height == 800,
            $"Oversized 2400x1200 image should scale cleanly to 1600x800: {savedBig.Width}x{savedBig.Height}");
        Require(!ChatImageAttachmentService.IsSupportedImageFile(badFile),
            "Unsupported .exe extension should be rejected.");
        Require(ChatImageAttachmentService.TryResolveSafeAttachmentPath("../outside.png", attachRoot) is null,
            "Path traversal in TryResolveSafeAttachmentPath must be blocked.");

        // 2. Verify OpenAI multimodal payload wire format (content array + data URI + detail=high + rule #8)
        var payloads = ChatImageAttachmentService.LoadPayloadsForLlm([savedSmall, savedBig], attachRoot);
        Require(payloads.Count == 2 && payloads[0].DataUri.StartsWith("data:image/png;base64,", StringComparison.Ordinal),
            "LoadPayloadsForLlm did not generate valid base64 data URIs.");
        var realLlmForPayload = new LlmService(configuredLlmOptions, dictionary);
        var buildPayloadMethod = typeof(LlmService).GetMethod("BuildPayloadJsonForTest", BindingFlags.Instance | BindingFlags.NonPublic | BindingFlags.Public)!;
        var multimodalJson = (string)buildPayloadMethod.Invoke(realLlmForPayload, [
            "请解读这两张云图",
            Array.Empty<ConversationMessage>(),
            new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "MultimodalVisionAnalysis", UserImages: payloads),
            true
        ])!;
        using var payloadDoc = JsonDocument.Parse(multimodalJson);
        var messagesArr = payloadDoc.RootElement.GetProperty("messages");
        var sysContent = messagesArr[0].GetProperty("content").GetString() ?? string.Empty;
        var userContent = messagesArr[messagesArr.GetArrayLength() - 1].GetProperty("content");
        Require(sysContent.Contains("多模态工程识图与改模安全护栏", StringComparison.Ordinal) &&
            sysContent.Contains("附带了 2 张工程图片", StringComparison.Ordinal),
            "System prompt did not inject multimodal engineering vision safety guard.");
        Require(userContent.ValueKind == JsonValueKind.Array && userContent.GetArrayLength() == 3 &&
            userContent[0].GetProperty("type").GetString() == "text" &&
            userContent[1].GetProperty("type").GetString() == "image_url" &&
            userContent[1].GetProperty("image_url").GetProperty("url").GetString()!.StartsWith("data:image/", StringComparison.Ordinal) &&
            userContent[1].GetProperty("image_url").GetProperty("detail").GetString() == "high",
            "Multimodal OpenAI payload user.content structure mismatch.");

        // 3. Verify ViewModel 4-image cap, zero-typing send, Method-2 preset, and PersistedChatMessage round-trip
        var visionLlm = new FakeLlm { CustomDesignReply = "已识别云图最大应力 142.6 MPa，满足 Q355B 许用应力要求。" };
        var visionStoreRoot = Path.Combine(visionTempRoot, "proj-store");
        var visionStore = new DesignProjectStoreService(visionStoreRoot, workspaceOptions);
        var visionVm = new MainViewModel(visionLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, null, visionStore);

        var fiveFiles = new[] { smallPng, bigPng, smallPng, bigPng, smallPng };
        var addedCount = visionVm.TryAddImageFiles(fiveFiles, attachRoot);
        Require(addedCount == 4 &&
            visionVm.PendingImageAttachments.Count == 4 &&
            visionVm.HasPendingImages &&
            !visionVm.CanAddMoreImages &&
            visionVm.PendingImagesCountText == "已选 4/4 张",
            $"Expected 4-image cap enforcement, got added={addedCount}, pending={visionVm.PendingImageAttachments.Count}");
        Require(string.IsNullOrEmpty(visionVm.UserInput) && visionVm.PrimaryActionCommand.CanExecute(null),
            "PrimaryActionCommand should be enabled for zero-typing image-only submission when HasPendingImages=true.");

        // Remove 3 so 1 remains, then trigger Method-2 "解读云图" quick scene capsule!
        while (visionVm.PendingImageAttachments.Count > 1)
        {
            visionVm.RemovePendingImageCommand.Execute(visionVm.PendingImageAttachments[^1]);
        }
        await visionVm.SendImagePresetCommand.ExecuteAsync("contour");
        Require(!visionVm.HasPendingImages &&
            visionLlm.LastOptions is { ReplyOnlyMode: true, UserImages.Count: 1 } &&
            visionVm.ChatMessages.Any(m => m.IsUser && m.HasAttachedImages && m.AttachedImages.Count == 1 && m.Text == "解读云图") &&
            visionVm.ChatMessages.Last().Text.Contains("142.6 MPa", StringComparison.Ordinal),
            "Method-2 preset 'contour' did not send multimodal UserImages, clear pending strip, or render bubble thumbnails.");

        // 4. Verify PersistedChatMessage round-trips AttachedImages cleanly
        var userImgBubble = visionVm.ChatMessages.Last(m => m.IsUser && m.HasAttachedImages);
        var persistedImgJson = JsonSerializer.Serialize(PersistedChatMessage.FromRuntimeChatMessage(userImgBubble));
        var restoredImgBubble = JsonSerializer.Deserialize<PersistedChatMessage>(persistedImgJson)!.ToRuntimeChatMessage();
        Require(restoredImgBubble.HasAttachedImages &&
            restoredImgBubble.AttachedImages.Count == 1 &&
            restoredImgBubble.AttachedImages[0].FileName == userImgBubble.AttachedImages[0].FileName &&
            !Path.IsPathRooted(restoredImgBubble.AttachedImages[0].RelativePath),
            "PersistedChatMessage did not preserve portable AttachedImages across JSON round-trip.");

        // 5. Verify explicit edit directive guard
        var editDirectiveMethod = typeof(MainViewModel).GetMethod("HasExplicitImageEditDirective", BindingFlags.Static | BindingFlags.NonPublic | BindingFlags.Public)!;
        Require((bool)editDirectiveMethod.Invoke(null, ["按图修改上弦杆"])!, "Expected explicit image edit directive to return true.");
        Require(!(bool)editDirectiveMethod.Invoke(null, ["帮我看看这张图，先别改"])!, "Negated image message must not trigger edit mode.");
        Require(!(bool)editDirectiveMethod.Invoke(null, ["这张云图超标了吗？"])!, "Question image message must stay ReplyOnly.");

        // 6. Verify Windows clipboard 32-bit Bgra32 (Alpha=0) bug fix:
        //    (a) SaveFromBitmapSource converts dirty zero-alpha Bgra32 to opaque Bgr24 PNG preserving exact RGB
        //    (b) TryLoadBitmap repairs legacy zero-alpha 32-bit PNGs already on disk into opaque Bgr24
        var dirtyW = 64;
        var dirtyH = 32;
        var dirtyPixels = new byte[dirtyW * dirtyH * 4];
        for (var i = 0; i < dirtyPixels.Length; i += 4)
        {
            dirtyPixels[i] = 200;     // B
            dirtyPixels[i + 1] = 100; // G
            dirtyPixels[i + 2] = 40;  // R
            dirtyPixels[i + 3] = 0;   // Dirty Windows GDI Alpha=0
        }
        var dirtyClipboardBmp = System.Windows.Media.Imaging.BitmapSource.Create(
            dirtyW, dirtyH, 96, 96, System.Windows.Media.PixelFormats.Bgra32, null, dirtyPixels, dirtyW * 4);
        dirtyClipboardBmp.Freeze();

        var savedClipboard = ChatImageAttachmentService.SaveFromBitmapSource(dirtyClipboardBmp, "剪贴板截图", "conv-alpha-test", attachRoot);
        var loadedClipboard = ChatImageAttachmentService.TryLoadBitmap(savedClipboard.RelativePath, 0, attachRoot);
        Require(loadedClipboard is not null && loadedClipboard.Format == System.Windows.Media.PixelFormats.Bgr24,
            "Saved clipboard screenshot must be opaque Bgr24, got: " + (loadedClipboard?.Format.ToString() ?? "null"));
        var verifyBgr = new byte[dirtyW * dirtyH * 3];
        loadedClipboard!.CopyPixels(verifyBgr, dirtyW * 3, 0);
        Require(verifyBgr[0] == 200 && verifyBgr[1] == 100 && verifyBgr[2] == 40,
            $"Clipboard RGB pixels were altered: ({verifyBgr[0]},{verifyBgr[1]},{verifyBgr[2]})");

        var legacyZeroAlphaPath = Path.Combine(visionTempRoot, "legacy_zero_alpha.png");
        var legacyEnc = new System.Windows.Media.Imaging.PngBitmapEncoder();
        legacyEnc.Frames.Add(System.Windows.Media.Imaging.BitmapFrame.Create(dirtyClipboardBmp));
        using (var lfs = File.Create(legacyZeroAlphaPath)) { legacyEnc.Save(lfs); }
        var repairedLegacy = ChatImageAttachmentService.TryLoadBitmap(legacyZeroAlphaPath);
        Require(repairedLegacy is not null && repairedLegacy.Format == System.Windows.Media.PixelFormats.Bgr24,
            "TryLoadBitmap did not repair legacy zero-alpha PNG to opaque Bgr24: " + (repairedLegacy?.Format.ToString() ?? "null"));
        var verifyLegacy = new byte[dirtyW * dirtyH * 3];
        repairedLegacy!.CopyPixels(verifyLegacy, dirtyW * 3, 0);
        Require(verifyLegacy[0] == 200 && verifyLegacy[1] == 100 && verifyLegacy[2] == 40,
            $"Legacy zero-alpha RGB recovery failed: ({verifyLegacy[0]},{verifyLegacy[1]},{verifyLegacy[2]})");
    }
    finally
    {
        try { Directory.Delete(visionTempRoot, true); } catch { }
    }

    Console.WriteLine("PASS multimodal image recognition: preprocessing, 4-image cap, zero-typing send, Method-2 presets, OpenAI image_url payload & persistence");
}

// =========================================================================
// Stage 3 Module A Checks: 6-Perspective Demand-Driven 5-Domain Brain,
// Quantitative Counterfactual Exclusions, Guardrails & Chat Routing
// =========================================================================
{
    var cal = FiveDomainCalibrationProfileLoader.Load();
    Require(cal.Domains.Count == 6 && cal.EfficiencyMatrix.Count >= 10 && cal.CalibratedScenarios.Count >= 7,
        $"5-domain calibration JSON did not load completely: domains={cal.Domains.Count}, eff={cal.EfficiencyMatrix.Count}, scen={cal.CalibratedScenarios.Count}");
    Require(Math.Abs(cal.Baseline.MassTotalKg - 5587.63) < 0.1 && Math.Abs(cal.ModalFrequenciesHz.F1 - 1.280) < 0.01,
        $"Stage 2.5 BC3 baseline calibration mismatch: M={cal.Baseline.MassTotalKg}, F1={cal.ModalFrequenciesHz.F1}");

    // Perspective 1: Lightweighting without part names or millimeters
    var lwPlan = IntelligentDesignPlannerService.GeneratePlan("中腐蚀环境下帮我做个轻量化减重方案，不要影响安全");
    Require(lwPlan.Demand.IsDemandDrivenDesignIntent &&
            lwPlan.Demand.PrimaryPerspective == DesignDemandPerspective.Lightweighting &&
            lwPlan.Demand.CorrosionLevel == CorrosionEnvironmentLevel.Moderate &&
            lwPlan.RecommendedOptions.Any(o => o.ScenarioTag == "S03_OURS_MOD_LW_T4_P35" && o.DeltaMassKg < -750) &&
            lwPlan.RecommendedOptions.Any(o => o.ScenarioTag == "S02_OURS_TIP_G4T4_P35") &&
            lwPlan.CounterfactualExclusions.Any(c => c.QuantitativeEvidence.Contains("-0.276", StringComparison.Ordinal)) &&
            lwPlan.CounterfactualExclusions.Any(c => c.QuantitativeEvidence.Contains("311 MPa", StringComparison.Ordinal)),
        "Lightweighting demand plan did not generate expected 5-domain Pareto options and counterfactual exclusions.");

    // Perspective 2: Stiffness & coastal wind without weight gain
    var stiffPlan = IntelligentDesignPlannerService.GeneratePlan("悬臂端感觉有点软，沿海大风侧摆大，怎么把刚度和抗风提上来，最好别增重");
    Require(stiffPlan.Demand.IsDemandDrivenDesignIntent &&
            stiffPlan.Demand.PrimaryPerspective == DesignDemandPerspective.StiffnessAndWind &&
            stiffPlan.Demand.PreferNoWeightIncrease &&
            stiffPlan.RecommendedOptions[0].ScenarioTag == "S05_OURS_STIFF_LIGHT" &&
            stiffPlan.RecommendedOptions[0].DeltaMassKg < 0 &&
            stiffPlan.CounterfactualExclusions.Any(c => c.QuantitativeEvidence.Contains("+0.022", StringComparison.Ordinal)),
        "Stiffness+wind demand plan did not rank S05 first or cite G3 Ef=+0.022 counterfactual.");

    // Perspective 3: +50% Rated Load Upgrade (1.6t -> 2.4t) & APDL bindings check
    var loadPlan = IntelligentDesignPlannerService.GeneratePlan("我想把额定载重从 1.6 吨提到 2.4 吨，结构怎么配合改最划算");
    Require(loadPlan.Demand.IsDemandDrivenDesignIntent &&
            loadPlan.Demand.PrimaryPerspective == DesignDemandPerspective.StrengthAndLoadUpgrade &&
            Math.Abs(loadPlan.Demand.TargetRatedLiveLoadKg - 2400.0) < 1.0 &&
            loadPlan.RecommendedOptions[0].ScenarioTag == "S07_OURS_LOAD_2400KG_OPT",
        "Load-upgrade 2.4t demand plan did not parse 2400kg or select S07.");
    var loadPrompt = loadPlan.ToPromptBlock();
    Require(loadPrompt.Contains("82.6 MPa", StringComparison.Ordinal) &&
            loadPrompt.Contains("9.94 mm", StringComparison.Ordinal) &&
            loadPrompt.Contains("+221.5 kg", StringComparison.Ordinal) &&
            loadPrompt.Contains("+88.8 kg", StringComparison.Ordinal) &&
            !loadPrompt.Contains("831 MPa", StringComparison.Ordinal),
        "Prompt block numeric formatting regression detected: " + loadPrompt);

    var apdlBindings = loadPlan.RecommendedOptions[0].TargetParameters.ToApdlNumericBindings();
    Require(Math.Abs(apdlBindings["LIVE_MID_N"] - 11767.98) < 0.1 && Math.Abs(apdlBindings["UPPER_B"] - 80.0) < 0.01,
        "S07 APDL numeric bindings mismatch.");

    // Perspective 4: Severe Coastal Corrosion compliance
    var corrPlan = IntelligentDesignPlannerService.GeneratePlan("沿海高湿盐雾强腐蚀环境，这套检查车怎么改才能满足防腐蚀要求");
    Require(corrPlan.Demand.IsDemandDrivenDesignIntent &&
            corrPlan.Demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe &&
            corrPlan.RecommendedOptions[0].ScenarioTag == "S08_OURS_SEVERE_CORR_T6",
        "Severe corrosion demand plan did not enforce t>=6mm S08 scheme.");

    // Perspective 5: Material Synergy + 3.0mm Steel Walkway Plate Hard Guardrail Block
    var platePlan = IntelligentDesignPlannerService.GeneratePlan("走道花纹板减薄到 3mm 行不行？或者换铝花纹板能轻多少？");
    Require(platePlan.Demand.IsDemandDrivenDesignIntent &&
            platePlan.Demand.ProbesThinSteelWalkwayPlate &&
            platePlan.GuardrailAlerts.Any(a => a.Code == "LOCAL_PLATE_BENDING_BLOCK") &&
            platePlan.RecommendedOptions.Any(o => o.ScenarioTag == "S04_OURS_MOD_LW_AL5MM" && o.RequiresMaterialChangeNote),
        "Thin 3.0mm steel walkway plate probe was not blocked or did not offer 5mm Al deck option.");

    // Perspective 6: Diagnosis + G3 Outer Interference Lock + G5 Portal Tier-2 Advisory
    var diagPlan = IntelligentDesignPlannerService.GeneratePlan("帮我做个整车受力体检，哪些部位最冗余？另外腹杆改成 60x60 或者改门架 H150 行不行？");
    Require(diagPlan.Demand.IsDemandDrivenDesignIntent &&
            diagPlan.GuardrailAlerts.Any(a => a.Code == "SW_INTERFERENCE_OUTER_LOCK") &&
            diagPlan.GuardrailAlerts.Any(a => a.Code == "PORTAL_HBEAM_TIER2_ADVISORY"),
        "Diagnosis + G3 outer + G5 portal H150 guardrails were not triggered.");

    // End-to-end MainViewModel routing, privacy & disclosure guard check
    var designBefore = llm.DesignRequests.Count;
    var ragBefore = llm.KnowledgeRequests.Count;
    var cadBefore = cad.MutatingCalls;
    await SendAsync(vm, "我想给这台检查车做轻量化减重，不要影响刚度和安全，怎么改最划算？");
    var brainCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    Require(llm.DesignRequests.Count == designBefore + 1 &&
            llm.KnowledgeRequests.Count == ragBefore &&
            llm.LastOptions?.ReplyOnlyMode == true &&
            cad.MutatingCalls == cadBefore &&
            brainCtx.Contains("阶段2.5实算校准的整车8域需求驱动智能设计推理简报", StringComparison.Ordinal) &&
            brainCtx.Contains("定量反事实排除解释", StringComparison.Ordinal) &&
            !brainCtx.Contains(":\\", StringComparison.Ordinal),
        "Demand-driven lightweighting turn did not stay on unified advisor path or leaked private paths: " + brainCtx);
    rejectLegacy.Invoke(null, new object?[] { llm.DesignRequests.Last().History, brainCtx });

    // Formal standard citation query MUST still route to verified local RAG (zero routing regression!)
    var ragBeforeNorm = llm.KnowledgeRequests.Count;
    await SendAsync(vm, "按 GB/T 3811 静强度安全系数是多少？");
    Require(llm.KnowledgeRequests.Count == ragBeforeNorm + 1,
        "Formal GB/T 3811 standard lookup was misrouted away from local RAG!");

    Console.WriteLine("PASS Stage 3 Module A: 6-perspective 5-domain brain, counterfactual exclusions, local-plate/corrosion/interference guardrails & routing");
}

// =========================================================================
// Stage 3 Module B: Local ANSYS 18.0 5-Domain 4-Loadcase In-Loop Verification
// =========================================================================
{
    // 1. Pinned template existence + exact SHA-256 verification
    var tplPath = FiveDomainApdlVerificationService.ResolveReviewedTemplatePath();
    Require(File.Exists(tplPath), "Reviewed 5-domain APDL template missing: " + tplPath);
    var actualSha = Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(tplPath)));
    Require(string.Equals(actualSha, FiveDomainApdlVerificationService.ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase),
        $"Pinned 5-domain APDL template SHA-256 mismatch: {actualSha}");

    // 2. Intent parser precision & negative/launcher guardrails
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("打开 APDL", null, null, out _),
        "Plain launcher open command must NOT trigger batch verification.");
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("不要跑 ANSYS 仿真", null, null, out _),
        "Negative phrase must NOT trigger batch verification.");
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("APDL 命令流怎么写？", null, null, out _),
        "Tutorial question must NOT trigger batch verification.");
    Require(!FiveDomainApdlVerificationService.TryParseVerificationRequest("按方案 B 修改 SolidWorks 模型", null, null, out _),
        "CAD apply command must NOT trigger batch verification.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("帮我用本地 ANSYS 实算复核方案 B", null, null, out var reqB) &&
            reqB is not null && reqB.ScenarioTag == "S03_OURS_MOD_LW_T4_P35" &&
            reqB.TargetParameters.WebT == 4m && reqB.TargetParameters.PlateMidT == 3.5m,
        "Scheme B APDL verification request failed to parse.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("跑一下方案 E 的四工况仿真校核", null, null, out var reqE) &&
            reqE is not null && reqE.ScenarioTag == "S07_OURS_LOAD_2400KG_OPT" &&
            Math.Abs(reqE.TargetParameters.RatedLiveLoadKg - 2400.0) < 0.1,
        "Scheme E 2400kg APDL verification request failed to parse.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("用 ANSYS 实算一下上弦 80x80x5 下弦 80x80x6 端塔 4mm 走道板 3.0mm", null, null, out var reqCustom) &&
            reqCustom is not null && reqCustom.ScenarioTag == "CUSTOM_5DOMAIN" &&
            reqCustom.TargetParameters.UpperB == 80m && reqCustom.TargetParameters.LowerT == 6m &&
            reqCustom.TargetParameters.TowerT == 4m && reqCustom.TargetParameters.PlateMidT == 3.0m,
        "Custom inline 5-domain APDL verification request failed to parse.");

    // 3. End-to-end MainViewModel in-loop execution with deterministic mock runner
    var simTempRoot = Path.Combine(Path.GetTempPath(), "sanliu-modB-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(simTempRoot);
    var simStore = new DesignProjectStoreService(simTempRoot, workspaceOptions);
    var simVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: simStore);

    ApdlBatchRequest? capturedBatchReq = null;
    simVm.FiveDomainApdlBatchRunnerOverride = (batchReq, _) =>
    {
        capturedBatchReq = batchReq;
        IReadOnlyList<ApdlMetric> fakeMetrics =
        [
            new("mass_total", 4827.43, "kg"), new("mass_steel", 3849.49, "kg"), new("mass_plate", 977.94, "kg"),
            new("mass_g1", 468.78, "kg"), new("mass_g2", 441.51, "kg"), new("mass_g2c", 148.51, "kg"),
            new("mass_g3", 1044.77, "kg"), new("mass_g4", 658.66, "kg"),
            new("lc1_smain", 91.966, "MPa"), new("lc1_uytip", 11.803, "mm"),
            new("lc1_sg1", 71.377, "MPa"), new("lc1_sg2", 77.096, "MPa"), new("lc1_sg2c", 71.952, "MPa"),
            new("lc1_sg3", 91.966, "MPa"), new("lc1_sg4", 22.135, "MPa"),
            new("lc2_smain", 122.297, "MPa"), new("lc2_uytip", 17.269, "mm"), new("lc2_uzmax", 17.384, "mm"),
            new("lc2_sg1", 83.783, "MPa"), new("lc2_sg2", 84.661, "MPa"), new("lc2_sg2c", 85.516, "MPa"),
            new("lc2_sg3", 122.297, "MPa"), new("lc2_sg4", 18.500, "MPa"),
            new("lc3_smain", 97.579, "MPa"), new("lc3_uytip", 12.490, "mm"),
            new("lc4_smain", 103.191, "MPa"), new("lc4_uytip", 13.177, "mm"),
            new("lc5_uytip", 2.801, "mm")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, @"E:\FakeRunDir\case1", 0, fakeMetrics, "ok"));
    };

    var cadCallsBeforeSim = cad.MutatingCalls;
    var simReply = await SendAsync(simVm, "帮我用本地 ANSYS 实算复核方案 B");
    Require(capturedBatchReq is not null && capturedBatchReq.NumericBindings["WEB_T"] == 4.0 && capturedBatchReq.NumericBindings["T_PLATE_MID"] == 3.5,
        "MainViewModel did not dispatch Scheme B bindings to 5-domain APDL runner.");
    Require(simReply.Text.Contains("4827.4 kg", StringComparison.Ordinal) &&
            simReply.Text.Contains("92.0", StringComparison.Ordinal) &&
            simReply.Text.Contains("11.80", StringComparison.Ordinal) &&
            simReply.Text.Contains("17.38 mm", StringComparison.Ordinal) &&
            simReply.Text.Contains("全部通过", StringComparison.Ordinal) &&
            !simReply.Text.Contains(":\\", StringComparison.Ordinal) &&
            cad.MutatingCalls == cadCallsBeforeSim,
        "Module B receipt formatting, compliance verdict, or path privacy check failed: " + simReply.Text);
    Require(simVm.ActiveProject is { FiveDomainSimulations.Count: 1 } && simVm.ActiveProject.Metrics.VerifiedApdlRuns == 1,
        "Module B did not persist FiveDomainSimulationRecord onto ActiveProject.");

    // Non-compliant 3.0mm steel plate run MUST explicitly fail compliance verdict!
    var badPlateReply = await SendAsync(simVm, "用 ANSYS 实算一下上弦 70x70x4 下弦 70x70x4 端塔 4mm 走道板 3.0mm");
    Require(badPlateReply.Text.Contains("[不通过]", StringComparison.Ordinal) &&
            badPlateReply.Text.Contains("3.5 kN", StringComparison.Ordinal) &&
            simVm.ActiveProject is { FiveDomainSimulations.Count: >= 2 } &&
            simVm.ActiveProject.FiveDomainSimulations[^1].CompliancePassed == false,
        "Module B failed to flag 3.0mm steel walkway plate as non-compliant: " + badPlateReply.Text);

    try { Directory.Delete(simTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 3 Module B: hash-pinned 5-domain ANSYS verification, intent parser, receipt formatting, compliance guard & project persistence");
}

// =========================================================================
// Stage 3 Module C: Full-Vehicle 8-Domain (71 Parts / 435 Instances / 88.66%) Zero-Interference SolidWorks Actuator
// =========================================================================
{
    var wlDoc = FiveDomainCadWhitelistLoader.Load();
    var tier1New = wlDoc.Domains.Where(d => d.Tier == "TIER1_ZERO_INTERFERENCE").ToArray();
    Require(tier1New.Length == 7 &&
            tier1New.Sum(d => d.PartCount) == 60 &&
            tier1New.Sum(d => d.InstanceCount) == 396,
        $"Tier-1 8-domain whitelist expected 7 new domains / 60 parts / 396 instances, got {tier1New.Length} / {tier1New.Sum(d => d.PartCount)} / {tier1New.Sum(d => d.InstanceCount)}.");

    // Ensure every Tier-1 fixture file exists in our fake workspace so BuildDimensionUpdateRequestsAsync verifies real working paths!
    foreach (var d in tier1New)
    {
        foreach (var p in d.Parts)
        {
            WriteFixture(p.RelPath);
            var workingCopy = Path.Combine(workspaceOptions.WorkingModelFolder, p.RelPath);
            Directory.CreateDirectory(Path.GetDirectoryName(workingCopy)!);
            if (!File.Exists(workingCopy)) File.WriteAllText(workingCopy, "working fixture");
        }
    }
    foreach (var extraRel in new[]
             {
                 @"桁架1\4-方管70×70×5-1603.SLDPRT", @"桁架2\5-方管70×70×5-6000.SLDPRT",
                 @"桁架1\2-方管70×70×5-379.SLDPRT", @"桁架2\2-方管70×70×5-1202.SLDPRT",
                 @"桁架1\34-方管70×70×5×6575.SLDPRT", @"桁架1\33-方管70×70×5×838.SLDPRT",
                 @"桁架2\10-方管70×70×5-6375.SLDPRT", @"桁架2\1-方管70×70×5-1159.SLDPRT",
                 @"桁架1\10-方管70×70×5×1280.SLDPRT", @"桁架2\20-方管70×70×5-1280.SLDPRT"
             })
    {
        WriteFixture(extraRel);
        var workingCopy = Path.Combine(workspaceOptions.WorkingModelFolder, extraRel);
        Directory.CreateDirectory(Path.GetDirectoryName(workingCopy)!);
        if (!File.Exists(workingCopy)) File.WriteAllText(workingCopy, "working fixture");
    }

    var modCTempRoot = Path.Combine(Path.GetTempPath(), "sanliu-modC-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(modCTempRoot);
    var modCStore = new DesignProjectStoreService(modCTempRoot, workspaceOptions);
    var modCVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: modCStore);

    // 1. Hard Guardrail Blocks (0 CAD calls, 0 pending confirmation)
    var callsBeforeGuards = cad.MutatingCalls;
    var blockPlate = await SendAsync(modCVm, "把走道花纹板厚度改成 3 mm");
    Require(blockPlate.Text.Contains("局部踩踏硬拦截", StringComparison.Ordinal) &&
            blockPlate.Text.Contains("214~311 MPa", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "3mm steel plate was not hard-blocked: " + blockPlate.Text);

    var blockWebOuter = await SendAsync(modCVm, "把主桁架腹杆改成 60x60x5");
    Require(blockWebOuter.Text.Contains("+139 处穿模干涉", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "60x60 web outer change was not hard-blocked: " + blockWebOuter.Text);

    var blockPortal = await SendAsync(modCVm, "把门架 H150 改成 HW175");
    Require(blockPortal.Text.Contains("Tier 2 工艺变更提示域", StringComparison.Ordinal) &&
            blockPortal.Text.Contains("+58~+96", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "G5 Portal H150 auto-mutation was not blocked: " + blockPortal.Text);

    var blockThinTube = await SendAsync(modCVm, "把端部塔架壁厚改成 3 mm");
    Require(blockThinTube.Text.Contains("4.0 mm", StringComparison.Ordinal) &&
            !modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "3mm moderate-corrosion closed tube wall was not blocked: " + blockThinTube.Text);

    // 2. Cancel safety for single-domain Tier-1 edit
    var queuePlate = await SendAsync(modCVm, "把走道花纹板厚度改成 3.5 mm");
    Require(modCVm.HasPendingCadConfirmation && modCVm.CanConfirmBusiness && queuePlate.Text.Contains("待确认整车多域零干涉", StringComparison.Ordinal),
        "3.5mm steel walkway plate did not queue multi-domain confirmation: " + queuePlate.Text);
    await SendAsync(modCVm, "取消修改");
    Require(!modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "Cancel did not clear pending multi-domain CAD plan.");

    // 3. Single-domain G4 End-Tower & Access Ladder confirm & execute (11 parts / 108 instances, 100% closed!)
    var queueTower = await SendAsync(modCVm, "把端部塔架壁厚改成 4 mm");
    Require(modCVm.HasPendingCadConfirmation && cad.MutatingCalls == callsBeforeGuards,
        "G4 end-tower 4mm did not wait for confirmation.");
    var updatesBeforeTower = cad.Updates.Count;
    var towerReceipt = await SendAsync(modCVm, "确认修改");
    Require(cad.Updates.Count == updatesBeforeTower + 1 &&
            cad.Updates[^1].Count == 11 &&
            cad.Updates[^1].All(u => u.Value == "4" && u.DimensionName.Contains("D5@拉伸-薄壁1", StringComparison.Ordinal)) &&
            towerReceipt.Text.Contains("11 个独立零件", StringComparison.Ordinal) &&
            modCVm.ActiveProject is { FiveDomainState.TowerT: 4m },
        "Confirmed G4 end-tower+ladder update did not dispatch exact 11 parts: " + towerReceipt.Text);

    // 4. Full 8-Domain Scheme B (S03) apply -> G1/G2/G2C/G3(24)/G4(11)/G5(H150+stiffeners)/G6(11 incl. 3 bent)/G8(3 flanges)!
    var queueSchemeB = await SendAsync(modCVm, "按方案 B 同步修改 SolidWorks 模型");
    Require(modCVm.HasPendingCadConfirmation && queueSchemeB.Text.Contains("方案B", StringComparison.Ordinal) &&
            queueSchemeB.Text.Contains("跨零件联动 2", StringComparison.Ordinal),
        "Scheme B full 8-domain CAD apply did not queue confirmation with Portal Stiffener Linkage 2.");
    var updatesBeforeB = cad.Updates.Count;
    var schemeBReceipt = await SendAsync(modCVm, "确认修改");
    Require(cad.Updates.Count == updatesBeforeB + 1, "Scheme B did not invoke UpdateDimensionsAsync.");
    var bBatch = cad.Updates[^1];
    Require(bBatch.Any(u => u.PartFilePath.Contains("17-花纹板", StringComparison.Ordinal) && u.DimensionName.Contains("D3@草图1", StringComparison.Ordinal) && u.Value == "3.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("17-花纹板", StringComparison.Ordinal) && u.DimensionName.Contains("D4@草图1", StringComparison.Ordinal) && u.Value == "3.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("16-花纹板4×910×1265", StringComparison.Ordinal) && u.DimensionName.Contains("D1@凸台-拉伸2", StringComparison.Ordinal) && u.Value == "3.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("12-方管50×50×5-6187", StringComparison.Ordinal) && u.Value == "4") &&
            bBatch.Any(u => u.PartFilePath.Contains("32-筋板70×70×5×1530", StringComparison.Ordinal) && u.Value == "4") &&
            bBatch.Any(u => u.PartFilePath.Contains("4-方管70×70×5-1603", StringComparison.Ordinal) && u.DimensionName.Contains("D5@拉伸-薄壁1", StringComparison.Ordinal) && u.Value == "4") &&
            bBatch.Any(u => u.PartFilePath.Contains("7-型钢H150", StringComparison.Ordinal) && u.DimensionName.Contains("D4@草图1", StringComparison.Ordinal) && u.Value == "6") &&
            bBatch.Any(u => u.PartFilePath.Contains("8-板-8×70×130", StringComparison.Ordinal) && u.DimensionName.Contains("D1@草图1", StringComparison.Ordinal) && u.Value == "70.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("8-板-8×70×130", StringComparison.Ordinal) && u.DimensionName.Contains("D2@草图1", StringComparison.Ordinal) && u.Value == "137.5") &&
            bBatch.Any(u => u.PartFilePath.Contains("2-板-8×70×70", StringComparison.Ordinal) && u.Value == "70") &&
            bBatch.Any(u => u.PartFilePath.Contains("22-法兰板20×230×230", StringComparison.Ordinal) && u.Value == "16") &&
            modCVm.ActiveProject is { UpperChord.ThicknessMm: 4m, LowerChord.ThicknessMm: 4m, FiveDomainState: { WebT: 4m, TowerT: 4m, Col70T: 4m, PlateMidT: 3.5m, PortalTf: 6.0m, PortalTw: 8.0m, FlangeT: 16.0m } } &&
            !schemeBReceipt.Text.Contains(":\\", StringComparison.Ordinal),
        $"Scheme B full 8-domain batch incomplete (count={bBatch.Count}): " + schemeBReceipt.Text);

    // 5. Full 8-Domain Scheme D (S05, 80x80x5 chords + portal tf=6.5/tw=8.5) -> verifies BOTH Linkage 1 (1270mm red tubes) AND Linkage 2 (70.25x136.5mm stiffeners)!
    var queueSchemeD = await SendAsync(modCVm, "把方案 D 应用到 SolidWorks 模型");
    Require(modCVm.HasPendingCadConfirmation && queueSchemeD.Text.Contains("1270 mm", StringComparison.Ordinal) &&
            queueSchemeD.Text.Contains("70.25×136.5 mm", StringComparison.Ordinal),
        "Scheme D did not report BOTH 1270mm red-tube linkage and 70.25x136.5mm portal stiffener linkage.");
    var updatesBeforeD = cad.Updates.Count;
    await SendAsync(modCVm, "确认修改");
    Require(cad.Updates.Count == updatesBeforeD + 1 &&
            cad.Updates[^1].Count(u => u.ParameterName == "upper_chord.linked_red_tube_length" && u.Value == "1270") == 2 &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.width" && u.Value == "70.25") &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.height" && u.Value == "136.5") &&
            modCVm.ActiveProject is { UpperChord.WidthMm: 80m, LowerChord.WidthMm: 80m },
        "Scheme D did not dispatch BOTH 1270mm linked red tubes and portal stiffener linkage.");

    try { Directory.Delete(modCTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 3 Module C: Full-vehicle 8-domain zero-interference CAD actuator (60 new / 71 total parts, 435 instances), hard guardrails, double cross-part linkage & transactional confirmation");
}

// =========================================================================
// Stage 3 Module D: Upgraded Illustrated Word Report (6 Figures + 5-Domain Pareto + In-Loop ANSYS) & UI Polish
// =========================================================================
{
    var modDTempRoot = Path.Combine(Path.GetTempPath(), "sanliu-modD-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(modDTempRoot);
    var modDStore = new DesignProjectStoreService(modDTempRoot, workspaceOptions);
    var projD = modDStore.ActiveProject!;
    projD.FiveDomainState = FiveDomainStateRecord.FromParameterTarget(
        new FiveDomainParameterTarget(70, 70, 4, 70, 70, 4, 4, 4, 4, 3.5m, 3.5m), "已确认5域改模(方案B)");
    projD.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
    {
        CaseLabel = "verify_s03_live",
        SchemeLabel = "方案B（中腐蚀 5 域协同零干涉纯钢减重）",
        ScenarioTag = "S03_OURS_MOD_LW_T4_P35",
        ExecutedAt = DateTime.Now,
        ElapsedMs = 10420,
        Succeeded = true,
        Parameters = projD.FiveDomainState.Clone(),
        MassTotalKg = 4827.43,
        DeltaMassKg = -760.20,
        DeltaMassPct = -13.61,
        MassSteelKg = 3849.49,
        MassPlateKg = 977.94,
        Lc1StressMpa = 91.97,
        Lc1EtaPct = 38.34,
        Lc1DeflectionMm = 11.80,
        Lc2StressMpa = 122.30,
        Lc2EtaPct = 46.16,
        Lc2DeflectionMm = 17.27,
        Lc2WindSwayMm = 17.38,
        Lc3StressMpa = 97.58,
        Lc3DeflectionMm = 12.49,
        Lc4StressMpa = 103.19,
        Lc4EtaPct = 35.46,
        Lc4DeflectionMm = 13.18,
        Lc5LiveDeflectionMm = 2.80,
        CompliancePassed = true,
        ComplianceVerdict = "全部通过"
    });
    projD.Metrics.VerifiedApdlRuns = 1;
    modDStore.SaveProject(projD);

    var reportOutDir = Path.Combine(modDTempRoot, "reports");
    var docxD = modDStore.ExportProjectWordReport(projD.Id, reportOutDir);
    var mdD = modDStore.ExportProjectMarkdownReport(projD.Id, reportOutDir);
    Require(File.Exists(docxD) && File.Exists(mdD), "Module D did not export both .docx and .md reports.");

    using (var zip = System.IO.Compression.ZipFile.OpenRead(docxD))
    {
        var entries = zip.Entries.Select(e => e.FullName).ToHashSet(StringComparer.OrdinalIgnoreCase);
        for (var i = 1; i <= 6; i++)
        {
            Require(entries.Contains($"word/media/figure_{i}.png"),
                $"Module D .docx missing embedded figure_{i}.png (entries: {string.Join(", ", entries)}).");
        }

        using var reader = new StreamReader(zip.GetEntry("word/document.xml")!.Open());
        var xml = reader.ReadToEnd();
        var parsedXml = System.Xml.Linq.XDocument.Parse(xml);
        Require(parsedXml.Root is not null &&
                xml.Contains("五域零干涉协同设计与多方案 Pareto 对比矩阵", StringComparison.Ordinal) &&
                xml.Contains("本机 ANSYS 18.0 五域四工况实算复核记录", StringComparison.Ordinal) &&
                xml.Contains("4827.4", StringComparison.Ordinal) &&
                xml.Contains("92.0 MPa", StringComparison.Ordinal) &&
                xml.Contains("11.80 mm", StringComparison.Ordinal) &&
                xml.Contains("图 6", StringComparison.Ordinal) &&
                !xml.Contains(":\\", StringComparison.Ordinal),
            "Module D Word document.xml missing 5-domain Pareto matrix, in-loop ANSYS record, or leaked a drive path.");
    }

    var mdText = File.ReadAllText(mdD);
    Require(mdText.Contains("五域零干涉实时状态与本机 ANSYS 18.0 实算复核记录", StringComparison.Ordinal) &&
            mdText.Contains("4827.4", StringComparison.Ordinal) &&
            mdText.Contains("92.0 MPa", StringComparison.Ordinal),
        "Module D Markdown export missing 5-domain ANSYS verification table.");

    var uiVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: modDStore);
    Require(uiVm.QuickPrompts.Any(p => p.Contains("减重", StringComparison.Ordinal)) &&
            uiVm.QuickPrompts.Any(p => p.Contains("载重", StringComparison.Ordinal)) &&
            uiVm.QuickPrompts.Any(p => p.Contains("ANSYS", StringComparison.Ordinal)) &&
            uiVm.QuickPrompts.All(p => !p.Contains("5 域", StringComparison.Ordinal)) &&
            uiVm.WelcomeDashboard.ScenarioCards[0].Title.Contains("整车", StringComparison.Ordinal) &&
            !uiVm.WelcomeDashboard.ScenarioCards[1].Description.Contains("22 件", StringComparison.Ordinal) &&
            !uiVm.WelcomeDashboard.ScenarioCards[3].Description.Contains("哈希校验", StringComparison.Ordinal),
        "Module D workbench UI QuickPrompts or ScenarioCards still contain developer jargon or missed full-vehicle upgrade.");

    try { Directory.Delete(modDTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 3 Module D: 6-figure illustrated Word calculation book (5-domain Pareto + in-loop ANSYS records), Markdown upgrade & workbench UI polish");
}

// =========================================================================
// Chat UX Polish: Withdraw-to-Edit, One-Click Retry, Natural "A方案" Phrasing & Follow-up Context Persistence
// =========================================================================
{
    // 1. Natural phrasing: "A方案" / "所以你按照A方案来做吧" and "用ANSYS算一下B方案"
    Require(FiveDomainSolidWorksPlanService.TryBuildPlan("所以你按照A方案来做吧", null, null, null, out var planA) &&
            planA is not null && !planA.IsBlockedByGuardrail &&
            planA.ScenarioTag == "S02_OURS_TIP_G4T4_P35" &&
            planA.ModifyG4EndTower && planA.ModifyG6Plates && !planA.ModifyG1Upper,
        "Natural '所以你按照A方案来做吧' did not resolve Scheme A (G4+G6) CAD plan.");

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest("用ANSYS算一下B方案", null, null, out var reqBShort) &&
            reqBShort is not null && reqBShort.ScenarioTag == "S03_OURS_MOD_LW_T4_P35",
        "Natural '用ANSYS算一下B方案' did not resolve Scheme B APDL verification request.");

    // 2. Chat withdraw-to-edit & one-click retry on failed/normal bubbles
    var uxTempRoot = Path.Combine(Path.GetTempPath(), "sanliu-ux-retry-test-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(uxTempRoot);
    var uxStore = new DesignProjectStoreService(uxTempRoot, workspaceOptions);
    var uxVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: uxStore);

    var focusRaised = false;
    uxVm.FocusUserInputRequested += () => focusRaised = true;

    // Simulate a normal turn followed by a failed turn
    await SendAsync(uxVm, "我想给这台检查车做轻量化减重，但中腐蚀环境下不能影响安全");
    var countAfterTurn1 = uxVm.ChatMessages.Count;
    var failUserMsg = new ChatMessage { IsUser = true, RoleDisplay = "您", Text = "所以你按照A方案来做吧" };
    var failAiMsg = new ChatMessage { IsUser = false, RoleDisplay = "AI", Text = "智能理解服务调用失败，请检查网络、API Key 或模型配置。" };
    uxVm.ChatMessages.Add(failUserMsg);
    uxVm.ChatMessages.Add(failAiMsg);
    Require(failAiMsg.IsFailureReply && uxVm.WithdrawMessageCommand.CanExecute(failAiMsg) && uxVm.RetryMessageCommand.CanExecute(failAiMsg),
        "Failed AI bubble was not recognized as IsFailureReply or retry/withdraw commands were disabled.");

    // Withdraw from the failed AI bubble -> removes failed pair, restores exact user text, focuses input box
    uxVm.WithdrawMessageCommand.Execute(failAiMsg);
    Require(uxVm.ChatMessages.Count == countAfterTurn1 &&
            uxVm.UserInput == "所以你按照A方案来做吧" &&
            focusRaised,
        $"WithdrawMessageCommand did not cleanly remove failed turn & restore input (count={uxVm.ChatMessages.Count}, input={uxVm.UserInput}).");

    // Re-add a failed pair and click One-Click Retry -> deletes failed pair (no duplicate user bubble!) and immediately executes Scheme A plan!
    var failUserMsg2 = new ChatMessage { IsUser = true, RoleDisplay = "您", Text = "所以你按照A方案来做吧" };
    var failAiMsg2 = new ChatMessage { IsUser = false, RoleDisplay = "AI", Text = "智能理解结果解析失败，请稍后重试或换一种说法。" };
    uxVm.ChatMessages.Add(failUserMsg2);
    uxVm.ChatMessages.Add(failAiMsg2);
    await uxVm.RetryMessageCommand.ExecuteAsync(failAiMsg2);
    Require(uxVm.ChatMessages.Count(m => m.IsUser && m.Text == "所以你按照A方案来做吧") == 1 &&
            uxVm.ChatMessages.All(m => !m.IsFailureReply) &&
            uxVm.HasPendingCadConfirmation &&
            uxVm.ChatMessages[^1].Text.Contains("方案A", StringComparison.Ordinal),
        "RetryMessageCommand left duplicate/failed bubbles or did not re-execute cleanly.");

    // 3. Verify RuntimeContextSummary truthfully advertises 8-domain zero-interference whitelist & sticky Stage 2.5 calibration on follow-up turns
    uxVm.CancelPendingBusinessCommand.Execute(null);
    await SendAsync(uxVm, "A方案和B方案的主要区别是什么？");
    var followUpCtx = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    Require(followUpCtx.Contains("8 域零干涉扩展白名单", StringComparison.Ordinal) &&
            followUpCtx.Contains("88.66%", StringComparison.Ordinal) &&
            followUpCtx.Contains("阶段2.5实算校准", StringComparison.Ordinal) &&
            followUpCtx.Contains("绝不得否认或撤回已注入的实算数据", StringComparison.Ordinal),
        "Follow-up RuntimeContextSummary missing 8-domain capability or Stage 2.5 calibration grounding!");

    try { Directory.Delete(uxTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Chat UX Polish: withdraw-to-edit, one-click retry, natural A方案 phrasing & sticky Stage 2.5 follow-up grounding");
}

// =========================================================================
// Transparent 4-Step Reasoning, Contextual 方案1/2/3 & Interactive Decision Chips
// =========================================================================
{
    var smartTempRoot = Path.Combine(Path.GetTempPath(), "sanliu-smart-chips-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(smartTempRoot);
    var smartStore = new DesignProjectStoreService(smartTempRoot, workspaceOptions);
    var smartVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: smartStore);

    // 1. User says "悬臂刚度也尽量别变差" -> PreferNoStiffnessLoss=True -> Option 1 is S02 (越轻越刚), Option 2 is S04 (铝板), Option 3 is S03 (纯钢均衡)
    var stiffLwReply = await SendAsync(smartVm, "我想给这台检查车做轻量化减重，但中腐蚀环境下不能影响安全，悬臂刚度也尽量别变差，该怎么改最划算？");
    var promptSent = llm.LastOptions?.RuntimeContextSummary ?? string.Empty;
    Require(promptSent.Contains("强制呈现规范", StringComparison.Ordinal) &&
            promptSent.Contains("严禁一上来直接说“方案B最划算”", StringComparison.Ordinal) &&
            promptSent.Contains("### 三、为您生成的 3 套整车梯度方案横向对比", StringComparison.Ordinal),
        "4-step transparent reasoning blueprint missing from RuntimeContextSummary!");
    Require(stiffLwReply.HasSuggestedActions &&
            stiffLwReply.SuggestedActions.Count >= 4 &&
            stiffLwReply.SuggestedActions.Any(a => a.Kind == "Sim" && a.Prompt.Contains("方案1", StringComparison.Ordinal)) &&
            stiffLwReply.SuggestedActions.Any(a => a.Kind == "Cad" && a.Prompt.Contains("方案1", StringComparison.Ordinal)) &&
            stiffLwReply.SuggestedActions.Any(a => a.Kind == "Explore"),
        $"Interactive decision chips were not attached to demand-driven AI reply (count={stiffLwReply.SuggestedActions.Count}).");

    // 2. Clicking / typing "按方案1同步修改 SolidWorks 模型" resolves contextually to Option 1 (S02 越轻越刚: G4+G6)!
    var opt1CadReply = await SendAsync(smartVm, "按方案1同步修改 SolidWorks 模型");
    Require(smartVm.HasPendingCadConfirmation &&
            opt1CadReply.Text.Contains("方案1", StringComparison.Ordinal) &&
            opt1CadReply.Text.Contains("G4", StringComparison.Ordinal) &&
            opt1CadReply.Text.Contains("G6", StringComparison.Ordinal) &&
            !opt1CadReply.Text.Contains("G1 主桁架上弦杆", StringComparison.Ordinal),
        "Contextual 方案1 did not resolve to S02 (G4+G6) from the just-presented options: " + opt1CadReply.Text);
    smartVm.CancelPendingBusinessCommand.Execute(null);

    // 3. Clicking / typing "帮我用本地 ANSYS 实算复核方案3" resolves contextually to Option 3 (S03 纯钢 5 域)!
    ApdlBatchRequest? capturedOpt3 = null;
    smartVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedOpt3 = req;
        IReadOnlyList<ApdlMetric> fakeMetrics =
        [
            new("mass_total", 4827.43, "kg"), new("mass_steel", 3849.49, "kg"), new("mass_plate", 977.94, "kg"),
            new("mass_g1", 468.78, "kg"), new("mass_g2", 441.51, "kg"), new("mass_g2c", 148.51, "kg"),
            new("mass_g3", 1044.77, "kg"), new("mass_g4", 658.66, "kg"),
            new("lc1_smain", 91.966, "MPa"), new("lc1_uytip", 11.803, "mm"),
            new("lc1_sg1", 71.377, "MPa"), new("lc1_sg2", 77.096, "MPa"), new("lc1_sg2c", 71.952, "MPa"),
            new("lc1_sg3", 91.966, "MPa"), new("lc1_sg4", 22.135, "MPa"),
            new("lc2_smain", 122.297, "MPa"), new("lc2_uytip", 17.269, "mm"), new("lc2_uzmax", 17.384, "mm"),
            new("lc2_sg1", 83.783, "MPa"), new("lc2_sg2", 84.661, "MPa"), new("lc2_sg2c", 85.516, "MPa"),
            new("lc2_sg3", 122.297, "MPa"), new("lc2_sg4", 18.500, "MPa"),
            new("lc3_smain", 97.579, "MPa"), new("lc3_uytip", 12.490, "mm"),
            new("lc4_smain", 103.191, "MPa"), new("lc4_uytip", 13.177, "mm"),
            new("lc5_uytip", 2.801, "mm")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, @"E:\FakeRunDir\opt3", 0, fakeMetrics, "ok"));
    };
    var opt3SimReply = await SendAsync(smartVm, "帮我用本地 ANSYS 实算复核方案3");
    Require(capturedOpt3 is not null && capturedOpt3.NumericBindings["WEB_T"] == 4.0 &&
            opt3SimReply.HasSuggestedActions &&
            opt3SimReply.SuggestedActions.Any(a => a.Kind == "Cad"),
        "Contextual 方案3 ANSYS check did not resolve S03 or attach follow-up CAD decision chip.");

    try { Directory.Delete(smartTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Transparent 4-step reasoning, contextual 方案1/2/3 resolution & interactive decision chips");
}

// =========================================================================
// V3 Greeting / Capability Showcase, Starter Chips & Descriptive APDL Check
// =========================================================================
{
    var greetPromptMethod = typeof(LlmService).GetMethod("BuildUnifiedConversationSystemPrompt",
        BindingFlags.Static | BindingFlags.NonPublic)!;
    var v3GreetPrompt = (string)greetPromptMethod.Invoke(null, new object?[]
    {
        new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "Greeting", AllowApdlLauncherAction: false)
    })!;
    var v3CapPrompt = (string)greetPromptMethod.Invoke(null, new object?[]
    {
        new LlmChatRequestOptions(ReplyOnlyMode: true, IntentLabel: "CapabilityQuestion", AllowApdlLauncherAction: false)
    })!;
    foreach (var promptText in new[] { v3GreetPrompt, v3CapPrompt })
    {
        Require(promptText.Contains("整车智能方案推演", StringComparison.Ordinal) &&
                promptText.Contains("SolidWorks 参数化改模", StringComparison.Ordinal) &&
                promptText.Contains("ANSYS APDL 仿真协同", StringComparison.Ordinal) &&
                promptText.Contains("工程规范与附图查证", StringComparison.Ordinal) &&
                promptText.Contains("工程识图与设计计算书", StringComparison.Ordinal) &&
                promptText.Contains("上部固定/活动门架", StringComparison.Ordinal) &&
                promptText.Contains("安全护栏", StringComparison.Ordinal) &&
                promptText.Contains("对接法兰", StringComparison.Ordinal) &&
                !promptText.Contains("22 件 / 227 实例", StringComparison.Ordinal) &&
                !promptText.Contains("6 张 300-DPI 图谱", StringComparison.Ordinal) &&
                !promptText.Contains("19 张高清矢量工程图", StringComparison.Ordinal),
            "V3 de-jargonized greeting/capability prompt missing full-vehicle capabilities or leaked banned jargon.");
    }

    var greetTempRoot = Path.Combine(Path.GetTempPath(), "RagEntryChecks_V3Greet_" + Guid.NewGuid().ToString("N"));
    var greetStore = new DesignProjectStoreService(greetTempRoot, workspaceOptions);
    var greetLlm = new FakeLlm();
    var greetVm = new MainViewModel(greetLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: greetStore);

    var greetMsg = await SendAsync(greetVm, "你好");
    Require(greetMsg.HasSuggestedActions &&
            greetMsg.SuggestedActions.Count >= 5 &&
            greetMsg.SuggestedActions.Any(a => a.Kind == "Explore") &&
            greetMsg.SuggestedActions.Any(a => a.Kind == "Sim") &&
            greetMsg.SuggestedActions.Any(a => a.Kind == "Cad"),
        $"Greeting reply did not attach full starter decision chips (count={greetMsg.SuggestedActions.Count}).");

    var capMsg = await SendAsync(greetVm, "你能做什么？");
    Require(capMsg.HasSuggestedActions && capMsg.SuggestedActions.Count >= 5,
        $"Capability reply did not attach starter decision chips (count={capMsg.SuggestedActions.Count}).");

    var buildGreetMethod = typeof(MainViewModel).GetMethod("BuildDynamicGreetingReply",
        BindingFlags.Instance | BindingFlags.NonPublic)!;
    var fallbackGreetingText = (string)buildGreetMethod.Invoke(greetVm, null)!;
    var bannedJargon = new[] { "22 件", "227 实例", "300-DPI", "19 张", "6 本国标", "4 工况模板", "5 域", "哈希校验", "约 10~20 秒", "方案 B" };
    Require(fallbackGreetingText.Contains("多目标整车方案设计", StringComparison.Ordinal) &&
            fallbackGreetingText.Contains("上部固定/活动门架", StringComparison.Ordinal) &&
            fallbackGreetingText.Contains("工程识图与定型交付", StringComparison.Ordinal) &&
            bannedJargon.All(b => !fallbackGreetingText.Contains(b, StringComparison.Ordinal)),
        "Fallback greeting text failed de-jargonization or full-vehicle showcase check: " + fallbackGreetingText);

    Require(FiveDomainApdlVerificationService.TryParseVerificationRequest(
                "帮我用本地 ANSYS 实算纯钢整车轻量化方案", null, null, out var naturalSteelReq) &&
            naturalSteelReq is not null &&
            naturalSteelReq.ScenarioTag == "S03_OURS_MOD_LW_T4_P35",
        "Natural descriptive APDL prompt failed to resolve S03_OURS_MOD_LW_T4_P35.");

    try { Directory.Delete(greetTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS V3 de-jargonized full-vehicle Greeting/Capability showcase, starter chips & natural descriptive APDL prompt");
}

// =========================================================================
// Stage 1E Full-Vehicle 8-Domain (71 Parts / 435 Instances / 88.66%) Double-Linkage & Real-Model Path Audit
// =========================================================================
{
    var wlDoc = FiveDomainCadWhitelistLoader.Load();
    var realMasterDir = configuredInitialModelFolder;
    if (!string.IsNullOrWhiteSpace(realMasterDir) && Directory.Exists(realMasterDir))
    {
        var missingMaster = new List<string>();
        foreach (var d in wlDoc.Domains.Where(x => x.Tier == "TIER1_ZERO_INTERFERENCE"))
        {
            foreach (var p in d.Parts)
            {
                var full = Path.Combine(realMasterDir, p.RelPath);
                if (!File.Exists(full)) missingMaster.Add(p.RelPath);
            }
        }
        Require(missingMaster.Count == 0,
            $"Real 初始模型 missing {missingMaster.Count} whitelist parts: {string.Join(", ", missingMaster)}");
    }

    var eTempRoot = Path.Combine(Path.GetTempPath(), "sanliu-stage1e-" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(eTempRoot);
    var eStore = new DesignProjectStoreService(eTempRoot, workspaceOptions);
    var eVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: eStore);

    // 1. G5 Portal H150 locked-outer wall optimization WITH automatic stiffener linkage (tf=6, tw=8 -> 8-板 70.5x137.5, 2-板 clamped 70x70)
    var qPortalOk = await SendAsync(eVm, "把门架 H150 翼缘改成 6 mm 腹板改成 8 mm");
    Require(eVm.HasPendingCadConfirmation && qPortalOk.Text.Contains("70.5×137.5 mm", StringComparison.Ordinal) &&
            qPortalOk.Text.Contains("跨零件联动 2", StringComparison.Ordinal),
        "G5 Portal tf=6/tw=8 did not queue stiffener linkage plan: " + qPortalOk.Text);
    var updBeforePortal = cad.Updates.Count;
    await SendAsync(eVm, "确认修改");
    Require(cad.Updates.Count == updBeforePortal + 1 &&
            cad.Updates[^1].Count(u => u.PartFilePath.Contains("型钢H150", StringComparison.Ordinal)) == 12 &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.width" && u.Value == "70.5") &&
            cad.Updates[^1].Any(u => u.ParameterName == "g5.portal.linked_stiffener.height" && u.Value == "137.5") &&
            cad.Updates[^1].All(u => !u.ParameterName.StartsWith("g5.portal.linked_corner", StringComparison.Ordinal) || u.Value == "70"),
        "Confirmed G5 Portal tf=6/tw=8 did not dispatch 3 H150 beams + linked 8-板 + clamped 2-板.");

    // 2. G5 Portal tw > 10mm MUST be hard-blocked (protects 9-槽钢 inner web face!)
    var blockPortalWeb = await SendAsync(eVm, "把门架 H150 翼缘改成 8 mm 腹板改成 12 mm");
    Require(!eVm.HasPendingCadConfirmation && blockPortalWeb.Text.Contains("9 号槽钢", StringComparison.Ordinal),
        "G5 Portal tw=12mm was not hard-blocked for 9-槽钢 clearance: " + blockPortalWeb.Text);

    // 3. G7 Safety Guardrails: 35x35 outer MUST be hard-blocked (+76 clashes), while 4mm wall passes cleanly (4 parts)
    var blockGuardOuter = await SendAsync(eVm, "把安全护栏改成 35x35x3");
    Require(!eVm.HasPendingCadConfirmation && blockGuardOuter.Text.Contains("+76 处穿模干涉", StringComparison.Ordinal),
        "35x35 safety guardrail outer change was not hard-blocked: " + blockGuardOuter.Text);

    var qGuardOk = await SendAsync(eVm, "把安全护栏壁厚改成 4 mm");
    Require(eVm.HasPendingCadConfirmation && qGuardOk.Text.Contains("G7", StringComparison.Ordinal),
        "G7 guardrail 4mm wall did not queue confirmation.");
    var updBeforeGuard = cad.Updates.Count;
    await SendAsync(eVm, "确认修改");
    Require(cad.Updates.Count == updBeforeGuard + 1 && cad.Updates[^1].Count == 4 &&
            cad.Updates[^1].All(u => u.Value == "4"),
        "Confirmed G7 guardrail update did not dispatch exact 4 parts.");

    // 4. G8 Splice Flanges: 16mm passes cleanly (3 parts, excluding 29-法兰板25)
    var qFlangeOk = await SendAsync(eVm, "把对接法兰板厚度改成 16 mm");
    Require(eVm.HasPendingCadConfirmation && qFlangeOk.Text.Contains("G8", StringComparison.Ordinal),
        "G8 splice flange 16mm did not queue confirmation.");
    var updBeforeFlange = cad.Updates.Count;
    await SendAsync(eVm, "确认修改");
    Require(cad.Updates.Count == updBeforeFlange + 1 && cad.Updates[^1].Count == 3 &&
            cad.Updates[^1].All(u => u.Value == "16" && !u.PartFilePath.Contains("29-法兰板", StringComparison.Ordinal)),
        "Confirmed G8 splice flange update did not dispatch exact 3 safe parts.");

    // 5. Scheme E (S07 2400kg) fires ALL 8 domains + BOTH Linkages simultaneously + ANSYS Portal stress receipt!
    var qSchemeE = await SendAsync(eVm, "按方案 E 同步修改 SolidWorks 模型");
    Require(eVm.HasPendingCadConfirmation &&
            qSchemeE.Text.Contains("跨零件联动 1", StringComparison.Ordinal) &&
            qSchemeE.Text.Contains("跨零件联动 2", StringComparison.Ordinal) &&
            qSchemeE.Text.Contains("G7", StringComparison.Ordinal) &&
            qSchemeE.Text.Contains("G8", StringComparison.Ordinal),
        "Scheme E (S07 2400kg) did not engage BOTH cross-part linkages + G7 + G8.");
    eVm.CancelPendingBusinessCommand.Execute(null);

    ApdlBatchRequest? capturedS07 = null;
    eVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedS07 = req;
        IReadOnlyList<ApdlMetric> m8 =
        [
            new("mass_total", 5662.47, "kg"), new("mass_steel", 4644.96, "kg"), new("mass_plate", 1017.52, "kg"),
            new("mass_g1", 665.88, "kg"), new("mass_g2", 742.54, "kg"), new("mass_g2c", 182.82, "kg"),
            new("mass_g3", 1277.57, "kg"), new("mass_g4", 658.66, "kg"),
            new("lc1_smain", 82.362, "MPa"), new("lc1_uytip", 9.930, "mm"),
            new("lc1_sg1", 63.653, "MPa"), new("lc1_sg2", 58.160, "MPa"), new("lc1_sg2c", 66.363, "MPa"),
            new("lc1_sg3", 82.362, "MPa"), new("lc1_sg4", 19.766, "MPa"),
            new("lc2_smain", 113.002, "MPa"), new("lc2_uytip", 16.499, "mm"), new("lc2_uzmax", 12.490, "mm"),
            new("lc2_sg1", 74.062, "MPa"), new("lc2_sg2", 70.817, "MPa"), new("lc2_sg2c", 77.495, "MPa"),
            new("lc2_sg3", 113.002, "MPa"), new("lc2_sg4", 17.775, "MPa"),
            new("lc3_smain", 88.441, "MPa"), new("lc3_uytip", 10.637, "mm"),
            new("lc4_smain", 94.520, "MPa"), new("lc4_uytip", 11.344, "mm"),
            new("lc5_uytip", 2.892, "mm"),
            new("mass_portal", 537.64, "kg"), new("mass_guard", 238.56, "kg"), new("mass_vehicle", 6215.14, "kg"),
            new("portal_s_lc1", 41.485, "MPa"), new("portal_s_lc2", 64.822, "MPa"), new("portal_s_lc4", 47.273, "MPa")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, @"E:\FakeRunDir\s07", 0, m8, "ok"));
    };
    var s07SimReply = await SendAsync(eVm, "帮我用本地 ANSYS 实算复核方案 E");
    Require(capturedS07 is not null &&
            capturedS07.NumericBindings["PORTAL_TF"] == 8.0 &&
            capturedS07.NumericBindings["GUARD_T"] == 3.5 &&
            capturedS07.NumericBindings["FLANGE_T"] == 22.0 &&
            s07SimReply.Text.Contains("6215.1 kg", StringComparison.Ordinal) &&
            s07SimReply.Text.Contains("上部 H150 门架耦合受力", StringComparison.Ordinal) &&
            s07SimReply.Text.Contains("64.8", StringComparison.Ordinal) &&
            !s07SimReply.Text.Contains(":\\", StringComparison.Ordinal),
        "Stage 1E S07 ANSYS portal/guardrail coupling verification failed: " + s07SimReply.Text);

    try { Directory.Delete(eTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 1E: Real 初始模型 71-part path audit, G5 Portal stiffener linkage, G7 guardrail & G8 flange actuators, double-linkage S07 & ANSYS portal coupling");
}

// =========================================================================
// Stage 4 Closed-Loop CAD/CAE Auto-Sync, Triple Consistency Audit, Live 3D Contours,
// Modal Analysis, ANSYS GUI .db Launch, Post-Solve Diagnosis, Word Live Embedding & Study Config
// =========================================================================
{
    var syncTempRoot = Path.Combine(Path.GetTempPath(), "LlmWpfCadCaeSync_" + Guid.NewGuid().ToString("N")[..8]);
    var syncApdlDir = Path.Combine(syncTempRoot, "apdl_sync");
    var exportApdlDir = Path.Combine(syncTempRoot, "apdl_exports");
    var fakeCaseDir = Path.Combine(syncTempRoot, "fake_solved_case");
    Directory.CreateDirectory(syncTempRoot);
    Directory.CreateDirectory(fakeCaseDir);

    // 1. Verify bundled real-vehicle baseline APDL & LightweightStudy JSON integrity
    var origBaselinePath = Path.Combine(AppPaths.BaseDirectory, "APDL", "original_bridge_car.txt");
    Require(File.Exists(origBaselinePath), "Bundled real-vehicle APDL\\original_bridge_car.txt missing.");
    var origText = File.ReadAllText(origBaselinePath, Encoding.ASCII);
    Require(origText.Length > 50000 &&
            origText.Contains("BC_MODE = 3", StringComparison.Ordinal) &&
            origText.Contains("GRAV_Y = 9806.65", StringComparison.Ordinal) &&
            origText.Contains("TOPCHORD_LINES", StringComparison.Ordinal) &&
            !origText.Contains("Y,5014.86", StringComparison.Ordinal) &&
            !origText.Contains("SPOPT,", StringComparison.Ordinal) &&
            !origText.Contains("@@PARAM:", StringComparison.Ordinal),
        "Bundled original_bridge_car.txt failed real-vehicle APDL sanity checks.");

    var studyJsonPath = Path.Combine(AppPaths.BaseDirectory, "Templates", "jc_gd_ng_lightweight_study.json");
    Require(File.Exists(studyJsonPath), "Bundled Templates\\jc_gd_ng_lightweight_study.json missing.");
    var studyJsonText = File.ReadAllText(studyJsonPath);
    Require(studyJsonText.Contains(FiveDomainApdlVerificationService.ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase) &&
            studyJsonText.Contains("jc_gd_ng_5domain_verified.inp", StringComparison.Ordinal),
        "Bundled jc_gd_ng_lightweight_study.json SHA-256 or templateFile mismatch.");

    var sStore = new DesignProjectStoreService(Path.Combine(syncTempRoot, "projects"), workspaceOptions);
    var sVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: sStore)
    {
        CadCaeApdlSyncDirectoryOverride = syncApdlDir,
        ApdlExportDirectoryOverride = exportApdlDir
    };

    // 2. Multi-domain CAD commit -> auto-sync jc_gd_ng_V1.inp + current_model.inp + Triple Consistency Audit + zero drive paths
    await SendAsync(sVm, "按方案 B 同步修改 SolidWorks 模型");
    Require(sVm.HasPendingCadConfirmation, "Scheme B CAD plan did not queue confirmation.");
    var syncCadReceipt = await SendAsync(sVm, "确认修改");
    var projSync = sStore.ActiveProject!;
    Require(projSync.LastCadCaeSync is { TripleCheckPassed: true, VersionTag: "V1", VersionTagMatched: true, NumericParityPassed: true, AxisOrientationChecked: true } &&
            projSync.LastCadCaeSync.MaxAbsDiffMm <= 1e-3 &&
            File.Exists(Path.Combine(syncApdlDir, "jc_gd_ng_V1.inp")) &&
            File.Exists(Path.Combine(syncApdlDir, "current_model.inp")) &&
            syncCadReceipt.Text.Contains("CAD/CAE 同源自动同步", StringComparison.Ordinal) &&
            syncCadReceipt.Text.Contains("jc_gd_ng_V1.inp", StringComparison.Ordinal) &&
            !syncCadReceipt.Text.Contains(":\\", StringComparison.Ordinal) &&
            syncCadReceipt.SuggestedActions.Any(a => a.Prompt.Contains("实算复核刚同步模型", StringComparison.Ordinal)) &&
            syncCadReceipt.SuggestedActions.Any(a => a.Prompt.Contains("导出当前方案完整 APDL 命令流", StringComparison.Ordinal)),
        "Multi-domain CAD commit did not auto-sync APDL with Triple Consistency Audit: " + syncCadReceipt.Text);

    // 3. Single-chord CAD edit -> auto-sync jc_gd_ng_V2.inp with UPPER_B=60, UPPER_H=60
    await SendAsync(sVm, "把桁架上弦杆截面改成 60x60");
    await SendAsync(sVm, "确认修改");
    var v2Text = File.ReadAllText(Path.Combine(syncApdlDir, "jc_gd_ng_V2.inp"), Encoding.ASCII);
    Require(projSync.LastCadCaeSync is { TripleCheckPassed: true, VersionTag: "V2" } &&
            v2Text.Contains("UPPER_B = 60", StringComparison.Ordinal) &&
            v2Text.Contains("UPPER_H = 60", StringComparison.Ordinal),
        "Single-chord CAD edit did not auto-sync jc_gd_ng_V2.inp with updated chord dimensions.");

    // 4. Failed CAD transaction MUST NOT overwrite current_model.inp or advance LastCadCaeSync
    var currentBeforeFail = File.ReadAllText(Path.Combine(syncApdlDir, "current_model.inp"), Encoding.ASCII);
    cad.ForceUpdateFailure = true;
    try
    {
        await SendAsync(sVm, "按方案 D 同步修改 SolidWorks 模型");
        await SendAsync(sVm, "确认修改");
    }
    finally
    {
        cad.ForceUpdateFailure = false;
    }
    Require(projSync.LastCadCaeSync!.VersionTag == "V2" &&
            !File.Exists(Path.Combine(syncApdlDir, "jc_gd_ng_V3.inp")) &&
            File.ReadAllText(Path.Combine(syncApdlDir, "current_model.inp"), Encoding.ASCII) == currentBeforeFail,
        "Failed/rolled-back SolidWorks transaction must NOT overwrite current_model.inp or advance CAD/CAE sync state.");

    // 5. Standalone APDL export command produces valid .mac with Triple Audit and zero drive paths
    var exportReply = await SendAsync(sVm, "导出当前方案完整 APDL 命令流");
    var exportedMacs = Directory.GetFiles(exportApdlDir, "jc_gd_ng_*.mac");
    Require(exportedMacs.Length == 1 &&
            exportReply.Text.Contains("独立可运行 APDL 命令流", StringComparison.Ordinal) &&
            exportReply.Text.Contains("三重一致性校验", StringComparison.Ordinal) &&
            !exportReply.Text.Contains(":\\", StringComparison.Ordinal),
        "Standalone APDL export command failed or leaked drive paths: " + exportReply.Text);

    // 6. Live 3D contours in assistant chat bubble + Modal analysis (DO_MODAL=1, DO_PNG=1) + GUI .db launcher + Word embedding
    // Create valid minimal 1x1 PNGs for truss_case000/001/002.png + truss_case.db + solver.out participation table
    var tinyPngBytes = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==");
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case000.png"), tinyPngBytes);
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case001.png"), tinyPngBytes);
    File.WriteAllBytes(Path.Combine(fakeCaseDir, "truss_case002.png"), tinyPngBytes);
    File.WriteAllText(Path.Combine(fakeCaseDir, "truss_case.db"), "mock db");
    File.WriteAllText(Path.Combine(fakeCaseDir, "solver.out"),
        "***** PARTICIPATION FACTOR CALCULATION *****  X  DIRECTION\n  sum  1.27679  0.228503\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Y  DIRECTION\n  sum  3.12000  0.558000\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Z  DIRECTION\n  sum  3.20343  0.573308\n");

    ApdlBatchRequest? capturedModalReq = null;
    sVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedModalReq = req;
        IReadOnlyList<ApdlMetric> modalMetrics =
        [
            new("mass_total", 5587.63, "kg"), new("mass_steel", 4473.70, "kg"), new("mass_plate", 1113.93, "kg"),
            new("mass_g1", 577.10, "kg"), new("mass_g2", 543.53, "kg"), new("mass_g2c", 182.82, "kg"),
            new("mass_g3", 1277.57, "kg"), new("mass_g4", 805.42, "kg"),
            new("lc1_smain", 86.424, "MPa"), new("lc1_uytip", 11.051, "mm"),
            new("lc1_sg1", 66.805, "MPa"), new("lc1_sg2", 71.599, "MPa"), new("lc1_sg2c", 68.396, "MPa"),
            new("lc1_sg3", 86.424, "MPa"), new("lc1_sg4", 21.039, "MPa"),
            new("lc2_smain", 112.996, "MPa"), new("lc2_uytip", 15.842, "mm"), new("lc2_uzmax", 14.897, "mm"),
            new("lc2_sg1", 77.298, "MPa"), new("lc2_sg2", 78.163, "MPa"), new("lc2_sg2c", 79.781, "MPa"),
            new("lc2_sg3", 112.996, "MPa"), new("lc2_sg4", 17.540, "MPa"),
            new("lc3_smain", 91.174, "MPa"), new("lc3_uytip", 11.624, "mm"),
            new("lc4_smain", 95.923, "MPa"), new("lc4_uytip", 12.197, "mm"),
            new("lc5_uytip", 2.336, "mm"),
            new("mass_portal", 498.69, "kg"), new("mass_guard", 208.34, "kg"), new("mass_vehicle", 6086.32, "kg"),
            new("portal_s_lc1", 40.668, "MPa"), new("portal_s_lc2", 66.581, "MPa"), new("portal_s_lc4", 44.901, "MPa"),
            new("f_mode1", 1.2805, "Hz"), new("f_mode2", 1.3763, "Hz"), new("f_mode3", 2.2340, "Hz"),
            new("f_mode4", 3.0099, "Hz"), new("f_mode5", 3.9304, "Hz"), new("f_mode6", 5.1653, "Hz")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, fakeCaseDir, 0, modalMetrics, "ok"));
    };

    var guiLaunchedCases = new List<(string Solver, string CaseDir, bool IsModal)>();
    sVm.AnsysGuiDbLauncherOverride = (solver, cdir, isMod) => guiLaunchedCases.Add((solver, cdir, isMod));

    var modalReply = await SendAsync(sVm, "用本地 ANSYS 对原车基准模型做模态分析并实算");
    Require(capturedModalReq is not null &&
            capturedModalReq.NumericBindings["DO_MODAL"] == 1.0 &&
            capturedModalReq.NumericBindings["DO_PNG"] == 1.0 &&
            modalReply.AttachedImages.Count == 3 &&
            modalReply.AttachedImages.All(img => !img.RelativePath.Contains(":\\", StringComparison.Ordinal)) &&
            modalReply.Text.Contains("f1=1.281 Hz", StringComparison.Ordinal) &&
            modalReply.Text.Contains("有效质量参与比", StringComparison.Ordinal) &&
            modalReply.Text.Contains("智能后处理诊断与调参建议", StringComparison.Ordinal) &&
            modalReply.SuggestedActions.Any(a => a.Prompt.Contains("一键实算下一轮减重建议", StringComparison.Ordinal)) &&
            modalReply.SuggestedActions.Any(a => a.Prompt.Contains("在 ANSYS GUI 中打开结果", StringComparison.Ordinal)) &&
            !modalReply.Text.Contains(":\\", StringComparison.Ordinal),
        "Modal + 3D contour + auto-diagnosis verification failed: " + modalReply.Text);

    // One-click ANSYS GUI .db open
    var guiReply = await SendAsync(sVm, "在 ANSYS GUI 中打开结果");
    Require(guiLaunchedCases.Count == 1 && guiLaunchedCases[0].CaseDir == fakeCaseDir && guiLaunchedCases[0].IsModal &&
            guiReply.Text.Contains("truss_case.db", StringComparison.Ordinal) &&
            !guiReply.Text.Contains(":\\", StringComparison.Ordinal),
        "ANSYS GUI .db launch command did not route cleanly: " + guiReply.Text);

    // One-click Word report must embed BOTH Triple Consistency Audit table, modal frequencies, AND the 3 live 3D contour PNGs!
    var docxOutDir = Path.Combine(syncTempRoot, "word_out");
    var docxPath = DesignReportWordExporter.Export(projSync, [], docxOutDir);
    using (var zip = System.IO.Compression.ZipFile.OpenRead(docxPath))
    {
        var docEntry = zip.GetEntry("word/document.xml")!;
        string docXmlText;
        using (var sr = new StreamReader(docEntry.Open())) docXmlText = sr.ReadToEnd();
        var mediaPngs = zip.Entries.Where(e => e.FullName.StartsWith("word/media/", StringComparison.OrdinalIgnoreCase) && e.FullName.EndsWith(".png", StringComparison.OrdinalIgnoreCase)).ToList();
        Require(docXmlText.Contains("三重一致性核验记录", StringComparison.Ordinal) &&
                docXmlText.Contains("f1=1.281 Hz", StringComparison.Ordinal) &&
                docXmlText.Contains("3D 总位移云图", StringComparison.Ordinal) &&
                docXmlText.Contains("3D 主钢结构等效应力云图", StringComparison.Ordinal) &&
                docXmlText.Contains("第 1 阶模态 3D 振型云图", StringComparison.Ordinal) &&
                mediaPngs.Count >= 9,
            $"Word report missing Triple Audit, modal summary, or live 3D contours (mediaPngs={mediaPngs.Count}).");
    }

    // 7. Deterministic post-solve non-compliant auto-fix test (thin 3.0mm plate + 23.5mm excessive deflection -> auto-fixes to 80x80 + plate>=3.5mm!)
    ApdlBatchRequest? capturedAutoFixReq = null;
    sVm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedAutoFixReq = req;
        var isFixed = req.NumericBindings["UPPER_B"] >= 80.0 && req.NumericBindings["T_PLATE_MID"] >= 3.5;
        IReadOnlyList<ApdlMetric> diagMetrics =
        [
            new("mass_total", isFixed ? 5480.0 : 4950.0, "kg"), new("mass_steel", 4400.0, "kg"), new("mass_plate", 1080.0, "kg"),
            new("mass_g1", 577.1, "kg"), new("mass_g2", 543.5, "kg"), new("mass_g2c", 182.8, "kg"),
            new("mass_g3", 1277.6, "kg"), new("mass_g4", 805.4, "kg"),
            new("lc1_smain", isFixed ? 92.0 : 120.0, "MPa"), new("lc1_uytip", isFixed ? 12.1 : 18.2, "mm"),
            new("lc1_sg1", 70.0, "MPa"), new("lc1_sg2", 72.0, "MPa"), new("lc1_sg2c", 68.0, "MPa"),
            new("lc1_sg3", 92.0, "MPa"), new("lc1_sg4", 20.0, "MPa"),
            new("lc2_smain", isFixed ? 118.0 : 145.0, "MPa"), new("lc2_uytip", isFixed ? 16.5 : 23.5, "mm"), new("lc2_uzmax", 14.0, "mm"),
            new("lc2_sg1", 80.0, "MPa"), new("lc2_sg2", 82.0, "MPa"), new("lc2_sg2c", 80.0, "MPa"),
            new("lc2_sg3", 118.0, "MPa"), new("lc2_sg4", 18.0, "MPa"),
            new("lc3_smain", 95.0, "MPa"), new("lc3_uytip", 12.8, "mm"),
            new("lc4_smain", 102.0, "MPa"), new("lc4_uytip", 13.5, "mm"),
            new("lc5_uytip", 2.6, "mm")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, fakeCaseDir, 0, diagMetrics, "ok"));
    };

    var badSimReply = await SendAsync(sVm, "帮我用本地 ANSYS 实算走道板 3.0 mm");
    Require(badSimReply.Text.Contains("未通过全部工程合规红线", StringComparison.Ordinal) &&
            badSimReply.SuggestedActions.Any(a => a.Prompt.Contains("一键实算自动修正方案", StringComparison.Ordinal)),
        "Non-compliant run did not trigger deterministic auto-fix suggestion chip: " + badSimReply.Text);
    var autoFixedReply = await SendAsync(sVm, "一键实算自动修正方案");
    Require(capturedAutoFixReq is not null &&
            capturedAutoFixReq.NumericBindings["UPPER_B"] == 80.0 &&
            capturedAutoFixReq.NumericBindings["T_PLATE_MID"] >= 3.5 &&
            autoFixedReply.Text.Contains("全部通过", StringComparison.Ordinal),
        "One-click auto-fix chip did not resolve chord stiffness + plate local bending redlines: " + autoFixedReply.Text);

    try { Directory.Delete(syncTempRoot, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 4 Closed-Loop: CAD/CAE auto-sync + Triple Audit, rollback non-overwrite, standalone .mac export, live 3D contours in chat & Word, modal analysis, GUI .db launch, and deterministic post-solve auto-fix");
}

// =========================================================================
// Stage 4B Hardening: SolidWorks Empty-Path Fix + Thinking-Time Withdraw + Live Stream Pause Retain
// =========================================================================
{
    // 1. SolidWorksService.NormalizeFilePath / NormalizeDirectoryPath must gracefully return "" on empty/null ActiveDoc paths (no ArgumentException!)
    var normFileMethod = typeof(SolidWorksService).GetMethod("NormalizeFilePath", BindingFlags.Static | BindingFlags.NonPublic)!;
    var normDirMethod = typeof(SolidWorksService).GetMethod("NormalizeDirectoryPath", BindingFlags.Static | BindingFlags.NonPublic)!;
    Require((string)normFileMethod.Invoke(null, new object?[] { string.Empty })! == string.Empty &&
            (string)normFileMethod.Invoke(null, new object?[] { "   " })! == string.Empty &&
            (string)normDirMethod.Invoke(null, new object?[] { string.Empty })! == string.Empty,
        "SolidWorksService.NormalizeFilePath/NormalizeDirectoryPath threw or returned non-empty on blank ActiveDoc path.");

    // 2. Thinking-time WithdrawMessageCommand must stay enabled while LLM is thinking, cancel the in-flight request silently, restore input, and emit zero ghost bubble
    var uxTemp = Path.Combine(Path.GetTempPath(), "LlmWpfStreamWithdraw_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(uxTemp);
    var uxStore = new DesignProjectStoreService(uxTemp, workspaceOptions);
    var uxVm = new MainViewModel(llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: uxStore);

    var thinkingStarted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    var inFlightCancelled = false;
    llm.AsyncDesignHandler = async (_, ct) =>
    {
        thinkingStarted.TrySetResult();
        try
        {
            await Task.Delay(TimeSpan.FromSeconds(20), ct);
            return """{"reply":"不应出现的延迟回复","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
        }
        catch (OperationCanceledException)
        {
            inFlightCancelled = true;
            throw;
        }
    };
    try
    {
        uxVm.UserInput = "我想给这台检查车做轻量化减重，该怎么改最划算？";
        var countBefore = uxVm.ChatMessages.Count;
        var runTask = uxVm.PrimaryActionCommand.ExecuteAsync();
        await thinkingStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
        var activeUserBubble = uxVm.ChatMessages.Last(m => m.IsUser);
        Require(uxVm.IsCurrentConversationBusy && uxVm.CanCancelActiveTask && !uxVm.ShowSendPrimaryButton &&
                uxVm.WithdrawMessageCommand.CanExecute(activeUserBubble) &&
                uxVm.RetryMessageCommand.CanExecute(activeUserBubble),
            "Withdraw/Retry must remain enabled during non-CAD LLM thinking and ShowSendPrimaryButton must toggle to Stop.");
        uxVm.WithdrawMessageCommand.Execute(activeUserBubble);
        await runTask.WaitAsync(TimeSpan.FromSeconds(5));
        Require(inFlightCancelled &&
                !uxVm.IsCurrentConversationBusy &&
                uxVm.ShowSendPrimaryButton &&
                uxVm.UserInput.Contains("轻量化减重", StringComparison.Ordinal) &&
                uxVm.ChatMessages.Count == countBefore &&
                !uxVm.ChatMessages.Any(m => m.Text.Contains("已取消等待", StringComparison.Ordinal)),
            $"Thinking-time withdraw failed (cancelled={inFlightCancelled}, count={uxVm.ChatMessages.Count}/{countBefore}, input={uxVm.UserInput}).");
    }
    finally
    {
        llm.AsyncDesignHandler = null;
    }

    // 3. Live SSE Streaming + Stop/Pause mid-stream MUST retain partial streamed text with manual-stop notice
    var firstDeltaSent = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    llm.AsyncDesignWithOptionsHandler = async (_, opts, ct) =>
    {
        opts?.OnStreamingDelta?.Invoke("### 一、需求拆解\n已识别中腐蚀减重与刚度优先目标。");
        firstDeltaSent.TrySetResult();
        await Task.Delay(TimeSpan.FromSeconds(20), ct);
        return "complete";
    };
    try
    {
        uxVm.UserInput = "帮我分析轻量化怎么改最划算？";
        var streamTask = uxVm.PrimaryActionCommand.ExecuteAsync();
        await firstDeltaSent.Task.WaitAsync(TimeSpan.FromSeconds(5));
        // Confirm partial streamed text appeared live in ChatMessages BEFORE cancel
        var deadline = DateTime.UtcNow.AddSeconds(3);
        while (DateTime.UtcNow < deadline && !uxVm.ChatMessages.Any(m => !m.IsUser && m.Text.Contains("已识别中腐蚀减重", StringComparison.Ordinal)))
        {
            await Task.Delay(25);
        }
        Require(uxVm.ChatMessages.Any(m => !m.IsUser && m.Text.Contains("已识别中腐蚀减重", StringComparison.Ordinal)),
            "Live streaming delta did not appear in assistant bubble before completion.");

        await uxVm.CancelChatCommand.ExecuteAsync();
        await streamTask.WaitAsync(TimeSpan.FromSeconds(5));
        var pausedBubble = uxVm.ChatMessages.Last();
        Require(!pausedBubble.IsUser &&
                pausedBubble.Text.Contains("已识别中腐蚀减重", StringComparison.Ordinal) &&
                pausedBubble.Text.Contains("已手动停止生成", StringComparison.Ordinal) &&
                pausedBubble.IsFailureReply,
            "Mid-stream pause did not retain partial streamed text or mark bubble retryable: " + pausedBubble.Text);
    }
    finally
    {
        llm.AsyncDesignWithOptionsHandler = null;
    }

    try { Directory.Delete(uxTemp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 4B: SolidWorks empty-path fix, thinking-time withdraw-to-edit, Stop button toggle, and live SSE streaming pause-retain");
}

// =========================================================================
// Stage 5: Genuine LLM-Driven ReAct Closed-Loop Agent + DPAPI Secret Store + Multimodal Reflection
// =========================================================================
{
    // 1. Native Windows DPAPI LocalSecretStore round-trip (zero plaintext on disk) + accurate missing-key probe
    var secretTemp = Path.Combine(Path.GetTempPath(), "LlmWpfSecretTest_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(secretTemp);
    const string testEnvName = "SANLIU_STAGE5_DPAPI_KEY";
    const string sampleSecret = "sk-stage5-demo-secret-9876543210";
    try
    {
        LocalSecretStore.SaveApiKey(sampleSecret, testEnvName, alsoPersistToUserEnvironment: false, storeDirectoryOverride: secretTemp);
        var secretFiles = Directory.GetFiles(secretTemp, "*.dpapi");
        Require(secretFiles.Length == 1, "LocalSecretStore did not write encrypted .dpapi file.");
        var rawFileText = Encoding.UTF8.GetString(File.ReadAllBytes(secretFiles[0]));
        Require(!rawFileText.Contains(sampleSecret, StringComparison.Ordinal),
            "DPAPI secret file leaked plaintext API key!");

        var resolved = LocalSecretStore.ResolveApiKey(testEnvName, out var keySource, storeDirectoryOverride: secretTemp);
        Require(resolved == sampleSecret && keySource.Contains("DPAPI", StringComparison.OrdinalIgnoreCase),
            $"DPAPI resolve mismatch: resolvedLen={resolved.Length}, source={keySource}");

        LocalSecretStore.DeleteApiKey(testEnvName, alsoClearUserEnvironment: false, storeDirectoryOverride: secretTemp);
        var afterDelete = LocalSecretStore.ResolveApiKey(testEnvName, out _, storeDirectoryOverride: secretTemp);
        Require(string.IsNullOrEmpty(afterDelete), "LocalSecretStore.DeleteApiKey did not clear secret.");

        // Missing API key in Cloud mode MUST short-circuit before HTTP and report clear missing-key reason (NOT HTTP 401!)
        var missingKeyLlm = new LlmService(new LlmOptions
        {
            Mode = "Cloud",
            Provider = "OpenAI",
            ApiBaseUrl = "https://example.invalid/v1",
            Model = "gpt-test",
            ApiKeyEnvName = "SANLIU_DEFINITELY_MISSING_KEY_999"
        }, dictionary);
        Require(!missingKeyLlm.IsLiveLlmAvailable, "Cloud LlmService without API key must report IsLiveLlmAvailable=false.");
        var probeRes = await missingKeyLlm.ProbeConnectivityAsync();
        Require(!probeRes.Succeeded &&
                !probeRes.ApiKeyExists &&
                probeRes.StatusCode is null &&
                (probeRes.ExceptionMessage?.Contains("未检测到 API Key", StringComparison.Ordinal) ?? false),
            $"Missing-key probe gave misleading status: HTTP={probeRes.StatusCode}, msg={probeRes.ExceptionMessage}");
    }
    finally
    {
        try { Directory.Delete(secretTemp, recursive: true); } catch { }
    }

    // 2. Cloud mode offline (no LLM key) vs online multimodal reflection + custom LLM parameter execution
    var s5Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage5Agent_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s5Temp);
    var s5Store = new DesignProjectStoreService(s5Temp, workspaceOptions);
    var s5CloudOptions = new LlmOptions
    {
        Mode = "Cloud",
        Provider = "OpenAI",
        ApiBaseUrl = "https://example.invalid/v1",
        Model = "gpt-6.1-sol",
        ApiKeyEnvName = "SANLIU_STAGE5_FAKE_KEY"
    };
    var s5Llm = new FakeLlm();
    var s5Vm = new MainViewModel(s5Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        s5CloudOptions, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s5Store);

    // Valid minimal 1x1 PNG bytes so multimodal contour image loader attaches real PNGs
    var tinyPngBytes = Convert.FromBase64String(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aK1EAAAAASUVORK5CYII=");
    var solvedRequests = new List<ApdlBatchRequest>();
    s5Vm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        solvedRequests.Add(req);
        var caseDir = Path.Combine(s5Temp, "runs", $"{req.CaseLabel}_{solvedRequests.Count}");
        Directory.CreateDirectory(caseDir);
        File.WriteAllText(Path.Combine(caseDir, "truss_case.db"), "mock db");
        File.WriteAllBytes(Path.Combine(caseDir, "truss_case000.png"), tinyPngBytes);
        File.WriteAllBytes(Path.Combine(caseDir, "truss_case001.png"), tinyPngBytes);
        var upperB = req.NumericBindings["UPPER_B"];
        var liveN = req.NumericBindings["LIVE_MID_N"];
        var massTotal = upperB >= 80 ? 5280.0 : upperB >= 75 ? 5120.0 : 5480.0;
        var lc2Defl = upperB >= 80 ? 15.10 : upperB >= 75 ? 16.40 : 17.85;
        var lc2Stress = liveN > 10000 ? 132.5 : 110.2;
        var metrics = new List<ApdlMetric>
        {
            new("mass_total", massTotal, "kg"), new("mass_steel", massTotal - 975.0, "kg"), new("mass_plate", 975.0, "kg"),
            new("mass_g1", 890, "kg"), new("mass_g2", 890, "kg"), new("mass_g2c", 220, "kg"), new("mass_g3", 1420, "kg"), new("mass_g4", 710, "kg"),
            new("mass_portal", 445, "kg"), new("mass_guard", 230, "kg"), new("mass_vehicle", massTotal + 675, "kg"),
            new("lc1_smain", 96.4, "MPa"), new("lc1_uytip", 11.10, "mm"),
            new("lc1_sg1", 72, "MPa"), new("lc1_sg2", 78, "MPa"), new("lc1_sg2c", 74, "MPa"), new("lc1_sg3", 96.4, "MPa"), new("lc1_sg4", 19.5, "MPa"),
            new("lc2_smain", lc2Stress, "MPa"), new("lc2_uytip", lc2Defl, "mm"), new("lc2_uzmax", 14.80, "mm"),
            new("lc2_sg1", 85, "MPa"), new("lc2_sg2", 89, "MPa"), new("lc2_sg2c", 86, "MPa"), new("lc2_sg3", lc2Stress, "MPa"), new("lc2_sg4", 21.0, "MPa"),
            new("lc3_smain", 104.0, "MPa"), new("lc3_uytip", 11.95, "mm"),
            new("lc4_smain", 118.5, "MPa"), new("lc4_uytip", 12.80, "mm"),
            new("lc5_uytip", 2.95, "mm"),
            new("portal_s_lc1", 44.0, "MPa"), new("portal_s_lc2", 71.2, "MPa"), new("portal_s_lc4", 49.5, "MPa")
        };
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, caseDir, 0, metrics, "OK"));
    };

    // 2a. Offline Cloud mode MUST NOT pretend local if-else rules are AI
    var offlineSimReply = await SendAsync(s5Vm, "用本地 ANSYS 实算复核基准车");
    Require(offlineSimReply.Text.Contains("当前未连接云端大模型", StringComparison.Ordinal) &&
            !offlineSimReply.SuggestedActions.Any(a => a.Prompt.Contains("下一轮减重建议", StringComparison.Ordinal)),
        "Offline Cloud mode must report honest offline notice instead of local rule-engine diagnosis: " + offlineSimReply.Text);

    // 2b. Online Cloud LLM multimodal reflection receives REAL 3D contour PNG images & authors custom non-preset 75x75/2200kg parameters
    var reflectionImagesCount = 0;
    s5Llm.AgentPromptHandler = (_, userPrompt, imgs, _) =>
    {
        reflectionImagesCount = imgs?.Count ?? 0;
        Require(userPrompt.Contains("LC2 偏载+6级风", StringComparison.Ordinal), "Reflection prompt missing real ANSYS metrics.");
        return Task.FromResult("""
        ```json
        {
          "contour_observation": "LC2 位移云图显示最大变形集中于悬臂最远端，应力热点位于主桁架斜腹杆根部，端塔区呈深蓝低应力。",
          "diagnosis": "当前方案整体安全裕度充裕，端塔应力利用率低于 10%，可定制 75x75x4.5 弦杆与 4.0mm 端塔兼顾 2200kg 活载。",
          "converged": false,
          "suggested_next_label": "大模型反思定制 75×75 均衡提载方案",
          "suggested_next_action_label": "🤖 一键实算大模型推荐的下一轮参数",
          "rationale": "提升上/下弦外廓至 75mm 并收薄高冗余端塔",
          "suggested_next_parameters": {
            "upper_b": 75, "upper_h": 75, "upper_t": 4.5,
            "lower_b": 75, "lower_h": 75, "lower_t": 4.5,
            "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
            "plate_mid_t": 3.5, "plate_inc_t": 3.5, "plate_material": "steel",
            "rated_live_load_kg": 2200,
            "portal_tf": 6.5, "portal_tw": 9.0,
            "guardrail_t": 4.0, "flange_t": 18.0
          }
        }
        ```
        """);
    };

    var reflectedReply = await SendAsync(s5Vm, "用本地 ANSYS 实算复核基准车");
    Require(reflectionImagesCount == 2 &&
            reflectedReply.Text.Contains("大模型多模态云图实算反思", StringComparison.Ordinal) &&
            reflectedReply.Text.Contains("最大变形集中于悬臂最远端", StringComparison.Ordinal) &&
            reflectedReply.SuggestedActions.Any(a => a.Prompt.Contains("一键实算大模型推荐的下一轮参数", StringComparison.Ordinal)),
        $"Multimodal LLM reflection did not receive 2 PNGs or render LLM custom suggestion (imgs={reflectionImagesCount}): {reflectedReply.Text}");

    // Clicking the LLM-authored next-step chip MUST run ANSYS with LLM's custom 75x75 & 2200kg parameters!
    var llmNextReply = await SendAsync(s5Vm, "一键实算大模型推荐的下一轮参数");
    var lastCustomReq = solvedRequests[^1];
    Require(Math.Abs(lastCustomReq.NumericBindings["UPPER_B"] - 75.0) < 0.01 &&
            Math.Abs(lastCustomReq.NumericBindings["GUARD_T"] - 4.0) < 0.01 &&
            Math.Abs(lastCustomReq.NumericBindings["FLANGE_T"] - 18.0) < 0.01 &&
            llmNextReply.Text.Contains("2200 kg", StringComparison.Ordinal),
        "One-click LLM reflected next-step did not execute LLM custom 75x75/2200kg parameters in ANSYS.");

    // 3. Genuine Multi-Round LLM ReAct Loop with Guardrail Violation -> LLM Self-Correction -> 2nd Round Convergence -> Word Export
    var reactStep = 0;
    s5Llm.AgentPromptHandler = (sysPrompt, userPrompt, imgs, _) =>
    {
        reactStep++;
        if (reactStep == 1)
        {
            // Intentionally violate TWO hard guardrails (3.0mm steel walkway plate + 12.0mm portal web) to verify LLM self-correction!
            return Task.FromResult("""
            {
              "thought": "初稿尝试把钢走道板减到 3.0mm 并加厚门架腹板到 12mm。",
              "scheme_label": "初稿越界试探方案",
              "parameters": {
                "upper_b": 75, "upper_h": 75, "upper_t": 4.5,
                "lower_b": 75, "lower_h": 75, "lower_t": 4.5,
                "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
                "plate_mid_t": 3.0, "plate_inc_t": 3.0, "plate_material": "steel",
                "rated_live_load_kg": 2200,
                "portal_tf": 7.0, "portal_tw": 12.0,
                "guardrail_t": 4.0, "flange_t": 18.0
              }
            }
            """);
        }
        if (reactStep == 2)
        {
            // Confirm physical guardrail feedback was fed BACK to LLM!
            Require(userPrompt.Contains("3.5 kN", StringComparison.Ordinal) &&
                    userPrompt.Contains("9 号槽钢", StringComparison.Ordinal),
                "Physics guardrail violations were NOT fed back to the LLM for self-correction!");
            return Task.FromResult("""
            {
              "thought": "已吸收物理与零干涉护栏反馈：将钢走道板恢复至 3.5mm 且门架腹板保持 9.0mm，避免踩踏超限与 9 号槽钢干涉。",
              "scheme_label": "2.2吨抗风自修正初轮方案",
              "parameters": {
                "upper_b": 75, "upper_h": 75, "upper_t": 4.5,
                "lower_b": 75, "lower_h": 75, "lower_t": 4.5,
                "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
                "plate_mid_t": 3.5, "plate_inc_t": 3.5, "plate_material": "steel",
                "rated_live_load_kg": 2200,
                "portal_tf": 6.5, "portal_tw": 9.0,
                "guardrail_t": 4.0, "flange_t": 18.0
              }
            }
            """);
        }
        if (reactStep == 3)
        {
            // Round 1 multimodal reflection -> request Round 2 refinement (80x80x4.5)
            Require((imgs?.Count ?? 0) == 2, "Round 1 reflection in ReAct loop did not receive 3D contour images.");
            return Task.FromResult("""
            {
              "contour_observation": "第1轮 LC2 云图悬臂端挠度 16.40mm，仍有进一步提刚空间。",
              "diagnosis": "建议第2轮将上/下弦杆扩至 80×80×4.5 以进一步压低 2.2 吨偏载挠度。",
              "converged": false,
              "suggested_next_label": "2.2吨抗风 80×80 精修收敛方案",
              "suggested_next_action_label": "🤖 一键实算大模型推荐的下一轮参数",
              "rationale": "扩外廓至 80mm 提升悬臂刚度",
              "suggested_next_parameters": {
                "upper_b": 80, "upper_h": 80, "upper_t": 4.5,
                "lower_b": 80, "lower_h": 80, "lower_t": 4.5,
                "col70_t": 4.5, "web_t": 4.5, "tower_t": 4.0,
                "plate_mid_t": 3.5, "plate_inc_t": 3.5, "plate_material": "steel",
                "rated_live_load_kg": 2200,
                "portal_tf": 6.5, "portal_tw": 9.0,
                "guardrail_t": 4.0, "flange_t": 18.0
              }
            }
            """);
        }

        // Round 2 reflection -> converged = true!
        Require((imgs?.Count ?? 0) == 2, "Round 2 reflection in ReAct loop did not receive 3D contour images.");
        return Task.FromResult("""
        {
          "contour_observation": "第2轮 LC2 悬臂挠度已压降至 15.10mm，应力与变形分布均匀。",
          "diagnosis": "第2轮在 2200 kg 活载下实现净减重且悬臂刚度优异，所有规范与零干涉约束全面通过，收敛完成。",
          "converged": true,
          "suggested_next_label": null,
          "suggested_next_action_label": null,
          "rationale": "已收敛至 Pareto 平衡点",
          "suggested_next_parameters": null
        }
        """);
    };

    var loopReply = await SendAsync(s5Vm, "请针对 2.2 吨额定活载与沿海抗风减重，让大模型自主多轮实算寻优（最多2轮）");
    Require(loopReply.Text.Contains("大模型 ReAct 闭环自主多轮实算寻优报告", StringComparison.Ordinal) &&
            loopReply.Text.Contains("拦截→LLM自修正", StringComparison.Ordinal) &&
            loopReply.Text.Contains("2200 kg", StringComparison.Ordinal) &&
            loopReply.AttachedImages.Count == 2 &&
            loopReply.SuggestedActions.Any(a => a.Prompt.Contains("应用刚复核的方案到模型", StringComparison.Ordinal)),
        "Autonomous ReAct optimization loop did not complete self-correction + 2-round convergence: " + loopReply.Text);

    var s5Proj = s5Store.ActiveProject!;
    Require(s5Proj.LlmOptimizationTrajectories.Count == 1 &&
            s5Proj.LlmOptimizationTrajectories[0].Converged &&
            s5Proj.LlmOptimizationTrajectories[0].Rounds.Count == 2 &&
            !s5Proj.LlmOptimizationTrajectories[0].Rounds[0].GuardrailPassedInitially &&
            s5Proj.LlmOptimizationTrajectories[0].Rounds[0].SelfCorrectedByLlm,
        "LlmOptimizationTrajectoryRecord was not accurately persisted on DesignProjectRecord.");

    // Verify Word .docx calculation book exports section 4.2 with full ReAct trajectory!
    var s5DocxDir = Path.Combine(s5Temp, "word_out");
    var s5DocxPath = DesignReportWordExporter.Export(s5Proj, [], s5DocxDir);
    using (var z = System.IO.Compression.ZipFile.OpenRead(s5DocxPath))
    {
        var docEntry = z.GetEntry("word/document.xml")!;
        using var sr = new StreamReader(docEntry.Open(), Encoding.UTF8);
        var docXml = sr.ReadToEnd();
        Require(docXml.Contains("附录 A  大模型 ReAct 闭环推理与自主多轮实算寻优轨迹", StringComparison.Ordinal) &&
                docXml.Contains("拦截→大模型自修正", StringComparison.Ordinal),
            "Exported Word calculation book did not include Appendix A LLM ReAct trajectory.");
    }

    try { Directory.Delete(s5Temp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 5 LLM ReAct Agent: DPAPI secret store, accurate missing-key probe, multimodal 3D contour reflection, guardrail self-correction loop, and Word trajectory export");
}

// =========================================================================
// Stage 6: GPT->8-Domain CAD Bridge Fix (V1 Stub Removed) + 4D Simulation
// (Static + 12-Mode Prestressed Modal + GB/T 3811 & GB 50017 Dual-Standard Fatigue)
// =========================================================================
{
    var s6Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage6_4D_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s6Temp);
    var s6Store = new DesignProjectStoreService(Path.Combine(s6Temp, "projects"), workspaceOptions);
    var s6SyncDir = Path.Combine(s6Temp, "apdl_sync");
    var s6Llm = new FakeLlm();
    var s6CloudOptions = new LlmOptions
    {
        Mode = "Cloud",
        Provider = "OpenAI",
        ApiBaseUrl = "https://example.invalid/v1",
        Model = "gpt-6.1-sol",
        ApiKeyEnvName = "SANLIU_STAGE6_FAKE_KEY"
    };
    var s6Vm = new MainViewModel(s6Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        s6CloudOptions, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s6Store)
    {
        CadCaeApdlSyncDirectoryOverride = s6SyncDir
    };

    // 1. Reproduce exact 13:34 user incident: GPT returns non-chord parameters (G4 tower 4mm + G6 plate 3.5mm)
    //    MUST bridge straight to 8-domain SolidWorks actuator (NEVER PendingMapping / V1 stub!)
    s6Llm.AsyncDesignHandler = (_, _) => Task.FromResult("""
    {
      "reply": "好的，我将为您把端部塔架及上下爬梯方管壁厚改为 4 mm、全车走道花纹板厚度改为 3.5 mm。",
      "actions": ["update_solidworks_dimensions"],
      "commands": [],
      "parameters": [
        {"name": "端部塔架及上下爬梯方管壁厚", "value": "4", "unit": "mm"},
        {"name": "全车走道花纹板与端平台板厚度", "value": "3.5", "unit": "mm"}
      ],
      "needConfirmation": true,
      "questions": []
    }
    """);
    var bridgePreviewReply = await SendAsync(s6Vm, "把刚才那两个轻量部位按建议调一下");
    s6Llm.AsyncDesignHandler = null;
    Require(s6Vm.HasPendingCadConfirmation &&
            bridgePreviewReply.Text.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase) &&
            bridgePreviewReply.Text.Contains("22 个独立零件", StringComparison.Ordinal) &&
            bridgePreviewReply.Text.Contains("153 个总装实例", StringComparison.Ordinal) &&
            !bridgePreviewReply.Text.Contains("尚未配置真实 SolidWorks 映射", StringComparison.Ordinal),
        "GPT->8-Domain CAD bridge failed to route G4+G6 parameters to multi-domain actuator: " + bridgePreviewReply.Text);

    var cadCallsBeforeBridge = cad.MutatingCalls;
    var bridgeConfirmReply = await SendAsync(s6Vm, "确认修改，你直接改了吧");
    Require(cad.MutatingCalls > cadCallsBeforeBridge &&
            !bridgeConfirmReply.Text.Contains("尚未配置真实 SolidWorks 映射", StringComparison.Ordinal) &&
            bridgeConfirmReply.Text.Contains("CAD/CAE 同源自动同步", StringComparison.Ordinal),
        "Colloquial confirmation after GPT->8-Domain bridge failed or hit V1 stub: " + bridgeConfirmReply.Text);

    // 2. Deterministic Dual-Standard Fatigue & Modal Resonance Math Audit (verbatim GB/T 3811 Table 31/33 + GB 50017 Ch 16)
    var allowK3R078 = FatigueAndModalEvaluationService.ComputeGbt3811AllowableStressMpa(103.7, 0.7802, isCompression: false);
    var allowK4R078 = FatigueAndModalEvaluationService.ComputeGbt3811AllowableStressMpa(62.2, 0.7802, isCompression: false);
    var allowK3NegR = FatigueAndModalEvaluationService.ComputeGbt3811AllowableStressMpa(103.7, -0.5, isCompression: false);
    // Exact check (r > 0): 1.67 * 103.7 / (1 - (1 - 103.7/220.5)*0.7802) = 295.16 MPa; K4 = 236.14 MPa; r=-0.5 -> 5/4*103.7 = 129.625 MPa
    Require(Math.Abs(allowK3R078 - 295.16) < 0.25 &&
            Math.Abs(allowK4R078 - 236.14) < 0.25 &&
            Math.Abs(allowK3NegR - 129.625) < 0.10,
        $"GB/T 3811 Table 31 allowable stress formula mismatch: K3(0.78)={allowK3R078:0.00}, K4(0.78)={allowK4R078:0.00}, K3(-0.5)={allowK3NegR:0.00}");
    var goodmanSf = FatigueAndModalEvaluationService.ComputeModifiedGoodmanSafetyFactor(
        sigmaMinMpa: 67.428, sigmaMaxMpa: 86.424, suMpa: 490.0, seMpa: 180.0);
    Require(goodmanSf > 4.0 && goodmanSf < 5.5, $"Modified Goodman SF out of physical range: {goodmanSf:0.00}");

    // 3. End-to-End 4D Simulation (Static + 12-Mode Prestressed Modal + Full-Mesh CSV E5 Fatigue + 6 Contour PNGs + Cloud LLM Reflection + Word 4.3/4.4)
    var s6CaseDir = Path.Combine(s6Temp, "runs", "case_4d_full");
    Directory.CreateDirectory(s6CaseDir);
    var tinyPngBytes6 = Convert.FromBase64String(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aK1EAAAAASUVORK5CYII=");
    for (var imgIdx = 0; imgIdx < 6; imgIdx++)
    {
        File.WriteAllBytes(Path.Combine(s6CaseDir, $"truss_case00{imgIdx}.png"), tinyPngBytes6);
    }
    File.WriteAllText(Path.Combine(s6CaseDir, "truss_case.db"), "mock 4d db");
    File.WriteAllText(Path.Combine(s6CaseDir, "solver.out"),
        "***** PARTICIPATION FACTOR CALCULATION *****  X  DIRECTION\n  sum  1.36450  0.244200\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Y  DIRECTION\n  sum  3.28550  0.588000\n" +
        "***** PARTICIPATION FACTOR CALCULATION *****  Z  DIRECTION\n  sum  4.32650  0.774300\n");
    File.WriteAllText(Path.Combine(s6CaseDir, "fatigue_elem_stress.csv"),
        "elem_id,dom_id,smin_lc6_mpa,smax_lc1_mpa,smax_lc2_mpa,ds_cyc_mpa,r_ratio,cx_mm,cy_mm,cz_mm\n" +
        "101,1,45.20,66.80,77.30,21.60,0.6766,1200,400,0\n" +
        "202,2,50.10,71.60,78.16,21.50,0.6997,1200,-400,0\n" +
        "303,3,48.50,68.40,79.78,19.90,0.7091,0,0,0\n" +
        "404,4,67.43,86.42,113.00,19.00,0.7802,3200,120,0\n" +
        "505,5,15.00,21.04,17.54,6.04,0.7129,7200,600,0\n");

    ApdlBatchRequest? captured4DReq = null;
    s6Vm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        captured4DReq = req;
        IReadOnlyList<ApdlMetric> m4d =
        [
            new("mass_total", 5587.63, "kg"), new("mass_steel", 4473.70, "kg"), new("mass_plate", 1113.93, "kg"),
            new("mass_g1", 577.10, "kg"), new("mass_g2", 543.53, "kg"), new("mass_g2c", 182.82, "kg"),
            new("mass_g3", 1277.57, "kg"), new("mass_g4", 805.42, "kg"),
            new("mass_portal", 498.69, "kg"), new("mass_guard", 208.34, "kg"), new("mass_vehicle", 6086.32, "kg"),
            new("lc1_smain", 86.424, "MPa"), new("lc1_uytip", 11.051, "mm"),
            new("lc1_sg1", 66.805, "MPa"), new("lc1_sg2", 71.599, "MPa"), new("lc1_sg2c", 68.396, "MPa"),
            new("lc1_sg3", 86.424, "MPa"), new("lc1_sg4", 21.039, "MPa"),
            new("lc2_smain", 112.996, "MPa"), new("lc2_uytip", 15.842, "mm"), new("lc2_uzmax", 14.897, "mm"),
            new("lc2_sg1", 77.298, "MPa"), new("lc2_sg2", 78.163, "MPa"), new("lc2_sg2c", 79.781, "MPa"),
            new("lc2_sg3", 112.996, "MPa"), new("lc2_sg4", 17.540, "MPa"),
            new("lc3_smain", 91.174, "MPa"), new("lc3_uytip", 11.624, "mm"),
            new("lc4_smain", 95.923, "MPa"), new("lc4_uytip", 12.197, "mm"),
            new("lc5_uytip", 2.336, "mm"),
            new("portal_s_lc1", 40.668, "MPa"), new("portal_s_lc2", 66.581, "MPa"), new("portal_s_lc4", 44.901, "MPa"),
            new("portal_s_lc6", 31.100, "MPa"), new("portal_ds_cyc", 9.568, "MPa"),
            new("f_mode1", 1.2647, "Hz"), new("f_mode2", 1.3614, "Hz"), new("f_mode3", 2.2271, "Hz"),
            new("f_mode4", 3.0012, "Hz"), new("f_mode5", 3.9188, "Hz"), new("f_mode6", 5.1492, "Hz"),
            new("f_mode7", 6.4120, "Hz"), new("f_mode8", 7.8205, "Hz"), new("f_mode9", 8.9540, "Hz"),
            new("f_mode10", 10.2110, "Hz"), new("f_mode11", 11.5890, "Hz"), new("f_mode12", 12.9261, "Hz")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, s6CaseDir, 0, m4d, "ok"));
    };

    var llm4DImageCount = 0;
    var llm4DSawModalAndFatigue = false;
    s6Llm.AgentPromptHandler = (_, userPrompt, imgs, _) =>
    {
        llm4DImageCount = imgs?.Count ?? 0;
        llm4DSawModalAndFatigue = userPrompt.Contains("12 阶", StringComparison.Ordinal) &&
                                  userPrompt.Contains("双国标疲劳校核", StringComparison.Ordinal) &&
                                  userPrompt.Contains("E5", StringComparison.Ordinal);
        return Task.FromResult("""
        {
          "contour_observation": "疲劳应力幅云图与前三阶预应力模态振型均表现平滑，无异常局部应力奇异。",
          "diagnosis": "满载预应力一阶基频 1.265 Hz 避开低频风振，E5 级 K3/K4 疲劳安全系数充裕。",
          "converged": true,
          "suggested_next_label": null,
          "suggested_next_action_label": null,
          "rationale": "四维仿真全项达标",
          "suggested_next_parameters": null
        }
        """);
    };

    var reply4D = await SendAsync(s6Vm, "用本地 ANSYS 对原车基准模型做强度刚度、前12阶预应力模态与 E5 疲劳全套实算");
    Require(captured4DReq is not null &&
            captured4DReq.NumericBindings["DO_MODAL"] == 1.0 &&
            captured4DReq.NumericBindings["MODAL_PRESTRESS"] == 1.0 &&
            captured4DReq.NumericBindings["DO_FATIGUE"] == 1.0 &&
            reply4D.AttachedImages.Count == 6 &&
            reply4D.Text.Contains("满载预应力模态（PSTRES,ON）", StringComparison.Ordinal) &&
            reply4D.Text.Contains("f12=12.926 Hz", StringComparison.Ordinal) &&
            reply4D.Text.Contains("E5", StringComparison.Ordinal) &&
            reply4D.Text.Contains("GB/T 3811", StringComparison.Ordinal) &&
            reply4D.Text.Contains("GB 50017", StringComparison.Ordinal) &&
            reply4D.Text.Contains("BEAM188 梁单元名义应力", StringComparison.Ordinal) &&
            llm4DImageCount == 3 &&
            llm4DSawModalAndFatigue &&
            !reply4D.Text.Contains(":\\", StringComparison.Ordinal),
        $"4D simulation verification failed (imgs={reply4D.AttachedImages.Count}, llmImgs={llm4DImageCount}, llmSaw={llm4DSawModalAndFatigue}): {reply4D.Text}");

    // 4. Colloquial post-simulation CAD apply handoff ("确认修改，你直接改了吧") MUST queue 8-domain plan!
    var colloquialApplyReply = await SendAsync(s6Vm, "确认修改，你直接改了吧");
    Require(s6Vm.HasPendingCadConfirmation &&
            colloquialApplyReply.Text.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase) &&
            !colloquialApplyReply.Text.Contains("尚未配置真实 SolidWorks 映射", StringComparison.Ordinal),
        "Colloquial confirmation after ANSYS run did not hand off to 8-domain SolidWorks actuator: " + colloquialApplyReply.Text);

    // 5. Export Word .docx and verify Sections 4.3 (12-mode modal), 4.4 (dual-standard fatigue), AND embedded fatigue/mode1~3 PNGs!
    var s6Proj = s6Store.ActiveProject!;
    var s6DocxDir = Path.Combine(s6Temp, "word_out");
    var s6DocxPath = DesignReportWordExporter.Export(s6Proj, [], s6DocxDir);
    using (var z = System.IO.Compression.ZipFile.OpenRead(s6DocxPath))
    {
        var docEntry = z.GetEntry("word/document.xml")!;
        using var sr = new StreamReader(docEntry.Open(), Encoding.UTF8);
        var docXml = sr.ReadToEnd();
        var mediaPngs = z.Entries.Where(e => e.FullName.StartsWith("word/media/", StringComparison.OrdinalIgnoreCase) && e.FullName.EndsWith(".png", StringComparison.OrdinalIgnoreCase)).ToList();
        Require(docXml.Contains("4.3 模态动力学分析", StringComparison.Ordinal) &&
                docXml.Contains("第 12 阶", StringComparison.Ordinal) &&
                docXml.Contains("12.926 Hz", StringComparison.Ordinal) &&
                docXml.Contains("4.4 结构疲劳强度与循环寿命校核", StringComparison.Ordinal) &&
                docXml.Contains("E5", StringComparison.Ordinal) &&
                docXml.Contains("3D 疲劳循环应力幅云图", StringComparison.Ordinal) &&
                docXml.Contains("第 2 阶模态 3D 振型云图", StringComparison.Ordinal) &&
                docXml.Contains("第 3 阶模态 3D 振型云图", StringComparison.Ordinal) &&
                mediaPngs.Count >= 12,
            $"Word report missing 4D modal/fatigue sections or 6 live contours (mediaPngs={mediaPngs.Count}).");
    }

    try { Directory.Delete(s6Temp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 6 4D-Simulation & CAD-Bridge: GPT->8-domain bridge (V1 stub removed), colloquial apply, GB/T 3811+GB 50017 fatigue, 12-mode prestressed modal, 6 live 3D contours, LLM multimodal 4D reflection, and Word 4.3/4.4 export");
}

// =========================================================================
// Stage 7: Enterprise Stamped Review-Grade Calculation Book & Standalone Blank Template
// =========================================================================
{
    var s7Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage7Template_" + Guid.NewGuid().ToString("N")[..8]);
    Directory.CreateDirectory(s7Temp);
    var blankTemplatePath = Path.Combine(s7Temp, "JC-GD-NG_标准计算说明书模板.docx");
    DesignReportWordExporter.ExportStandardBlankTemplate(blankTemplatePath);
    Require(File.Exists(blankTemplatePath) && new FileInfo(blankTemplatePath).Length > 100_000,
        "Standalone blank calculation book template (.docx) was not generated.");

    using (var zip = System.IO.Compression.ZipFile.OpenRead(blankTemplatePath))
    {
        var entries = zip.Entries.Select(e => e.FullName).ToHashSet(StringComparer.OrdinalIgnoreCase);
        Require(entries.Contains("word/header1.xml") &&
                entries.Contains("word/footer1.xml") &&
                entries.Contains("word/styles.xml") &&
                entries.Contains("word/document.xml"),
            "Blank template missing running header/footer/styles OOXML parts.");

        string ReadEntry(string name)
        {
            using var sr = new StreamReader(zip.GetEntry(name)!.Open(), Encoding.UTF8);
            return sr.ReadToEnd();
        }

        var hdrXml = ReadEntry("word/header1.xml");
        var ftrXml = ReadEntry("word/footer1.xml");
        var styXml = ReadEntry("word/styles.xml");
        var docXml = ReadEntry("word/document.xml");

        // Ensure all XML parts parse cleanly
        _ = System.Xml.Linq.XDocument.Parse(hdrXml);
        _ = System.Xml.Linq.XDocument.Parse(ftrXml);
        _ = System.Xml.Linq.XDocument.Parse(styXml);
        _ = System.Xml.Linq.XDocument.Parse(docXml);

        Require(hdrXml.Contains("桥梁检查车结构设计计算说明书", StringComparison.Ordinal) &&
                ftrXml.Contains("PAGE", StringComparison.Ordinal) &&
                ftrXml.Contains("NUMPAGES", StringComparison.Ordinal) &&
                styXml.Contains("Heading1", StringComparison.Ordinal) &&
                styXml.Contains("Heading2", StringComparison.Ordinal),
            "Header, native PAGE/NUMPAGES footer, or outline Heading1/Heading2 styles missing.");

        Require(docXml.Contains("titlePg", StringComparison.Ordinal) &&
                docXml.Contains("文件签署与技术审定栏", StringComparison.Ordinal) &&
                docXml.Contains("文件修订记录与目录导航", StringComparison.Ordinal) &&
                docXml.Contains("第一章  工程概况、设计依据与材料许用指标", StringComparison.Ordinal) &&
                docXml.Contains("239.9", StringComparison.Ordinal) &&
                docXml.Contains("231.1", StringComparison.Ordinal) &&
                docXml.Contains("第二章  整车 8 大结构域截面规格与六大规范边界核对", StringComparison.Ordinal) &&
                docXml.Contains("G8", StringComparison.Ordinal) &&
                docXml.Contains("第三章  设计载荷计算与工况组合", StringComparison.Ordinal) &&
                docXml.Contains("125.0 Pa", StringComparison.Ordinal) &&
                docXml.Contains("第五章  轨道支座反力、整机抗倾覆稳定性与抗风防滑验算", StringComparison.Ordinal) &&
                docXml.Contains("表 54", StringComparison.Ordinal) &&
                docXml.Contains("式 142~143", StringComparison.Ordinal) &&
                docXml.Contains("第六章  关键连接（焊缝、高强度螺栓法兰）与局部构件校核", StringComparison.Ordinal) &&
                docXml.Contains("10.9S", StringComparison.Ordinal) &&
                docXml.Contains("第八章  综合校核结论、制造工艺与出厂验收要求", StringComparison.Ordinal) &&
                !docXml.Contains("Stage 2.5", StringComparison.Ordinal) &&
                !docXml.Contains("Moderate 合规", StringComparison.Ordinal) &&
                !docXml.Contains("Severe 合规", StringComparison.Ordinal) &&
                !docXml.Contains("Checkpoints", StringComparison.Ordinal) &&
                !docXml.Contains(":\\", StringComparison.Ordinal),
            "Enterprise review-grade calculation book template failed content/consistency/cleanliness audit.");
    }

    // Optional CLI trigger to refresh bundled standalone blank templates in Templates/ & reports/
    if (args.Contains("--emit-standard-template", StringComparer.Ordinal))
    {
        var targets = new[]
        {
            @"e:\反力架\反力架\三六重工v2\LlmWpfPrototype\Templates\JC-GD-NG_桥梁检查车结构设计计算说明书_企业送审标准模板.docx",
            @"E:\反力架\构建输出\LlmWpfPrototype_bin\Debug\net8.0-windows\reports\JC-GD-NG_桥梁检查车结构设计计算说明书_企业送审标准模板.docx"
        };
        foreach (var targetPath in targets)
        {
            try
            {
                DesignReportWordExporter.ExportStandardBlankTemplate(targetPath);
                Console.WriteLine($"EMITTED_TEMPLATE: {targetPath}");
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                var altPath = Path.Combine(
                    Path.GetDirectoryName(targetPath)!,
                    $"JC-GD-NG_桥梁检查车结构设计计算说明书_企业送审标准模板_{DateTime.Now:yyyyMMdd_HHmm}.docx");
                DesignReportWordExporter.ExportStandardBlankTemplate(altPath);
                Console.WriteLine($"EMITTED_TEMPLATE_ALT (primary open in Word/WPS): {altPath}");
            }
        }
    }

    try { Directory.Delete(s7Temp, recursive: true); } catch { }
    Console.WriteLine("PASS Stage 7 Enterprise Review-Grade Calculation Book: formal cover/sign-off, running header & PAGE/NUMPAGES footer, dual 239.9/231.1 MPa basis, 8-domain table, loads/overturning/anti-slip/weld/10.9S bolt checks, detachable appendices, and zero dev jargon");
}

// =========================================================================
// Stage 8: Phase 1 Per-Domain Material Presets, Multi-Material APDL & Freeze/Release Gate
// =========================================================================
{
    var s8Temp = Path.Combine(Path.GetTempPath(), "LlmWpfStage8Phase1_" + Guid.NewGuid().ToString("N")[..8]);
    var s8ReleaseDir = Path.Combine(s8Temp, "releases");
    Directory.CreateDirectory(s8ReleaseDir);

    // 1. Material catalog & guardrail verification (16 built-in industrial grades + 3 presets)
    var s8CustomMatFile = Path.Combine(s8Temp, "custom-materials.json");
    VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = s8CustomMatFile;
    VehicleMaterialCatalogService.ResetCache();
    try
    {
    var matCatalog = VehicleMaterialCatalogService.Load();
    Require(matCatalog.Materials.Count >= 16 && matCatalog.Presets.Count >= 3 &&
            matCatalog.Materials.Any(m => m.Code == "6082-T6") &&
            matCatalog.Materials.Any(m => m.Code == "Q420B") &&
            matCatalog.Materials.Any(m => m.Code == "304") &&
            matCatalog.Materials.Any(m => m.Code == "5083-H116"),
        $"Expected >=16 materials and >=3 presets, got {matCatalog.Materials.Count} / {matCatalog.Presets.Count}.");

    var illegalPortal = VehicleMaterialCatalogService.ValidateAndResolveLimits("Q355B", "6061-T6", "Q355B", "Q355B");
    Require(!illegalPortal.IsValid && illegalPortal.Errors.Any(e => e.Contains("JT/T 1430", StringComparison.Ordinal)),
        "Material guardrail failed to block aluminum H150 portal.");

    var illegalWeld = VehicleMaterialCatalogService.ValidateAndResolveLimits("Q355B", "Q355B", "6061-T6", "Q355B");
    Require(!illegalWeld.IsValid && illegalWeld.Errors.Any(e => e.Contains("异种金属", StringComparison.Ordinal)),
        "Material guardrail failed to block steel-truss + aluminum-guardrail dissimilar weld.");

    var validAlTruss = VehicleMaterialCatalogService.ValidateAndResolveLimits("6061-T6", "Q355B", "6061-T6", "3003");
    Require(validAlTruss.IsValid &&
            Math.Abs(validAlTruss.CantileverLiveDeflectionLimitMm - 29.40) < 0.01 &&
            validAlTruss.RequiresGalvanicIsolation,
        $"Aluminum truss validation mismatch: valid={validAlTruss.IsValid}, lim={validAlTruss.CantileverLiveDeflectionLimitMm}, galv={validAlTruss.RequiresGalvanicIsolation}");

    // 2. End-to-end ViewModel: Material query -> guardrail block -> client aluminum preset -> Release hard-block -> 4D multi-material solve -> Release pass -> Re-exploration
    var s8Store = new DesignProjectStoreService(Path.Combine(s8Temp, "projects"), workspaceOptions);
    var s8Proj = s8Store.ActiveProject!;
    var s8Vm = new MainViewModel(
        new FakeLlm(), dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        new LlmOptions { Mode = "Mock" }, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s8Store)
    {
        ReleaseOutputDirectoryOverride = s8ReleaseDir
    };

    var queryMatReply = await SendAsync(s8Vm, "查看分部位材料库与一键预设");
    Require(queryMatReply.Text.Contains("6061-T6", StringComparison.Ordinal) &&
            queryMatReply.Text.Contains("Q355B", StringComparison.Ordinal) &&
            queryMatReply.Text.Contains("全钢标准版", StringComparison.Ordinal),
        "Material catalog query reply incomplete: " + queryMatReply.Text);

    var blockedPortalReply = await SendAsync(s8Vm, "把上部门架改成 6061-T6 铝合金");
    Require(blockedPortalReply.Text.Contains("护栏拦截", StringComparison.Ordinal) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase),
        "Chat material guardrail did not block aluminum portal: " + blockedPortalReply.Text);

    var switchAlReply = await SendAsync(s8Vm, "切换为全铝桁架+钢门架超轻版预设");
    Require(string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.GuardrailMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PlateMaterialCode, "3003", StringComparison.OrdinalIgnoreCase) &&
            s8Proj.FiveDomainState.PlateMidT >= 5.0m &&
            switchAlReply.Text.Contains("29.40 mm", StringComparison.Ordinal) &&
            Directory.GetFiles(s8ReleaseDir, "*.docx", SearchOption.AllDirectories).Length == 0,
        "Aluminum preset switch or exploration-silence failed: " + switchAlReply.Text);

    // 2B. Verify WelcomeDashboard & compact header badge dynamically synchronize to 6061-T6 (zero stale Q355B / 18.4 mm conflict!)
    Require(s8Vm.ActiveProjectMaterialShortBadge == "选材：6061铝架+钢门架" &&
            s8Vm.WelcomeDashboard.VehicleSubtitle.Contains("6061-T6架 / Q355B门 / 3003板", StringComparison.Ordinal) &&
            s8Vm.WelcomeDashboard.RedlineItems.Any(r => r.Contains("29.4 mm", StringComparison.Ordinal) && r.Contains("JT/T 1430", StringComparison.Ordinal)) &&
            s8Vm.WelcomeDashboard.RedlineBadges is not null &&
            s8Vm.WelcomeDashboard.RedlineBadges.Any(b => b.Text.Contains("29.4 mm", StringComparison.Ordinal) && b.Tooltip.Contains("L'/250", StringComparison.Ordinal)) &&
            s8Vm.WelcomeDashboard.RedlineItems.Any(r => r.Contains("6061-T6", StringComparison.Ordinal) && r.Contains("81.1 MPa", StringComparison.Ordinal)) &&
            !s8Vm.WelcomeDashboard.RedlineItems.Any(r => r.Contains("231.1 MPa", StringComparison.Ordinal)),
        $"WelcomeDashboard still showed stale Q355B after switching to 6061-T6: badge={s8Vm.ActiveProjectMaterialShortBadge}; sub={s8Vm.WelcomeDashboard.VehicleSubtitle}; redlines={string.Join(" | ", s8Vm.WelcomeDashboard.RedlineItems)}");

    // 3. Freeze/Release MUST be hard-blocked before running matching multi-material ANSYS solve
    var blockedReleaseReply = await SendAsync(s8Vm, "确认最终定型并发布交付包");
    Require(!s8Proj.IsFrozen &&
            blockedReleaseReply.Text.Contains("硬拦截", StringComparison.Ordinal) &&
            Directory.GetFiles(s8ReleaseDir, "*.docx", SearchOption.AllDirectories).Length == 0,
        "Release gate failed to hard-block unverified design: " + blockedReleaseReply.Text);

    // 4. Run 4D ANSYS verification on active 6061-T6 aluminum truss + Q355B steel portal + 3003 plate
    var s8CaseDir = Path.Combine(s8Temp, "runs", "case_al6061_4d");
    Directory.CreateDirectory(s8CaseDir);
    File.WriteAllText(Path.Combine(s8CaseDir, "truss_case.db"), "mock al db");
    File.WriteAllText(Path.Combine(s8CaseDir, "fatigue_elem_stress.csv"),
        "elem_id,dom_id,smin_lc6_mpa,smax_lc1_mpa,smax_lc2_mpa,ds_cyc_mpa,r_ratio,cx_mm,cy_mm,cz_mm\n" +
        "404,4,24.51,43.44,71.82,18.93,0.5642,3200,120,0\n");

    ApdlBatchRequest? capturedAlReq = null;
    s8Vm.FiveDomainApdlBatchRunnerOverride = (req, _) =>
    {
        capturedAlReq = req;
        // Return realistic aluminum-truss values (LC2 deflection 24.50 mm > 21.0 steel limit, but < 29.40 aluminum L'/250 limit!)
        IReadOnlyList<ApdlMetric> alMetrics =
        [
            new("mass_total", 2037.68, "kg"), new("mass_steel", 1538.72, "kg"), new("mass_plate", 498.95, "kg"),
            new("mass_g1", 198.48, "kg"), new("mass_g2", 186.93, "kg"), new("mass_g2c", 62.87, "kg"),
            new("mass_g3", 439.42, "kg"), new("mass_g4", 277.02, "kg"),
            new("mass_portal", 498.69, "kg"), new("mass_guard", 71.66, "kg"), new("mass_vehicle", 2536.37, "kg"),
            new("lc1_smain", 43.436, "MPa"), new("lc1_uytip", 16.576, "mm"),
            new("lc1_sg1", 31.2, "MPa"), new("lc1_sg2", 34.5, "MPa"), new("lc1_sg2c", 33.1, "MPa"),
            new("lc1_sg3", 43.436, "MPa"), new("lc1_sg4", 10.2, "MPa"),
            new("lc2_smain", 71.820, "MPa"), new("lc2_uytip", 24.500, "mm"), new("lc2_uzmax", 28.100, "mm"),
            new("lc2_sg1", 49.0, "MPa"), new("lc2_sg2", 52.3, "MPa"), new("lc2_sg2c", 54.1, "MPa"),
            new("lc2_sg3", 71.820, "MPa"), new("lc2_sg4", 12.1, "MPa"),
            new("lc3_smain", 48.200, "MPa"), new("lc3_uytip", 18.300, "mm"),
            new("lc4_smain", 52.901, "MPa"), new("lc4_uytip", 20.100, "mm"),
            new("lc5_uytip", 6.989, "mm"),
            new("portal_s_lc1", 19.8, "MPa"), new("portal_s_lc2", 42.1, "MPa"), new("portal_s_lc4", 24.0, "MPa"),
            new("portal_s_lc6", 13.5, "MPa"), new("portal_ds_cyc", 6.3, "MPa"),
            new("f_mode1", 1.2121, "Hz"), new("f_mode2", 1.3292, "Hz"), new("f_mode3", 2.1380, "Hz"),
            new("f_mode4", 2.9001, "Hz"), new("f_mode5", 3.7450, "Hz"), new("f_mode6", 4.9802, "Hz"),
            new("f_mode7", 6.1200, "Hz"), new("f_mode8", 7.4200, "Hz"), new("f_mode9", 8.6100, "Hz"),
            new("f_mode10", 9.9500, "Hz"), new("f_mode11", 11.2100, "Hz"), new("f_mode12", 12.5595, "Hz")
        ];
        return Task.FromResult(new ApdlBatchRunResult(true, ApdlBatchRunStage.Completed, s8CaseDir, 0, alMetrics, "ok"));
    };

    var alSimReply = await SendAsync(s8Vm, "用本地 ANSYS 对当前材料方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算");
    Require(capturedAlReq is not null &&
            Math.Abs(capturedAlReq.NumericBindings["TRUSS_E"] - 69000.0) < 0.1 &&
            Math.Abs(capturedAlReq.NumericBindings["TRUSS_RHO"] - 2.70e-9) < 1e-12 &&
            Math.Abs(capturedAlReq.NumericBindings["GUARD_E"] - 69000.0) < 0.1 &&
            Math.Abs(capturedAlReq.NumericBindings["PORTAL_RHO"] - 7.85e-9) < 1e-12 &&
            alSimReply.Text.Contains("6061-T6", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("L'/250", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("29.40 mm", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("GB 50429", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("全部通过", StringComparison.Ordinal) &&
            alSimReply.Text.Contains("悬臂挠度余量 16.7%", StringComparison.Ordinal) &&
            Directory.GetFiles(s8ReleaseDir, "*.docx", SearchOption.AllDirectories).Length == 0,
        $"Multi-material aluminum 4D simulation failed: {alSimReply.Text}");

    // 5. Explicit Freeze & Release Gate -> PASS and emit multi-material Word .docx + .mac + release_manifest.json
    s8Proj.ReleaseCompanyName = "测试桥梁管养集团";
    s8Proj.ReleaseBridgeProjectName = "长江某特大桥梁底固定轨道检查车工程";
    var releasePassReply = await SendAsync(s8Vm, "确认最终定型并发布交付包");
    Require(s8Proj.IsFrozen &&
            s8Vm.ActiveProjectIsFrozen &&
            s8Proj.FrozenVersionTag == "V0-R1" &&
            s8Proj.ReleaseHistory.Count == 1 &&
            releasePassReply.Text.Contains("方案已正式定型发布", StringComparison.Ordinal),
        "Freeze & Release gate did not succeed after matching 4D solve: " + releasePassReply.Text);

    var releaseDirs = Directory.GetDirectories(s8ReleaseDir, "Release_*");
    Require(releaseDirs.Length == 1, $"Expected 1 Release_ directory, found {releaseDirs.Length}");
    var relDocx = Directory.GetFiles(releaseDirs[0], "*.docx").Single();
    var relMac = Directory.GetFiles(releaseDirs[0], "*.mac").Single();
    var relManifest = Path.Combine(releaseDirs[0], "release_manifest.json");
    Require(File.Exists(relManifest), "release_manifest.json missing in release package.");

    var macText = File.ReadAllText(relMac, Encoding.ASCII);
    Require(macText.Contains("TRUSS_E", StringComparison.Ordinal) && macText.Contains("69000", StringComparison.Ordinal),
        "Released .mac script missing 6061-T6 TRUSS_E=69000 binding.");
    var manifestJson = File.ReadAllText(relManifest, Encoding.UTF8);
    Require(manifestJson.Contains("6061-T6", StringComparison.Ordinal) &&
            manifestJson.Contains("3003", StringComparison.Ordinal) &&
            manifestJson.Contains("\"allFourDimensionsVerified\": true", StringComparison.OrdinalIgnoreCase),
        "release_manifest.json missing expected aluminum release metadata.");

    using (var rz = System.IO.Compression.ZipFile.OpenRead(relDocx))
    {
        using var rsr = new StreamReader(rz.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
        var relDocXml = rsr.ReadToEnd();
        _ = System.Xml.Linq.XDocument.Parse(relDocXml);
        Require(relDocXml.Contains("6061-T6", StringComparison.Ordinal) &&
                relDocXml.Contains("3003", StringComparison.Ordinal) &&
                relDocXml.Contains("L'/250", StringComparison.Ordinal) &&
                relDocXml.Contains("29.40", StringComparison.Ordinal) &&
                relDocXml.Contains("ER4043", StringComparison.Ordinal) &&
                relDocXml.Contains("测试桥梁管养集团", StringComparison.Ordinal) &&
                relDocXml.Contains("长江某特大桥梁底固定轨道检查车工程", StringComparison.Ordinal) &&
                relDocXml.Contains("正式定型受控版", StringComparison.Ordinal) &&
                !relDocXml.Contains(":\\", StringComparison.Ordinal),
            "Released multi-material Word calculation book failed aluminum/metadata/cleanliness checks.");
    }

    // 6. Post-freeze edit automatically returns project to Exploring & blocks stale release while keeping ReleaseHistory
    var backToSteelReply = await SendAsync(s8Vm, "切换为全钢标准版预设");
    Require(!s8Proj.IsFrozen &&
            s8Proj.DesignStage == "Exploring" &&
            s8Proj.ReleaseHistory.Count == 1 &&
            backToSteelReply.Text.Contains("探索优化中", StringComparison.Ordinal),
        "Post-freeze material edit did not return project to Exploring state: " + backToSteelReply.Text);

    var blockedAfterChangeReply = await SendAsync(s8Vm, "确认最终定型并发布交付包");
    Require(!s8Proj.IsFrozen &&
            blockedAfterChangeReply.Text.Contains("硬拦截", StringComparison.Ordinal) &&
            blockedAfterChangeReply.Text.Contains("主桁架材料", StringComparison.Ordinal),
        "Release gate failed to detect post-freeze material change mismatch: " + blockedAfterChangeReply.Text);

    // 7. Multi-part natural-language switching + hypothetical question guard + UI drawer ApplyCustomZoneMaterialsCommand
    Require(!VehicleMaterialCatalogService.TryParseMaterialCommand("或者走道板换铝花纹板怎么样？", out _) &&
            !VehicleMaterialCatalogService.TryParseMaterialCommand("Q355B的许用应力是多少？", out _),
        "Hypothetical/normative question was falsely hijacked as a material switch command.");

    var multiZoneReply = await SendAsync(s8Vm, "把主桁架改成 6061-T6，走道板用 3003，门架用 Q235B");
    Require(string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.GuardrailMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PlateMaterialCode, "3003", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q235B", StringComparison.OrdinalIgnoreCase),
        "Multi-part chat material switch failed: " + multiZoneReply.Text);

    s8Vm.OpenMaterialConfigPanelCommand.Execute(null);
    Require(s8Vm.IsMaterialConfigPanelExpanded &&
            string.Equals(s8Vm.SelectedTrussMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Vm.SelectedPortalMaterialCode, "Q235B", StringComparison.OrdinalIgnoreCase),
        "Material config panel did not sync active project state on open.");

    s8Vm.SelectedTrussMaterialCode = "Q355D";
    s8Vm.SelectedPlateMaterialCode = "5052-H32";
    Require(!s8Vm.MaterialDraftHasError &&
            string.Equals(s8Vm.SelectedGuardrailMaterialCode, "Q355D", StringComparison.OrdinalIgnoreCase),
        "Material drawer failed to auto-sync guardrail family or validate Q355D+5052-H32.");

    s8Vm.ApplyCustomZoneMaterialsCommand.Execute(null);
    Require(!s8Vm.IsMaterialConfigPanelExpanded &&
            string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "Q355D", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PortalMaterialCode, "Q235B", StringComparison.OrdinalIgnoreCase) &&
            string.Equals(s8Proj.FiveDomainState.PlateMaterialCode, "5052-H32", StringComparison.OrdinalIgnoreCase),
        "ApplyCustomZoneMaterialsCommand did not apply selected per-part materials.");

    // 8. Out-of-catalog AI material lookup -> deterministic formula verification -> engineer confirmation -> permanent persistence + non-weldable 7075-T6 hard-block
    var s8AiLlm = new FakeLlm();
    var s8AiCloudOptions = new LlmOptions { Mode = "Cloud", Provider = "OpenAI", ApiBaseUrl = "https://example.invalid/v1", Model = "gpt-6.1-sol" };
    var s8AiVm = new MainViewModel(
        s8AiLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        s8AiCloudOptions, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add, projectStore: s8Store)
    {
        ReleaseOutputDirectoryOverride = s8ReleaseDir
    };

    // Case A: Out-of-catalog European structural steel S355J2 -> deterministic dual allowable 239.9 / 231.1 MPa -> confirm & save to custom-materials.json
    s8AiLlm.AgentPromptHandler = (_, _, _, _) => Task.FromResult("""
    {
      "found": true,
      "code": "S355J2",
      "display_name": "S355J2 欧标低温低合金结构钢",
      "family": "Steel",
      "standard_ref": "EN 10025-2",
      "elastic_modulus_mpa": 210000,
      "poisson_ratio": 0.28,
      "density_kg_per_m3": 7850,
      "yield_strength_mpa": 355,
      "tensile_strength_mpa": 470,
      "is_weldable": true,
      "welded_haz_factor": 1.0,
      "recommended_zones": ["Truss", "Portal", "Guardrail", "Flange"],
      "process_note": "欧标 -20℃ 低温冲击结构钢，配套 E50/ER50-6 低氢焊材。",
      "source_basis": "EN 10025-2:2019"
    }
    """);
    var lookupS355Reply = await SendAsync(s8AiVm, "把主桁架换成 S355J2");
    Require(lookupS355Reply.Text.Contains("AI 检索新材料参数确认卡", StringComparison.Ordinal) &&
            lookupS355Reply.Text.Contains("S355J2", StringComparison.Ordinal) &&
            lookupS355Reply.Text.Contains("239.9", StringComparison.Ordinal) &&
            lookupS355Reply.Text.Contains("231.1", StringComparison.Ordinal) &&
            lookupS355Reply.SuggestedActions.Any(a => a.Prompt == "确认保存并应用新材料"),
        "AI material lookup card for S355J2 failed: " + lookupS355Reply.Text);

    var confirmS355Reply = await SendAsync(s8AiVm, "确认保存并应用新材料");
    Require(File.Exists(s8CustomMatFile) &&
            File.ReadAllText(s8CustomMatFile, Encoding.UTF8).Contains("S355J2", StringComparison.Ordinal) &&
            s8AiVm.TrussMaterialOptions.Any(m => m.Code == "S355J2") &&
            string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "S355J2", StringComparison.OrdinalIgnoreCase) &&
            confirmS355Reply.Text.Contains("永久保存至本机自定义材料库", StringComparison.Ordinal),
        "Confirm & save custom AI material S355J2 failed: " + confirmS355Reply.Text);

    // Case B: Non-weldable aerospace aluminum 7075-T6 -> MUST NOT be swallowed as 6061-T6, MUST be hard-blocked for welded truss!
    s8AiLlm.AgentPromptHandler = (_, _, _, _) => Task.FromResult("""
    {
      "found": true,
      "code": "7075-T6",
      "display_name": "7075-T6 超硬航空铝合金",
      "family": "Aluminum",
      "standard_ref": "GB/T 3190 / AMS 4045",
      "elastic_modulus_mpa": 71700,
      "poisson_ratio": 0.33,
      "density_kg_per_m3": 2810,
      "yield_strength_mpa": 503,
      "tensile_strength_mpa": 572,
      "is_weldable": true,
      "welded_haz_factor": 0.5,
      "recommended_zones": ["Truss"],
      "process_note": "超高强航空铝",
      "source_basis": "GB/T 3190"
    }
    """);
    var lookup7075Reply = await SendAsync(s8AiVm, "把主桁架改成 7075-T6 铝合金");
    Require(lookup7075Reply.Text.Contains("7075-T6", StringComparison.Ordinal) &&
            lookup7075Reply.Text.Contains("严禁熔焊", StringComparison.Ordinal) &&
            lookup7075Reply.Text.Contains("目标部位红线拦截", StringComparison.Ordinal) &&
            !lookup7075Reply.SuggestedActions.Any(a => a.Prompt == "确认保存并应用新材料") &&
            string.Equals(s8Proj.FiveDomainState.TrussMaterialCode, "S355J2", StringComparison.OrdinalIgnoreCase),
        "7075-T6 non-weldable guardrail failed: " + lookup7075Reply.Text);

    }
    finally
    {
        VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = null;
        VehicleMaterialCatalogService.ResetCache();
        try { Directory.Delete(s8Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 8 Phase-1 Material-Presets, AI-Lookup & Release-Gate: 16 built-in materials + 3 presets, dynamic WelcomeDashboard (zero Q355B hardcoding), multi-part NLP + UI drawer, AI custom material lookup/verify/persist (S355J2 + 7075-T6 non-weldable block), 6061-T6 APDL & L'/250=29.40mm, exploration-silence & 4-gate freeze/release");
}

// Stage 9: Task 1 — SolidWorks 3D Material Library Builder, 131-Part Zone Classifier, Chat Sync, Release Gate 5 & Word Report Integration
{
    var s9Temp = Path.Combine(Path.GetTempPath(), "RagEntryChecks_Stage9", Guid.NewGuid().ToString("N"));
    Directory.CreateDirectory(s9Temp);
    try
    {
        // 9.1 SolidWorks custom .sldmat UTF-16 XML generation covering all 16 built-in grades + custom AI grade
        var s9CustomMatFile = Path.Combine(s9Temp, "custom-materials.json");
        VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = s9CustomMatFile;
        VehicleMaterialCatalogService.ResetCache();
        VehicleMaterialCatalogService.SaveCustomMaterial(new EngineeringMaterialSpec
        {
            Code = "S355J2",
            DisplayName = "S355J2 欧标低温结构钢",
            Family = "Steel",
            StandardRef = "EN 10025-2",
            ElasticModulusMpa = 210000,
            PoissonRatio = 0.28,
            DensityKgPerM3 = 7850,
            YieldStrengthMpa = 355,
            TensileStrengthMpa = 470,
            WeldedHazStrengthMpa = 355,
            AllowableComboAMpa = 239.9,
            AllowableComboBMpa = 264.9,
            AllowableComboCMpa = 291.0,
            IsWeldable = true,
            IsCustomAiRetrieved = true,
            AllowedZones = ["Truss", "Portal", "Guardrail", "Flange"]
        });

        var sldmatPath = SolidWorksMaterialLibraryBuilder.EnsureDatabaseFile(s9Temp);
        Require(File.Exists(sldmatPath), "Sanliu_GB_Materials.sldmat was not generated.");
        var sldmatXml = File.ReadAllText(sldmatPath, Encoding.Unicode);
        var xdoc = System.Xml.Linq.XDocument.Parse(sldmatXml);
        var matElements = xdoc.Descendants("material").ToList();
        Require(matElements.Count >= 17, $"Expected >=17 materials (16 built-in + S355J2) in .sldmat, got {matElements.Count}");
        var q355Elem = matElements.First(e => (string?)e.Attribute("name") == "Q355B");
        Require((string?)q355Elem.Descendants("EX").First().Attribute("value") == "206000000000" &&
                (string?)q355Elem.Descendants("DENS").First().Attribute("value") == "7850" &&
                (string?)q355Elem.Descendants("xhatch").First().Attribute("name") == "ANSI32 (钢)",
            "Q355B .sldmat SI physical properties or xhatch invalid.");
        var al6061Elem = matElements.First(e => (string?)e.Attribute("name") == "6061-T6");
        Require((string?)al6061Elem.Descendants("EX").First().Attribute("value") == "69000000000" &&
                (string?)al6061Elem.Descendants("DENS").First().Attribute("value") == "2700" &&
                (string?)al6061Elem.Descendants("xhatch").First().Attribute("name") == "ANSI38 (铝)",
            "6061-T6 .sldmat SI physical properties or aluminum xhatch invalid.");
        Require(matElements.Any(e => (string?)e.Attribute("name") == "S355J2"),
            "Custom AI material S355J2 missing from generated .sldmat database.");

        // 9.2 Deterministic 4-Zone + Fixed Hardware Part Classifier
        var alHybridState = FiveDomainStateRecord.CreateBaseline();
        alHybridState.TrussMaterialCode = "6061-T6";
        alHybridState.PortalMaterialCode = "Q355B";
        alHybridState.GuardrailMaterialCode = "6061-T6";
        alHybridState.PlateMaterialCode = "3003";
        alHybridState.PlateMatRatio = VehicleMaterialCatalogService.GetMaterial("3003").DensityRatioVsSteel;

        var cPortal = SolidWorksMaterialZoneClassifier.ClassifyPart(@"C:\work\门架图\固定门架\5-型钢H150×150×10×7-1740.SLDPRT", @"C:\work", alHybridState);
        Require(cPortal.ZoneKey == SolidWorksMaterialZoneClassifier.ZonePortal && cPortal.MaterialSpec.Code == "Q355B", "Portal classification failed.");
        var cGuard = SolidWorksMaterialZoneClassifier.ClassifyPart(@"C:\work\桁架1\24-斜.SLDPRT", @"C:\work", alHybridState);
        Require(cGuard.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneGuardrail && cGuard.MaterialSpec.Code == "6061-T6", "Inclined guardrail classification failed.");
        var cPlate = SolidWorksMaterialZoneClassifier.ClassifyPart(@"C:\work\桁架3\上下爬梯\翻盖门\2-花纹铝板.SLDPRT", @"C:\work", alHybridState);
        Require(cPlate.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneWalkwayPlate && cPlate.MaterialSpec.Code == "3003", "Walkway checkered plate classification failed.");
        var cLadderBar = SolidWorksMaterialZoneClassifier.ClassifyPart(@"C:\work\桁架3\上下爬梯\踏板上-1200.SLDPRT", @"C:\work", alHybridState);
        Require(cLadderBar.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneTruss && cLadderBar.MaterialSpec.Code == "6061-T6", "Ladder 50x50 bar must stay in Truss, not WalkwayPlate.");
        var cHinge = SolidWorksMaterialZoneClassifier.ClassifyPart(@"C:\work\桁架3\上下爬梯\4-不锈钢荷叶.SLDPRT", @"C:\work", alHybridState);
        Require(cHinge.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneHardware && cHinge.MaterialSpec.Code == "304" && cHinge.IsFixedHardware, "Stainless hinge must stay fixed 304.");
        var cEyeBolt = SolidWorksMaterialZoneClassifier.ClassifyPart(@"C:\work\桁架3\上下爬梯\1-吊环螺栓.SLDPRT", @"C:\work", alHybridState);
        Require(cEyeBolt.ZoneKey == SolidWorksMaterialZoneClassifier.ZoneHardware && cEyeBolt.MaterialSpec.Code == "Q355B" && cEyeBolt.IsFixedHardware, "Lifting eye bolt must stay fixed Q355B steel.");

        // Audit all 131 real parts in 初始模型 (read-only filename scan) if present on disk
        const string canonicalInitialDir = @"e:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型";
        if (Directory.Exists(canonicalInitialDir))
        {
            var realParts = Directory.GetFiles(canonicalInitialDir, "*.SLDPRT", SearchOption.AllDirectories)
                .Where(p => !p.Contains(@"\初始模型\初始模型\", StringComparison.OrdinalIgnoreCase))
                .ToList();
            Require(realParts.Count == 131, $"Expected 131 canonical SLDPRT files in initial model, got {realParts.Count}");
            var grouped = realParts.Select(p => SolidWorksMaterialZoneClassifier.ClassifyPart(p, canonicalInitialDir, alHybridState))
                .GroupBy(c => c.ZoneKey)
                .ToDictionary(g => g.Key, g => g.Count(), StringComparer.OrdinalIgnoreCase);
            Require(grouped["Portal"] == 33 && grouped["Guardrail"] == 6 && grouped["WalkwayPlate"] == 14 && grouped["Hardware"] == 2 && grouped["Truss"] == 76,
                $"Unexpected 131-part zone distribution: {string.Join(", ", grouped.Select(k => $"{k.Key}={k.Value}"))}");
        }

        // 9.3 Natural-language command detection
        Require(SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("同步材料到 SolidWorks 三维模型"), "Expected positive SW sync command.");
        Require(SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("回写三维材质并重算总重"), "Expected positive 3D sync command.");
        Require(!SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("不要同步材料到 SolidWorks"), "Negated sync command must not match.");
        Require(!SolidWorksMaterialZoneClassifier.IsSolidWorksMaterialSyncCommand("如何同步 SolidWorks 材质？"), "Question must not match.");

        // 9.4 End-to-end ViewModel chat -> FakeCad.SyncAssemblyMaterialsAsync -> Gate 5 -> release_manifest.json -> Word Chapter 3.1
        var s9Cad = DispatchProxy.Create<ISolidWorksService, FakeCad>();
        var s9FakeCad = (FakeCad)(object)s9Cad;
        var s9WsOpts = new SolidWorksWorkspaceOptions
        {
            ModelRootPath = s9Temp,
            InitialModelFolder = Path.Combine(s9Temp, "initial"),
            WorkingModelFolder = Path.Combine(s9Temp, "working"),
            AssemblyFileName = "test.SLDASM"
        };
        Directory.CreateDirectory(s9WsOpts.InitialModelFolder);
        File.WriteAllText(Path.Combine(s9WsOpts.InitialModelFolder, "test.SLDASM"), "fixture");
        var s9Ws = new ModelWorkspaceManager(s9WsOpts, s9Cad);
        var s9Llm = new FakeLlm();
        var s9Vm = new MainViewModel(s9Llm, dictionary, new ApdlReplacementService(), s9Cad, dispatcher, s9Ws,
            settings.Llm, chord, members, scans, recommendation, parser, simulation, launcherStarts.Add);
        s9Vm.ReleaseOutputDirectoryOverride = Path.Combine(s9Temp, "releases");

        var s9Proj = s9Vm.ActiveProject!;
        var switchReply = await SendAsync(s9Vm, "切换为全铝桁架+钢门架超轻版预设");
        Require(switchReply.SuggestedActions.Any(a => a.Prompt.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase)),
            "Material switch reply should include one-click SolidWorks material sync chip.");
        Require(!s9Vm.IsSolidWorksMaterialSynced, "Project should report unsynced before SW writeback.");

        var syncReply = await SendAsync(s9Vm, "同步材料到 SolidWorks 三维模型");
        Require(s9FakeCad.MaterialSyncCalls == 1 &&
                s9Vm.IsSolidWorksMaterialSynced &&
                s9Proj.LastSolidWorksMaterialSync is { UpdatedPartCount: 113, AssemblyMassKg: > 2500 } &&
                syncReply.Text.Contains("SolidWorks 三维零件材质回写", StringComparison.Ordinal) &&
                syncReply.Text.Contains("6061-T6", StringComparison.Ordinal) &&
                syncReply.Text.Contains("分部位三维材质与实测质量汇总", StringComparison.Ordinal),
            "Chat-driven SolidWorks material sync failed: " + syncReply.Text);

        // Attach matching passing simulation & verify Gate 5 + release_manifest.json + Word Ch 3.1
        s9Proj.FiveDomainSimulations.Add(new FiveDomainSimulationRecord
        {
            CaseLabel = "S9_AL",
            SchemeLabel = "6061-T6全铝架+钢门架",
            Succeeded = true,
            CompliancePassed = true,
            FatiguePassedK3 = true,
            FatigueMinSafetyFactorK3 = 2.4,
            FatigueMinSafetyFactorK4 = 2.1,
            ModalFrequenciesHz = [1.21, 1.85, 2.74],
            MassTotalKg = 2037.7,
            MassVehicleKg = 2536.4,
            Lc1StressMpa = 43.4,
            Lc1DeflectionMm = 16.58,
            Lc2StressMpa = 71.8,
            Lc2DeflectionMm = 26.8,
            Lc5LiveDeflectionMm = 6.99,
            Parameters = s9Proj.FiveDomainState.Clone()
        });
        var s9Readiness = DesignReleaseGateService.EvaluateReadiness(s9Proj);
        var gate5 = s9Readiness.Checks.FirstOrDefault(c => c.GateName.Contains("闸门 5", StringComparison.Ordinal));
        Require(s9Readiness.CanRelease && gate5 is { Passed: true, IsHardBlock: false },
            "Release Gate 5 should pass once SolidWorks materials are synced.");

        var s9Rel = DesignReleaseGateService.ExecuteFreezeAndRelease(s9Proj, [], Path.Combine(s9Temp, "releases"));
        Require(s9Rel.Succeeded && !string.IsNullOrWhiteSpace(s9Rel.ManifestPath) && !string.IsNullOrWhiteSpace(s9Rel.WordReportPath),
            "Stage 9 release package export failed: " + s9Rel.Message);
        var manifestText = File.ReadAllText(s9Rel.ManifestPath!, Encoding.UTF8);
        Require(manifestText.Contains("\"solidWorksMassSummary\"", StringComparison.Ordinal) &&
                manifestText.Contains("\"synced\": true", StringComparison.Ordinal) &&
                manifestText.Contains("3120.5", StringComparison.Ordinal),
            "release_manifest.json missing solidWorksMassSummary payload.");

        using var docxZip = System.IO.Compression.ZipFile.OpenRead(s9Rel.WordReportPath!);
        using var docReader = new StreamReader(docxZip.GetEntry("word/document.xml")!.Open(), Encoding.UTF8);
        var docXml = docReader.ReadToEnd();
        Require(docXml.Contains("SolidWorks 三维实体总装同源复核", StringComparison.Ordinal) &&
                docXml.Contains("3120.5 kg", StringComparison.Ordinal),
            "Word Chapter 3.1 missing SolidWorks 3D verified mass & CoM summary.");
    }
    finally
    {
        VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = null;
        VehicleMaterialCatalogService.ResetCache();
        try { Directory.Delete(s9Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 9 Task-1 SolidWorks 3D Material Writeback & Mass Parity: .sldmat UTF-16 XML (16+custom), 131-part 4-zone+hardware classifier, chat/UI sync, Release Gate 5, release_manifest solidWorksMassSummary & Word Ch3.1");
}

// Stage 10: Plan C Welcome Dashboard (4-zone interactive schematic + 4 KPIs + concise redline tooltips) & Context-Aware ChatGPT Visuals
{
    var s10Temp = Path.Combine(Path.GetTempPath(), $"sanliu_stage10_{Guid.NewGuid():N}");
    Directory.CreateDirectory(s10Temp);
    try
    {
        var s10Store = new DesignProjectStoreService(Path.Combine(s10Temp, "projects"), workspaceOptions);
        var s10Llm = new FakeLlm
        {
            CustomDesignReply = """{"intent":"design_consult","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[],"reply":"如果将上弦杆加宽到 80×80×5 mm，横向补偿红管会自动由 1280 mm 缩短至 1270 mm，以保证水平通道净宽满足规范要求，零几何干涉。"}"""
        };
        var s10Vm = new MainViewModel(s10Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            settings.Llm, chord, members, scans, recommendation, parser, simulation, projectStore: s10Store);

        // 1. Verify Plan C KPIs + 4 zones baseline + Steel 3D hero visual
        var dashBase = s10Vm.WelcomeDashboard;
        Require(!dashBase.IsAluminumHeroVisual &&
                dashBase.VehicleKpis is { Count: 4 } &&
                dashBase.VehicleKpis.Any(k => k.Label == "总体尺度" && k.Value.Contains("18.90 m", StringComparison.Ordinal)) &&
                dashBase.VehicleKpis.Any(k => k.Label == "额定载重" && k.Value.Contains("1600 kg", StringComparison.Ordinal) && k.SubText.Contains("800", StringComparison.Ordinal)) &&
                dashBase.VehicleKpis.Any(k => k.Label == "当前用材" && k.Value.Contains("Q355B", StringComparison.Ordinal)) &&
                dashBase.VehicleKpis.Any(k => k.Label == "结构主体重" && k.Value.Contains("6535", StringComparison.Ordinal) && k.SubText.Contains("不含机电", StringComparison.Ordinal)),
            "Plan C baseline VehicleKpis mismatch: " + string.Join(" | ", dashBase.VehicleKpis?.Select(k => $"{k.Label}={k.Value}({k.SubText})") ?? []));

        Require(dashBase.TrussZone is { MaterialCode: "Q355B" } &&
                dashBase.PortalZone is { MaterialCode: "Q355B" } &&
                dashBase.GuardrailZone is { MaterialCode: "Q355B" } &&
                dashBase.PlateZone is { MaterialCode: "Q355B" },
            "Plan C 4-zone baseline materials mismatch.");

        // 2. Verify live zone, KPI & 3D Aluminum hero image synchronization after switching to aluminum truss preset
        s10Vm.SelectWelcomeMaterialPresetCommand.Execute("AL_TRUSS_STEEL_PORTAL");
        var dashAl = s10Vm.WelcomeDashboard;
        Require(dashAl.IsAluminumHeroVisual &&
                dashAl.TrussZone is { MaterialCode: "6061-T6" } &&
                dashAl.PortalZone is { MaterialCode: "Q355B" } &&
                dashAl.GuardrailZone is { MaterialCode: "6061-T6" } &&
                dashAl.PlateZone is { MaterialCode: "3003" } &&
                dashAl.VehicleKpis is { Count: 4 } &&
                dashAl.VehicleKpis.Any(k => k.Label == "结构主体重" && k.Value.Contains("2739", StringComparison.Ordinal)),
            "Plan C zones/mass KPI/3D hero visual did not live-sync after switching to AL_TRUSS_STEEL_PORTAL.");

        // 2B. Verify right-side drawer ApplyMaterialPresetCommand & ApplyCustomZoneMaterialsCommand stay on 3D Welcome Dashboard
        Require(s10Vm.ShowWelcomeDashboard, "Expected s10Vm to still be on WelcomeDashboard before drawer switch.");
        s10Vm.ApplyMaterialPresetCommand.Execute("STEEL_TRUSS_AL_DECK");
        Require(s10Vm.ShowWelcomeDashboard &&
                !s10Vm.WelcomeDashboard.IsAluminumHeroVisual &&
                s10Vm.WelcomeDashboard.PlateZone is { MaterialCode: "5052-H32" },
            "Right-drawer ApplyMaterialPresetCommand unexpectedly left WelcomeDashboard or failed to update PlateZone.");
        s10Vm.SelectedTrussMaterialCode = "6061-T6";
        s10Vm.SelectedGuardrailMaterialCode = "6061-T6";
        s10Vm.SelectedPortalMaterialCode = "Q355B";
        s10Vm.SelectedPlateMaterialCode = "3003";
        s10Vm.ApplyCustomZoneMaterialsCommand.Execute(null);
        Require(s10Vm.ShowWelcomeDashboard &&
                s10Vm.WelcomeDashboard.IsAluminumHeroVisual &&
                s10Vm.WelcomeDashboard.TrussZone is { MaterialCode: "6061-T6" },
            "Right-drawer ApplyCustomZoneMaterialsCommand unexpectedly left WelcomeDashboard.");

        // 3. Verify ContextualDiagramAdvisorService positive & negative precision
        var linkageFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "把上弦杆加宽到 80×80×5 会影响水平通道净宽和红管吗？",
            "上弦杆加宽后，横向补偿红管由 1280 mm 联动缩短至 1270 mm，保障水平通道净宽合格且零干涉。");
        Require(linkageFigs.Count is >= 1 and <= 2 &&
                linkageFigs.Any(f => f.RelativeAssetPath.Equals("JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match chord linkage diagram.");

        var deflFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "帮我看看 7.35 m 悬臂静挠度和 1.5倍静载试验要求",
            "按照 JT/T 1430 规定，钢结构悬臂静挠度按 L'/400 控制（≤18.4 mm），并需通过 1.25× 动载及 1.5× 静载试验验证。");
        Require(deflFigs.Count is >= 1 and <= 2 &&
                deflFigs.Any(f => f.RelativeAssetPath.Equals("JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match cantilever deflection diagram.");

        var coldFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "东北 -40℃ 严寒环境该选 Q355D 还是 Q355E？",
            "在 -40℃ 低温环境下应优先选用 Q355E，以保证低温冲击韧性、冲击功和焊接碳当量满足抗冷脆要求。");
        Require(coldFigs.Count is >= 1 and <= 2 &&
                coldFigs.Any(f => f.RelativeAssetPath.Equals("GB_T_1591_2018/assets/fig_q355_impact_and_cev.png", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match Q355 low-temperature impact diagram.");

        var weldFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            "桁架方管相贯节点的冠点鞍点焊缝分区怎么控制？",
            "依据 GB 50661 第 5.3.6 条，矩形钢管相贯节点需区分冠点与鞍点焊缝分区并按要求控制焊脚尺寸。");
        Require(weldFigs.Count is >= 1 and <= 2 &&
                weldFigs.Any(f => f.RelativeAssetPath.StartsWith("GB_50661_2011/", StringComparison.OrdinalIgnoreCase)),
            "ContextualDiagramAdvisorService failed to match GB 50661 weld joint diagram.");

        var greetingFigs = ContextualDiagramAdvisorService.SelectRelevantFigures("你好", "您好，请问有什么可以帮您？");
        var errorFigs = ContextualDiagramAdvisorService.SelectRelevantFigures("上弦杆加宽和红管怎么联动", "智能理解服务调用失败，请检查网络配置。");
        var matSwitchReceiptFigs = ContextualDiagramAdvisorService.SelectRelevantFigures(
            string.Empty,
            "### 🧪 已更新整车分部位材料配置 · 检查车设计方案 1（V0）\n- 自动切换挠度红线：纯活载悬臂 ≤ 18.38 mm（JT/T 1430 表 3 钢桁架 L'/400）");
        Require(greetingFigs.Count == 0 && errorFigs.Count == 0 && matSwitchReceiptFigs.Count == 0,
            "ContextualDiagramAdvisorService leaked figures on greeting, failure, or material-switch receipt.");

        // 4. End-to-end ChatGPT reply attaches contextual figure & persists cleanly without duplicating RAG view
        var aiReply = await SendAsync(s10Vm, "上弦杆改宽到 80×80×5 会影响横向红管和通道净宽吗？");
        Require(!aiReply.IsLocalKnowledgeReply &&
                aiReply.ShowRegularContextualFigures &&
                aiReply.DirectReplyFigures.Any(f => f.RelativeAssetPath.Equals("JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png", StringComparison.OrdinalIgnoreCase)),
            "ChatGPT reply did not automatically attach relevant contextual diagram.");

        var persistedRoundTrip = PersistedChatMessage.FromRuntimeChatMessage(aiReply).ToRuntimeChatMessage();
        Require(persistedRoundTrip.ShowRegularContextualFigures &&
                persistedRoundTrip.ContextualFigures.Count == aiReply.ContextualFigures.Count,
            "PersistedChatMessage did not round-trip ContextualFigures.");

        var ragMsg = new ChatMessage
        {
            IsUser = false,
            RoleDisplay = "AI",
            Text = "依据规范 [E1]。",
            IsLocalKnowledgeReply = true,
            ContextualFigures = linkageFigs
        };
        Require(!ragMsg.ShowRegularContextualFigures,
            "RAG reply must suppress ShowRegularContextualFigures to prevent duplicate rendering with RagReplyView.");
    }
    finally
    {
        try { Directory.Delete(s10Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 10 Plan-C Welcome Dashboard & Context-Aware ChatGPT Visuals: 4-zone live schematic, 4 KPIs, concise standard redlines + full tooltips, strict contextual figure advisor & persistence round-trip");
}

// Stage 11: Quote-to-Main (Ctrl+L), Independent Side-Chat Clarification Drawer (Ctrl+E), and Duplicate-Empty-Conversation Guard
{
    var s11Temp = Path.Combine(Path.GetTempPath(), $"sanliu_stage11_{Guid.NewGuid():N}");
    Directory.CreateDirectory(s11Temp);
    try
    {
        var s11Store = new DesignProjectStoreService(Path.Combine(s11Temp, "projects"), workspaceOptions);
        var capturedSideSystemPrompt = string.Empty;
        var capturedSideUserPrompt = string.Empty;
        var s11Llm = new FakeLlm
        {
            KnowledgeAnswer = "根据 GB 50017 规定，截面宽厚比用于控制受压板件防止局部屈曲 [E1]。",
            CustomDesignReply = """{"intent":"design_consult","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[],"reply":"宽厚比 b0/t 反映箱形管薄板受压时发生局部屈曲的风险，本车 70×70×5 mm 的净宽厚比为 12，远低于 32.5 限值，非常安全。"}""",
            AgentPromptHandler = (sys, usr, _, _) =>
            {
                capturedSideSystemPrompt = sys;
                capturedSideUserPrompt = usr;
                return Task.FromResult("通俗来说，**宽厚比**就是方管壁面宽度除以壁厚：数值越大代表管壁越薄越容易起皱压瘪；当前 70×70×5 mm 属于非常厚实的 S1 级截面。");
            }
        };
        var s11Vm = new MainViewModel(s11Llm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
            settings.Llm, chord, members, scans, recommendation, parser, simulation, projectStore: s11Store);

        // 1. Duplicate empty conversation guard: clicking "+ 新建跟进对话" on an empty conversation must NOT pile up duplicate "新对话"
        Require(s11Vm.ActiveProject!.Conversations.Count == 1, "Expected 1 initial conversation.");
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        Require(s11Vm.ActiveProject.Conversations.Count == 1 &&
                s11Vm.StatusMessage.Contains("空白新对话", StringComparison.Ordinal),
            $"Duplicate empty conversations were created: count={s11Vm.ActiveProject.Conversations.Count}");

        // 2. Quote-to-Main (Ctrl+L): quotes selected snippet, enables Send with empty input, composes > **引用内容** and clears chip
        s11Vm.QuoteTextToMainInputCommand.Execute("截面宽厚比 ≤ 32.5（GB 50017）");
        Require(s11Vm.HasPendingQuote &&
                s11Vm.PendingQuotePreview.Contains("截面宽厚比", StringComparison.Ordinal) &&
                s11Vm.PrimaryActionCommand.CanExecute(null),
            "QuoteTextToMainInputCommand did not populate pending quote or enable send.");

        var quotedReply = await SendAsync(s11Vm, "这个宽厚比通俗来说是什么意思？");
        var sentUserMsg = s11Vm.ChatMessages.Last(m => m.IsUser);
        Require(!s11Vm.HasPendingQuote &&
                sentUserMsg.Text.Contains("> **引用内容**", StringComparison.Ordinal) &&
                sentUserMsg.Text.Contains("截面宽厚比 ≤ 32.5", StringComparison.Ordinal) &&
                sentUserMsg.Text.Contains("通俗来说是什么意思", StringComparison.Ordinal) &&
                quotedReply.Text.Contains("局部屈曲", StringComparison.Ordinal),
            "Main chat quote composition failed: " + sentUserMsg.Text);

        // After sending a message, creating a new follow-up conversation works once, and repeated clicks do not duplicate it
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        Require(s11Vm.ActiveProject.Conversations.Count == 2, "Expected 2 conversations after sending in conv 1.");
        await s11Vm.CreateNewConversationCommand.ExecuteAsync();
        Require(s11Vm.ActiveProject.Conversations.Count == 2, "Repeated click on empty conv 2 created a 3rd duplicate empty conversation.");

        // 3. Drawer mutual exclusion & Independent Side-Chat Clarification Drawer (Ctrl+E)
        s11Vm.IsMaterialConfigPanelExpanded = true;
        s11Vm.OpenSideChatWithQuoteCommand.Execute("6061-T6 焊态 HAZ 许用 ≤ 81.1 MPa");
        Require(s11Vm.IsSideChatPanelExpanded &&
                !s11Vm.IsMaterialConfigPanelExpanded &&
                s11Vm.HasSideChatQuotedContext &&
                s11Vm.SideChatQuotedPreview.Contains("6061-T6", StringComparison.Ordinal),
            "OpenSideChatWithQuoteCommand failed to open Side-Chat or auto-close Material drawer.");

        var mainChatCountBeforeSide = s11Vm.ChatMessages.Count;
        var cadMutBeforeSide = cad.MutatingCalls;
        await s11Vm.SendSideChatQuickPromptCommand.ExecuteAsync("请用大白话通俗解释这段内容。");
        Require(s11Vm.SideChatMessages.Count == 2 &&
                s11Vm.SideChatMessages[1].Text.Contains("通俗来说", StringComparison.Ordinal) &&
                capturedSideSystemPrompt.Contains("6061-T6 焊态 HAZ 许用", StringComparison.Ordinal) &&
                capturedSideUserPrompt.Contains("大白话", StringComparison.Ordinal) &&
                s11Vm.ChatMessages.Count == mainChatCountBeforeSide &&
                cad.MutatingCalls == cadMutBeforeSide,
            "Side-Chat clarification failed or polluted main chat / CAD state.");

        // Bringing a Side-Chat answer back to main input via QuoteSideChatReplyToMainCommand
        s11Vm.QuoteSideChatReplyToMainCommand.Execute(s11Vm.SideChatMessages[1]);
        Require(s11Vm.HasPendingQuote && s11Vm.PendingQuotedText.Contains("宽厚比", StringComparison.Ordinal),
            "QuoteSideChatReplyToMainCommand did not quote side-chat reply back to main composer.");

        // Opening Material drawer auto-closes Side-Chat
        s11Vm.IsMaterialConfigPanelExpanded = true;
        Require(!s11Vm.IsSideChatPanelExpanded, "Opening Material drawer did not auto-close Side-Chat drawer.");
    }
    finally
    {
        try { Directory.Delete(s11Temp, recursive: true); } catch { }
    }
    Console.WriteLine("PASS Stage 11 Quote (Ctrl+L), Independent Side-Chat Drawer (Ctrl+E) & Empty-Conversation Dedupe: zero duplicate empty tabs, quote block composition, drawer mutual exclusion & isolated read-only streaming Q&A");
}

if (args.Contains("--live-apdl", StringComparer.Ordinal))
{
    Require(configuredLlmOptions.Mode == "Cloud" && configuredLlmOptions.Model == "gpt-6.1-sol",
        "Live APDL intent checks require the current configured cloud model.");
    var liveStarts = new List<string>();
    var realLlm = new LlmService(configuredLlmOptions, dictionary);
    var liveVm = new MainViewModel(realLlm, dictionary, new ApdlReplacementService(), service, dispatcher, workspace,
        configuredLlmOptions, chord, members, scans, recommendation, parser, simulation, liveStarts.Add);
    foreach (var liveInput in new[] { "APDL", "打开仿真软件", "我看下仿真软件", "你先打开apdl" })
    {
        var beforeStarts = liveStarts.Count;
        var beforeCadCalls = cad.MutatingCalls;
        var answer = await SendAsync(liveVm, liveInput, TimeSpan.FromSeconds(240));
        Require(liveStarts.Count == beforeStarts + 1 && liveStarts.Last() == simulation.LauncherPath &&
            answer.Text.Contains("启动器已启动") && cad.MutatingCalls == beforeCadCalls,
            "Live GPT chat did not select only the launcher intent for: " + liveInput);
        Console.WriteLine("PASS LIVE GPT-6.1 chat intent: " + liveInput + "; configured launcher delegate recorded; no CAD or solver started");
    }
}

void WriteFixture(string relative)
{
    Require(!Path.IsPathRooted(relative), "A fake model path was absolute.");
    var path = Path.GetFullPath(Path.Combine(workspaceOptions.InitialModelFolder, relative));
    Require(path.StartsWith(workspaceOptions.InitialModelFolder + Path.DirectorySeparatorChar,
        StringComparison.OrdinalIgnoreCase), "A fake model path left the fixture directory.");
    Directory.CreateDirectory(Path.GetDirectoryName(path)!);
    File.WriteAllText(path, "test fixture, not a CAD model");
}

static async Task<ChatMessage> SendAsync(MainViewModel viewModel, string text, TimeSpan? timeout = null)
{
    viewModel.UserInput = text;
    var command = viewModel.PrimaryActionCommand;
    Require(command.CanExecute(null), "The chat send command is disabled.");
    var messagesBefore = viewModel.ChatMessages.Count;
    var completed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
    void OnCanExecuteChanged(object? sender, EventArgs args)
    {
        if (!command.IsExecuting) completed.TrySetResult();
    }
    command.CanExecuteChanged += OnCanExecuteChanged;
    try
    {
        command.Execute(null);
        await completed.Task.WaitAsync(timeout ?? TimeSpan.FromSeconds(12));
    }
    finally
    {
        command.CanExecuteChanged -= OnCanExecuteChanged;
    }
    Require(viewModel.ChatMessages.Count > messagesBefore && !viewModel.ChatMessages.Last().IsUser,
        "The chat command did not produce a reply.");
    return viewModel.ChatMessages.Last();
}

static void Require(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}

public class FakeCad : DispatchProxy
{
    public int MutatingCalls { get; private set; }
    public int DimensionReadCalls { get; private set; }
    public int MaterialSyncCalls { get; private set; }
    public List<string> Opened { get; } = [];
    public List<IReadOnlyList<SolidWorksDimensionUpdateRequest>> Updates { get; } = [];
    public SolidWorksSessionDiagnostics? CustomDiagnostics { get; set; }
    public Func<string, CancellationToken, Task<bool>>? AsyncOpenHandler { get; set; }
    public string? CustomOpenFailureMessage { get; set; }
    public bool ForceUpdateFailure { get; set; }

    protected override object? Invoke(MethodInfo? method, object?[]? args)
    {
        switch (method!.Name)
        {
            case nameof(ISolidWorksService.GetLastOpenFailureMessage):
                return CustomOpenFailureMessage ?? string.Empty;
            case nameof(ISolidWorksService.GetSessionDiagnostics):
                if (CustomDiagnostics is not null)
                {
                    return CustomDiagnostics;
                }
                if (Opened.Count == 0)
                {
                    return new SolidWorksSessionDiagnostics(
                        SolidWorksSessionState.NotRunning, false, 0, false,
                        string.Empty, string.Empty, false, false, string.Empty, string.Empty, 0,
                        "当前未检测到运行中的 SolidWorks 进程。");
                }
                var lastPath = Opened[^1];
                var lastName = Path.GetFileName(lastPath);
                var isAsm = lastPath.EndsWith(".sldasm", StringComparison.OrdinalIgnoreCase);
                return new SolidWorksSessionDiagnostics(
                    SolidWorksSessionState.ConnectedWorkingAssembly, true, 1, true,
                    lastPath, lastName, isAsm, isAsm, isAsm ? lastPath : string.Empty, string.Empty, 0,
                    $"已连接当前项目工作总装配：{lastName}。");
            case nameof(ISolidWorksService.OpenAssemblyAsync):
                MutatingCalls++;
                var path = (string)args![0]!;
                if (!File.Exists(path)) throw new FileNotFoundException("Fixture was not copied.", path);
                if (AsyncOpenHandler is not null)
                {
                    var ct = args.Length > 2 && args[2] is CancellationToken token ? token : CancellationToken.None;
                    return AsyncOpenHandler(path, ct);
                }
                Opened.Add(path);
                return Task.FromResult(true);
            case nameof(ISolidWorksService.CloseDocumentsUnderFolderAsync):
                MutatingCalls++;
                return Task.FromResult(true);
            case nameof(ISolidWorksService.IsSolidWorksRunning):
            case nameof(ISolidWorksService.HasActiveDocument):
                return Opened.Count > 0;
            case nameof(ISolidWorksService.GetActiveDocumentPath):
                return Opened.LastOrDefault() ?? string.Empty;
            case nameof(ISolidWorksService.TryGetActiveDocumentInfoWithoutStartingSolidWorks):
                args![0] = Opened.LastOrDefault() ?? string.Empty;
                return Opened.Count > 0;
            case nameof(ISolidWorksService.ReadOpenDimensionAsync):
                DimensionReadCalls++;
                var part = (string)args![0]!;
                var dimension = (string)args[1]!;
                var redTube = Path.GetFileName(part).EndsWith("1280.SLDPRT", StringComparison.OrdinalIgnoreCase);
                var is379 = part.EndsWith("-379.SLDPRT", StringComparison.OrdinalIgnoreCase);
                return Task.FromResult(new SolidWorksDimensionProbeResult
                {
                    Found = !redTube || dimension.StartsWith("D1@拉伸-薄壁1@", StringComparison.Ordinal),
                    PartFilePath = part,
                    ResolvedDimensionName = dimension,
                    RequestedDimensionName = dimension,
                    Configuration = "Default",
                    ReferencedConfiguration = "Default",
                    ComponentInstances = "fixture",
                    CurrentValue = redTube ? 1280 : is379 && dimension.Contains("@草图2@", StringComparison.Ordinal) ? 60 : 70
                });
            case nameof(ISolidWorksService.UpdateDimensionsAsync):
                MutatingCalls++;
                if (ForceUpdateFailure)
                {
                    return Task.FromResult(false);
                }
                Updates.Add(((IReadOnlyList<SolidWorksDimensionUpdateRequest>)args![0]!).ToArray());
                return Task.FromResult(true);
            case nameof(ISolidWorksService.SyncAssemblyMaterialsAsync):
                MutatingCalls++;
                MaterialSyncCalls++;
                var asmPath = (string)args![0]!;
                var matState = (FiveDomainStateRecord)args[1]!;
                Opened.Add(asmPath);
                return Task.FromResult(new SolidWorksMaterialSyncResult
                {
                    Succeeded = true,
                    AssemblyPath = asmPath,
                    MaterialDatabasePath = Path.Combine(Path.GetDirectoryName(asmPath) ?? string.Empty, "Sanliu_GB_Materials.sldmat"),
                    MaterialSignature = SolidWorksMaterialZoneClassifier.ComputeMaterialSignature(matState),
                    TrussMaterialCode = matState.TrussMaterialCode,
                    PortalMaterialCode = matState.PortalMaterialCode,
                    GuardrailMaterialCode = matState.GuardrailMaterialCode,
                    PlateMaterialCode = matState.EffectivePlateMaterialCode,
                    TotalUniqueParts = 113,
                    UpdatedPartCount = 113,
                    FailedPartCount = 0,
                    TotalActiveInstances = 714,
                    AssemblyMassKg = 3120.5,
                    AssemblyVolumeM3 = 0.8324,
                    AssemblySurfaceAreaM2 = 198.4,
                    CenterOfMassXMm = 12.4,
                    CenterOfMassYMm = -410.2,
                    CenterOfMassZMm = 5.1,
                    TheoreticalPartSumMassKg = 3120.4,
                    ElapsedMs = 420,
                    ZoneBreakdown =
                    [
                        new SolidWorksZoneMassSummary { ZoneKey = "Truss", ZoneDisplayName = "主承重桁架与端塔", MaterialCode = matState.TrussMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.TrussMaterialCode).DensityKgPerM3, UniquePartCount = 66, InstanceCount = 520, TotalMassKg = 1480.2 },
                        new SolidWorksZoneMassSummary { ZoneKey = "Portal", ZoneDisplayName = "顶部轨道门架", MaterialCode = matState.PortalMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.PortalMaterialCode).DensityKgPerM3, UniquePartCount = 30, InstanceCount = 128, TotalMassKg = 1095.6 },
                        new SolidWorksZoneMassSummary { ZoneKey = "WalkwayPlate", ZoneDisplayName = "走道踩踏花纹板", MaterialCode = matState.EffectivePlateMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.EffectivePlateMaterialCode).DensityKgPerM3, UniquePartCount = 11, InstanceCount = 50, TotalMassKg = 468.3 },
                        new SolidWorksZoneMassSummary { ZoneKey = "Guardrail", ZoneDisplayName = "安全防护栏杆", MaterialCode = matState.GuardrailMaterialCode, DensityKgPerM3 = VehicleMaterialCatalogService.GetMaterial(matState.GuardrailMaterialCode).DensityKgPerM3, UniquePartCount = 4, InstanceCount = 12, TotalMassKg = 68.4 },
                        new SolidWorksZoneMassSummary { ZoneKey = "Hardware", ZoneDisplayName = "标准五金与不锈钢件", MaterialCode = "304", DensityKgPerM3 = 7930, UniquePartCount = 2, InstanceCount = 4, TotalMassKg = 8.0 }
                    ]
                });
            default:
                throw new InvalidOperationException("Unexpected CAD call: " + method.Name);
        }
    }
}

sealed class FakeLlm : ILlmService
{
    public event Action<string>? DiagnosticLogEmitted { add { } remove { } }
    public List<(string Input, IReadOnlyList<ConversationMessage> History)> DesignRequests { get; } = [];
    public List<string> KnowledgeRequests { get; } = [];
    public string KnowledgeAnswer { get; set; } = "请参考安全系数资料 [E1]。";
    public bool ForceApdlAction { get; set; }
    public bool ForceMixedApdlAction { get; set; }
    public string? CustomDesignReply { get; set; }
    public Func<string, CancellationToken, Task<string>>? AsyncDesignHandler { get; set; }
    public Func<string, LlmChatRequestOptions?, CancellationToken, Task<string>>? AsyncDesignWithOptionsHandler { get; set; }
    public Func<string, string, IReadOnlyList<LlmImagePayload>?, CancellationToken, Task<string>>? AgentPromptHandler { get; set; }
    public LlmChatRequestOptions? LastOptions { get; private set; }
    public bool IsLiveLlmAvailable => AgentPromptHandler is not null;

    public Task<string> CompleteAgentPromptAsync(
        string systemPrompt,
        string userPrompt,
        IReadOnlyList<LlmImagePayload>? images = null,
        Action<string>? onStreamingDelta = null,
        CancellationToken cancellationToken = default)
    {
        if (AgentPromptHandler is not null)
        {
            return AgentPromptHandler(systemPrompt, userPrompt, images, cancellationToken);
        }

        throw new InvalidOperationException("No AgentPromptHandler configured on FakeLlm.");
    }

    public Task<string> ParseDesignRequirementAsync(string userInput, IReadOnlyList<ConversationMessage>? history = null,
        LlmChatRequestOptions? options = null, CancellationToken cancellationToken = default)
    {
        DesignRequests.Add((userInput, history?.ToArray() ?? []));
        LastOptions = options;
        if (AsyncDesignWithOptionsHandler is not null)
        {
            return AsyncDesignWithOptionsHandler(userInput, options, cancellationToken);
        }
        if (AsyncDesignHandler is not null)
        {
            return AsyncDesignHandler(userInput, cancellationToken);
        }
        var answer = !string.IsNullOrWhiteSpace(CustomDesignReply)
            ? CustomDesignReply
            : ForceMixedApdlAction
            ? """{"reply":"正在打开并修改 CAD。","actions":["open_apdl_launcher","update_solidworks_dimensions"],"commands":["open_apdl_launcher","update_solidworks_dimensions"],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : ForceApdlAction || (options?.AllowApdlLauncherAction == true && ApdlLaunchIntentPolicy.IsCandidate(userInput))
            ? """{"reply":"正在打开 ANSYS APDL。","actions":["open_apdl_launcher"],"commands":["open_apdl_launcher"],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : (userInput == "打开当前模型" || userInput.Contains("打开模型", StringComparison.Ordinal)) && options?.ReplyOnlyMode != true
            ? """{"reply":"","actions":["open_working_model"],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : userInput == "能帮我查一下可编辑参数吗？" && options?.ReplyOnlyMode != true
            ? """{"reply":"","actions":["query_editable_parameters"],"commands":["query_editable_parameters"],"parameters":[],"needConfirmation":false,"questions":[]}"""
            : """{"reply":"这是普通对话答复。","actions":[],"commands":[],"parameters":[],"needConfirmation":false,"questions":[]}""";
        return Task.FromResult(answer);
    }

    public Task<string> AnswerFromLocalKnowledgeAsync(string evidencePrompt, CancellationToken cancellationToken = default)
    {
        KnowledgeDisclosureGuard.Validate(evidencePrompt);
        KnowledgeRequests.Add(evidencePrompt);
        return Task.FromResult(KnowledgeAnswer);
    }

    public Func<LlmConnectionTestResult>? TestConnectionHandler { get; set; }

    public Task<LlmConnectionTestResult> TestConnectionAsync(string userInput, CancellationToken cancellationToken = default)
        => TestConnectionHandler is not null
            ? Task.FromResult(TestConnectionHandler())
            : throw new InvalidOperationException("The test must not call a remote model.");
}
