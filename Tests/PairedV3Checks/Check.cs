using System.IO;
using System.Diagnostics;
using System.Diagnostics.Tracing;
using System.Globalization;
using System.Text.Json;
using System.Security.Cryptography;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using LlmWpfPrototype;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;
using LlmWpfPrototype.Services.Knowledge;
using LlmWpfPrototype.ViewModels;

internal sealed class Counter : EventListener
{
    public int Http;
    protected override void OnEventSourceCreated(EventSource e)
    {
        if(e.Name=="System.Net.Http")EnableEvents(e,EventLevel.Informational);
    }
    protected override void OnEventWritten(EventWrittenEventArgs e)
    {
        if(e.EventName=="RequestStart")Interlocked.Increment(ref Http);
    }
}
internal static partial class Probe
{
    static readonly string Home = AppPaths.RequireWorkPath(Path.Combine(AppContext.BaseDirectory, "verification"));
    static readonly bool CheckWlb=Environment.GetEnvironmentVariable("JC_PAIRED_WLB_CHECK")=="1";
    // Optional fresh evidence directory for an offline section-lab run.
    // Keep earlier screenshots intact without enabling the WLB retry test.
    static readonly string Output=CheckWlb
        ? Path.Combine(Home,"archive_checks",DateTime.Now.ToString("yyyyMMdd_HHmmss")+"_"+Guid.NewGuid().ToString("N")[..6])
        : Environment.GetEnvironmentVariable("JC_PAIRED_UI_OUTPUT") is { Length: > 0 } destination
            ? Path.Combine(AppPaths.RequireWorkPath(destination), Guid.NewGuid().ToString("N"))
            : Path.Combine(Home,"ui", Guid.NewGuid().ToString("N"));
    static readonly List<string> Tests=new();
    static readonly bool SolveOne=Environment.GetEnvironmentVariable("JC_PAIRED_REAL_RECHECK")=="302-plate100";
    static string Hash(string path)=>Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path)));
    static void Require(bool valid,string name)
    {
        if(!valid)throw new InvalidOperationException(name);
        Tests.Add(name);
    }
    static T? Find<T>(DependencyObject root,string name)where T:FrameworkElement
    {
        if(root is T t && t.Name==name)return t;
        for(int i=0;i<VisualTreeHelper.GetChildrenCount(root);i++){
            var obj=Find<T>(VisualTreeHelper.GetChild(root,i),name);
            if(obj!=null)return obj;
        }
        return null;
    }
    static T Field<T>(DependencyObject parent,string name)where T:FrameworkElement=>
        Find<T>(parent,name)??throw new InvalidOperationException("Missing "+name);
    static void Press(Button b){
        Require(b.IsEnabled&&b.IsVisible,"button."+b.Name);
        b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent,b));
    }
    static async Task Wait(Func<bool> done,string name,int limit=30000)
    {
        var clk=Stopwatch.StartNew();
        while(!done()&&clk.ElapsedMilliseconds<limit)await Task.Delay(40);
        Require(done(),name);
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
    }
    static void Capture(Window w,string name)
    {
        var root=(FrameworkElement)w.Content;
        root.UpdateLayout();
        var bmp=new RenderTargetBitmap((int)Math.Ceiling(root.ActualWidth),(int)Math.Ceiling(root.ActualHeight),96,96,PixelFormats.Pbgra32);
        bmp.Render(root);
        var enc=new PngBitmapEncoder();
        enc.Frames.Add(BitmapFrame.Create(bmp));
        using var file=File.Create(Path.Combine(Output,name+".png"));enc.Save(file);
    }
    static void CleanPiGpRegression()
    {
        var high=CleanPiGpGateService.Evaluate(new CleanPiGpGateInput(
            "0A-3A",42,true,true,true,2.0,.80,.20));
        Require(high.OodStatus==CleanPiGpGateService.InDomainHighConfidence && high.AllowSurrogateDecision
            && !high.RequiresDirectAnsys,"3a.gate.in-domain");
        var borderline=CleanPiGpGateService.Evaluate(new CleanPiGpGateInput(
            "0A-3A",42,true,true,true,4.0,.40,.20));
        Require(borderline.OodStatus==CleanPiGpGateService.BorderlineActiveVerifyRequired
            && !borderline.AllowSurrogateDecision && borderline.RequiresDirectAnsys,"3a.gate.borderline");
        var ood=CleanPiGpGateService.Evaluate(new CleanPiGpGateInput(
            "0A-3A",42,true,true,true,7.0,.80,.20));
        Require(ood.OodStatus==CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly
            && !ood.AllowSurrogateDecision && ood.RequiresDirectAnsys,"3a.gate.ood");
        var wrongConvention=CleanPiGpGateService.Evaluate(new CleanPiGpGateInput(
            "0A-2E",42,true,true,true,2.0,.80,.20));
        Require(wrongConvention.OodStatus==CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly
            && !wrongConvention.ConventionMatched,"3a.gate.convention-reject");
        var isolated=CleanPiGpGateService.Evaluate(new CleanPiGpGateInput(
            "0A-3A",42,false,false,true,2.0,.80,.20));
        Require(isolated.OodStatus==CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly
            && !isolated.CleanPoolAccepted,"3a.gate.isolated-pool-reject");

        var assemblyDir=Path.GetDirectoryName(typeof(CleanPiGpGateService).Assembly.Location)!;
        var hyper=CleanPiGpGateService.LoadHyperparameters(
            Path.Combine(assemblyDir,"Config","clean_pigp_v3_hyperparams.json"));
        Require(hyper is not null && hyper.ConventionVersion=="0A-3A"
            && hyper.TrainingPolicy.CleanOnly && hyper.TrainingPolicy.QuarantineNeverMixed,
            "3a.hyperparameters.load");

        var target=new FiveDomainParameterTarget(70m,70m,5m,70m,70m,5m,5m,5m,5m,4m,4m);
        bool Throws(Action action){try{action();return false;}catch(ArgumentException){return true;}}
        Require(Throws(()=>EngineeringDatabaseService.ComputeCleanPiGpParameterFingerprint(
            target,CorrosionEnvironmentLevel.Moderate,"0A-3A","")),"3a.fingerprint.empty-template-reject");
        Require(Throws(()=>EngineeringDatabaseService.ComputeCleanPiGpParameterFingerprint(
            target,CorrosionEnvironmentLevel.Moderate,"0A-3A",FiveDomainApdlVerificationService.ReviewedTemplateSha256)),
            "3a.fingerprint.legacy-template-reject");

        FeaSampleRecord Sample(long id,string template,string tag="0A-3A")=>new(){
            Id=id,ParamFingerprint=$"clean-{id}",SourceKind="ansys_live_0A-3A",ScenarioTag=tag,
            TemplateSha256=template,CompliancePassed=true,ShellElementCount=7000,ModalF1Hz=0.0};
        var validTemplate=new string('A',64);
        var old=Sample(2,FiveDomainApdlVerificationService.ReviewedTemplateSha256);
        var empty=Sample(3,"");
        var wrongTag=Sample(4,validTemplate,"legacy");
        var rejected=PhysicsInformedGaussianProcessService.SelectStrictCleanTrainingPool(
            new[]{Sample(1,validTemplate),old,empty,wrongTag},20);
        Require(rejected.Count==1 && rejected[0].Id==1,"3a.strict-clean-pool.filters");
        var noImplicitDowngrade=PhysicsInformedGaussianProcessService.SelectStrictCleanTrainingPool(
            new[]{old,empty,wrongTag},20);
        Require(noImplicitDowngrade.Count==0,"3a.strict-clean-pool.no-fallback");
    }
    static async Task Wave3BClosedLoopRegression()
    {
        var budget=new ClosedLoopBudget(3,3,2);
        var locks=new Dictionary<string,object?>{
            ["rail_gauge"]=4200d,["n1"]=4,["n2"]=5,["truss_material"]="Q355B",["min_clearance_mm"]=150d,
            ["mass_cap_hard"]=6500d,["plate_material"]="Q355B",["chord_h_max"]=100d,["arm_angle_range"]=new[]{30d,42d}};
        var proposal=new Dictionary<string,object?>{
            ["bridge"]=new {rail_gauge_mm=4200d,min_clearance_mm=150d},["n1"]=4,["n2"]=5,["material"]="Q355B",
            ["mass_kg"]=6500d,["material_profile"]=new {plate="Q355B"},["chord_mm"]=new[]{70,70,5},["arm_angle_deg"]=36d};
        var high=new CleanPiGpGateInput("0A-3A",42,true,true,true,2,.8,.2);
        var entry=LlmDesignAgentService.ValidateClosedLoopEntry(budget,proposal,locks,high);
        Require(entry.Allowed&&entry.SurrogateMayRank&&!entry.DirectAnsysRequired,"3b.entry.high-confidence");
        var borderline=LlmDesignAgentService.ValidateClosedLoopEntry(budget,proposal,locks,high with {MaxArdDistance=4});
        Require(borderline.DirectAnsysRequired&&!borderline.SurrogateMayRank
            &&borderline.OodGate.OodStatus==CleanPiGpGateService.BorderlineActiveVerifyRequired,"3b.entry.borderline");
        var ood=LlmDesignAgentService.ValidateClosedLoopEntry(budget,proposal,locks,high with {InDesignDomain=false});
        Require(ood.DirectAnsysRequired&&!ood.SurrogateMayRank
            &&ood.OodGate.OodStatus==CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly,"3b.entry.ood");
        Require(!LlmDesignAgentService.ValidateClosedLoopEntry(budget,proposal,locks,high with {MaxArdDistance=double.NaN})
            .SurrogateMayRank,"3b.entry.nonfinite");
        Require(!LlmDesignAgentService.ValidateClosedLoopEntry(budget,proposal,locks,high with {CleanOnly=false})
            .SurrogateMayRank,"3b.entry.quarantine");
        Require(CleanPiGpGateService.Evaluate(high with {MaxArdDistance=double.NaN}).OodStatus
            ==CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly,"3b.entry.service-nan");
        Require(CleanPiGpGateService.Evaluate(high with {MaxKernelCorrelation=1.01}).OodStatus
            ==CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly,"3b.entry.service-correlation");
        Require(LlmDesignAgentService.ValidateClosedLoopEntry(budget with {DecisionBudget=0},proposal,locks,high)
            .ErrorCode=="BUDGET_EXHAUSTED","3b.budget.decision");
        Require(LlmDesignAgentService.ValidateClosedLoopEntry(budget with {EvaluationBudget=0},proposal,locks,high)
            .ErrorCode=="BUDGET_EXHAUSTED","3b.budget.evaluation");
        Require(!Wave3BClosedLoopGovernance.ValidateBudgets(new(205,3,1)).IsValid,"3b.budget.limit");
        string Check(string field,object value)=>CrossSectionClosedLoopBridgeService.ValidateClosedLoopHardLocks(
            new Dictionary<string,object?>(proposal){[field]=value},locks).ErrorCode;
        Require(Check("rail_gauge_mm",4300d)=="HARD_LOCK_VIOLATION:rail_gauge","3b.lock.gauge");
        Require(Check("n1",3)=="HARD_LOCK_VIOLATION:n1","3b.lock.n1");
        Require(Check("n2",6)=="HARD_LOCK_VIOLATION:n2","3b.lock.n2");
        Require(Check("n2_right",6)=="HARD_LOCK_VIOLATION:n2","3b.lock.asymmetric-side");
        Require(Check("mass_total_kg",6600)=="HARD_LOCK_VIOLATION:mass_cap_hard","3b.lock.measured-mass");
        Require(!CrossSectionClosedLoopBridgeService.ValidateClosedLoopHardLocks(proposal,
            new Dictionary<string,object?> {["locked_values"]=new{rail_gauge=4200},["fields"]=new[]{"rail_gauge","n1"}})
            .IsValid,"3b.lock.incomplete");
        Require(Check("chord_mm",new[]{70,101,5})=="HARD_LOCK_VIOLATION:chord_h_max","3b.lock.height");
        Require(Check("material","Q460C")=="HARD_LOCK_VIOLATION:truss_material","3b.lock.truss");
        Require(Check("material_profile",new{plate="Q460C"})=="HARD_LOCK_VIOLATION:plate_material","3b.lock.plate");
        Require(Check("mass_kg",6501)=="HARD_LOCK_VIOLATION:mass_cap_hard","3b.lock.mass");
        Require(Check("clearance_3d_mm",149.99)=="HARD_LOCK_VIOLATION:min_clearance_mm","3b.lock.clearance");
        Require(Check("arm_angle_deg",42.1)=="HARD_LOCK_VIOLATION:arm_angle_range","3b.lock.angle");

        var gateInput=new FinalAcceptanceGateInput(true,false,true,0,0,11,.01,2,-15,-10,true,true,true,true,[1,2,3,4],150);
        var pending=CrossSectionClosedLoopBridgeService.EvaluateClosedLoopFinalGate(gateInput);
        Require(pending.Status==Wave3BClosedLoopGovernance.ApdlConceptVerifiedPendingCad
            &&!pending.CadVerifiedDomain&&!pending.EngineeringRelease,"3b.gate.pending-cad");
        bool Refused(FinalAcceptanceGateInput i)=>CrossSectionClosedLoopBridgeService.EvaluateClosedLoopFinalGate(i)
            is {Status:"MAPPING_REVIEW_REQUIRED",CadVerifiedDomain:false,EngineeringRelease:false};
        Require(Refused(gateInput with {CadMapped=true}),"3b.gate.unbound-flag");
        Require(Refused(gateInput with {RequireCad=true}),"3b.gate.missing-cad");
        Require(Refused(gateInput with {SurrogateOnly=true}),"3b.gate.proxy");
        Require(Refused(gateInput with {IndependentRstAudit=false}),"3b.gate.no-rst");
        Require(Refused(gateInput with {AnsysWarnings=1})&&Refused(gateInput with {AnsysErrors=1})
            &&Refused(gateInput with {AnsysSteps=10}),"3b.gate.audit");
        Require(Refused(gateInput with {MaxMomentErrorNmm=2.1})&&Refused(gateInput with {MaxForceErrorN=.011})
            &&Refused(gateInput with {GlobalUyMinMm=-15.1}),"3b.gate.residuals");
        Require(Refused(gateInput with {StressB=false})&&Refused(gateInput with {Lc5StaticStiffness=false})
            &&Refused(gateInput with {SupportReactionsN=[1,1,1,0]})&&Refused(gateInput with {Clearance3dMm=149.999}),
            "3b.gate.mechanics");
        var lab=Path.GetDirectoryName(CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!;
        var docs=Path.GetFullPath(Path.Combine(lab,"..","..","docs"));
        var evidencePath=Path.Combine(docs,"wave3b_evidence.json");
        using var evidence=JsonDocument.Parse(File.ReadAllBytes(evidencePath));
        using var report=JsonDocument.Parse(File.ReadAllBytes(Path.Combine(docs,"wave3_3b_closed_loop_unification.json")));
        var data=evidence.RootElement;
        Require(report.RootElement.GetProperty("evidence_sha256").GetString()==Hash(evidencePath).ToLowerInvariant(),
            "3b.evidence.digest");
        bool Repair(string name,double previous,double q,double cx,double patch)
        {
            var trace=data.GetProperty("repairs").GetProperty(name);
            var steps=trace.GetProperty("attempts");
            var best=steps[1];
            var p=best.GetProperty("project");
            string folder=best.GetProperty("folder").GetString()!;
            return Math.Abs(data.GetProperty("baseline").GetProperty(name).GetProperty("clearance_3d_mm").GetDouble()-previous)<.00005
                &&steps.GetArrayLength()==2&&steps[0].GetProperty("minimum").GetProperty("clearance_mm").GetDouble()<150
                &&best.GetProperty("minimum").GetProperty("clearance_mm").GetDouble()>=150
                &&best.GetProperty("lc9").GetProperty("element").GetInt32()==2163
                &&best.GetProperty("section").EnumerateArray().Select(x=>x.GetDouble()).SequenceEqual(new double[]{80,85,5})
                &&p.GetProperty("wind_q_pa").GetDouble()==q&&p.GetProperty("wind_cx").GetDouble()==cx
                &&p.GetProperty("lc7_footprint_mm").GetDouble()==patch&&p.GetProperty("rail_gauge_mm").GetDouble()==4200
                &&trace.GetProperty("status").GetString()=="APDL_CONCEPT_VERIFIED_PENDING_CAD"
                &&best.GetProperty("registration_sha256").GetString()==Hash(Path.Combine(folder,"registration.json")).ToLowerInvariant()
                &&best.GetProperty("macro_sha256").GetString()==Hash(Path.Combine(folder,"case.mac")).ToLowerInvariant()
                &&best.GetProperty("archive_receipt").GetProperty("case_pending").GetInt32()==0;
        }
        Require(Repair("c2",148.0525,125,1.30,200),"3b.repair.c2");
        Require(Repair("c3",147.8048,150,1.70,100),"3b.repair.c3");
        var narrow=data.GetProperty("guarded_rejections").GetProperty("budget");
        Require(narrow.GetProperty("status").GetString()=="BUDGET_EXHAUSTED"&&narrow.GetProperty("evaluated_count").GetInt32()==1
            &&narrow.GetProperty("budget").GetProperty("remaining_candidates").GetInt32()==2
            &&narrow.GetProperty("budget").GetProperty("best_in_flight").GetProperty("clearance_3d_mm").GetDouble()<150,
            "3b.budget.real-replay");
        const string cad=@"E:\SolidWorks_CAD_Workspace\models\wave2_2e_20261219";
        string Ir(string tag)=>Path.Combine(cad,tag,"placement_evidence","structure_ir.json");
        using var snapshot=JsonDocument.Parse(File.ReadAllBytes(Path.Combine(cad,"Base45","design.json")));
        var reviewLocks=new Dictionary<string,object?>{
            ["rail_gauge"]=4200d,["n1"]=4,["n2"]=5,["truss_material"]="Q355B",["min_clearance_mm"]=150d,["chord_h_max"]=100d};
        var review=new CrossSectionReviewReviseRequest(snapshot.RootElement.Clone(),"",reviewLocks,1,
            Ir("Base45"),Ir("Wall6"),BaselineCase:"wave3_3b_20261220/review_base45",RevisedCase:"review_wall6",
            ExecuteSolver:false,RequireCad:true);
        Require(CrossSectionClosedLoopBridgeService.ValidateReviewReviseRequest(review).Status=="REVERIFICATION_REQUIRED",
            "3b.review.preflight");
        var incomplete=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {BeforeReadback=null});
        Require(incomplete.Status=="INPUT_INCOMPLETE","3b.review.incomplete");
        var exhausted=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {RevisionsUsed=1});
        Require(exhausted.Status=="BUDGET_EXHAUSTED"&&exhausted.Budget is {EvaluationsUsed:0,RemainingCandidates:1},
            "3b.review.revision-budget");
        var rejected=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {
            ProposedDesign=JsonSerializer.SerializeToElement(new {bridge=new{rail_gauge_mm=4300}})});
        Require(rejected.Status=="HARD_LOCK_VIOLATION:rail_gauge"&&rejected.NewSolverRuns==0,"3b.review.changed-gauge");
        using var duplicate=JsonDocument.Parse("{\"n1\":5,\"n1\":4}");
        var conflict=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {ProposedDesign=duplicate.RootElement});
        Require(conflict.Status=="INPUT_INCOMPLETE"&&conflict.NewSolverRuns==0,"3b.review.duplicate-field");
        var mass=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {
            HardLocks=new Dictionary<string,object?>(reviewLocks){["mass_cap_hard"]=6400d}});
        Require(mass.Status=="HARD_LOCK_VIOLATION:mass_cap_hard"&&mass.NewSolverRuns==0,"3b.review.native-mass");
        var instruction=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {
            BeforeReadback=null,AfterReadback=null,UserInstruction="轨距改为4300 mm"});
        Require(instruction.Status=="HARD_LOCK_VIOLATION:rail_gauge"&&instruction.NewSolverRuns==0,"3b.review.instruction");
        var partial=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {AfterReadback=Ir("Partial6")});
        Require(partial.Status=="MAPPING_REVIEW_REQUIRED"&&partial.Mapping is { } rejectedMapping
            &&rejectedMapping.GetProperty("diagnostics").EnumerateArray().Any(x=>x.GetProperty("reason").GetString()=="NONUNIFORM_CHORD_WALL")
            &&partial.NewSolverRuns==0,"3b.review.partial6");
        var wrongCase=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review with {RevisedCase="sealed_c2_80x85x5"});
        Require(wrongCase.Status=="MAPPING_REVIEW_REQUIRED"&&!wrongCase.CadVerifiedDomain&&wrongCase.NewSolverRuns==0,
            "3b.review.wrong-case");
        var actual=await CrossSectionClosedLoopBridgeService.ReviewReviseAsync(review);
        Require(actual.Status=="CAD_READBACK_MAPPED_ANSYS_VERIFIED"&&actual.LevelC=="VERIFIED_PENDING_REVIEW"
            &&actual.CadVerifiedDomain&&!actual.EngineeringRelease&&actual.NewSolverRuns==0,"3b.review.wall6");
        Require(actual.Mapping is { } mapped&&mapped.GetProperty("validate_interactive_edit").GetString()=="MAPPED"
            &&actual.DesignHashBefore!=actual.DesignHashAfter&&actual.RevisionCount==1
            &&actual.RevisionDiff!.Value.GetProperty("chord_mm").GetProperty("after")[2].GetDouble()==6,
            "3b.review.mapped-diff");
        Require(actual.FinalGate is {MechanicsPass:true,FourSupportReactionsPositive:true,StressAbcPass:true,
            Lc5StaticStiffnessPass:true,GlobalBeamWithin5Mm:true,Clearance3dPass:true,EngineeringRelease:false}
            &&actual.Budget is {EvaluationsUsed:1,RevisionsUsed:1},"3b.review.bound-rst");
    }

    static async Task Wave4BKnowledgeRegression()
    {
        var root = Path.GetFullPath(Path.Combine(
            Path.GetDirectoryName(CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!, "..", ".."));
        var service = new UnifiedEngineeringKnowledgeService(root, includeUserData: false);
        var rows = service.Inventory();
        Require(rows.Keys.SequenceEqual(UnifiedEngineeringKnowledgeService.StoreIds) && rows.Count == 6 &&
            rows["standards"].Length == 54 && rows["cases"].Length == 46 &&
            rows["functional_modules"].Length >= 12 && rows["simulation_knowledge"].Length >= 12,
            "4b.knowledge.six-stores");
        Require(rows["cases"].Count(h => h.Provenance.StartsWith("CLEAN_0A_3A")) == 42 &&
            rows["cases"].All(h => !h.SourceId.Contains("legacy") && !h.Title.Contains("QUARANTINED") &&
                !h.Snippet.Contains("QUARANTINED")), "4b.knowledge.quarantine");
        var isolatedNames = new[] { "Phase2_G4000_N45", "Phase2_G4400_N45", "Phase2_G5000_N55", "Phase2_P0_G2900_N34" };
        Require(rows["mother_vehicle"].Count(h => h.Provenance.StartsWith("cad_verified_domain / design SHA-256")) == 14 &&
            !rows.Values.SelectMany(group => group).Any(h => isolatedNames.Contains(h.SourceId.Split('#')[^1],
                StringComparer.OrdinalIgnoreCase)), "4b.knowledge.no-legacy-copy-ids");
        Require(rows["standards"].Count(h => h.SourceId.Contains("GB_T_DRAWING_SPEC/")) == 4 &&
            rows["standards"].Count(h => h.SourceId.Contains("GB_4053_2_2009/")) == 3,
            "4b.knowledge.new-packs");
        var queries = new[] { "门架 H150 轨距", "610 mm 非对称斜臂", "K_BRACE", "FRXFR", "X_BRACE",
            "钢斜梯倾角", "扶手载荷", "踏步", "制图 剖视图", "P16 踩踏 40/25/15 mm", "PI-GP OOD 95% UCB",
            "Wall6 Partial6", "5052-H32 铝板", "三维旋转净空", "Goodman 角点", "气凝胶隔热规范" };
        // Use the actual Python service in a fresh -B process, with no desktop DB or custom cards.
        var info = new ProcessStartInfo
        {
            FileName = Environment.GetEnvironmentVariable("JC_ANSYS_PYTHON") ??
                @"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe",
            WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardInput = true, RedirectStandardError = true,
            StandardOutputEncoding = System.Text.Encoding.UTF8, StandardInputEncoding = new System.Text.UTF8Encoding(false),
            StandardErrorEncoding = System.Text.Encoding.UTF8
        };
        foreach (var arg in new[] { "-B", "-X", "utf8", "-c",
            "import sys,json;sys.path.insert(0,'ThesisExperiments/Ch5_CrossSectionDesign');" +
            "from knowledge_layer import UnifiedEngineeringKnowledgeService;" +
            "s=UnifiedEngineeringKnowledgeService(include_user_data=False);" +
            "print(json.dumps(dict(rows=s.inventory(),hits=[s.Query(q,topK=3)['hits'] for q in json.load(sys.stdin)])))" })
            info.ArgumentList.Add(arg);
        using var probe = Process.Start(info) ?? throw new InvalidOperationException("Python probe unavailable");
        var stdout = probe.StandardOutput.ReadToEndAsync();
        var stderr = probe.StandardError.ReadToEndAsync();
        await probe.StandardInput.WriteAsync(JsonSerializer.Serialize(queries));
        probe.StandardInput.Close();
        await probe.WaitForExitAsync();
        Require(probe.ExitCode == 0 && string.IsNullOrWhiteSpace(await stderr), "4b.knowledge.python-offline");
        using var py = JsonDocument.Parse(await stdout);
        var inventory = py.RootElement.GetProperty("rows");
        foreach (var (store, actual) in rows)
        {
            var expected = inventory.GetProperty(store).Deserialize<UnifiedEngineeringKnowledgeHit[]>()!;
            var unequal = actual.Zip(expected).FirstOrDefault(pair => pair.First != pair.Second);
            Require(actual.SequenceEqual(expected), $"4b.inventory.{store}.{actual.Length}.{unequal.First?.SourceId}");
        }
        var answers = py.RootElement.GetProperty("hits");
        for (var i = 0; i < queries.Length; i++)
        {
            var actual = service.Query(queries[i]);
            var expected = answers[i].Deserialize<UnifiedEngineeringKnowledgeHit[]>()!;
            Require(actual.UnavailableStores.Count == 0 && actual.Hits.SequenceEqual(expected), $"4b.query.parity.{i}");
        }
        Require(service.Query(queries[^1]).HitCount == 0, "4b.knowledge.true-miss");
    }

    static void RenderKnowledgeBadges(MainWindow main)
    {
        // Instantiate the real chat template without modifying anyone's active conversation.
        var chat = (ItemsControl)main.FindName("ChatItemsControl");
        var local = new ChatMessage { RoleDisplay = "AI", SourceKind = "LocalEngine", SourceBadgeText = "⚙️ 本地规范知识库",
            KnowledgeSourceKind = KnowledgeOrigin.Local, KnowledgeSourceBadge = KnowledgeOrigin.LocalBadge,
            Text = "钢斜梯优选倾角为 30°–35°。同一梯段踏步高和踏步宽应保持一致，出图前请核签原文。",
            LocalCitationStatus = "GB 4053.2-2009 第 4.2.1–4.2.3 条", IsLocalKnowledgeReply = true };
        var web = new ChatMessage { RoleDisplay = "AI", SourceKind = "LocalEngine", SourceBadgeText = "⚙️ 公开资料检索",
            KnowledgeSourceKind = KnowledgeOrigin.Web, KnowledgeSourceBadge = KnowledgeOrigin.WebBadge,
            Text = "以下为离线演示来源，实际使用时请核对原文的版本和适用工况。\n\n" +
                "**1. 隔热材料测试方法**（example.org）\nhttps://example.org/reference\n\n" + KnowledgeOrigin.WebNotice,
            LocalCitationStatus = "未调用模型，公开资料待工程师复核。", IsLocalKnowledgeReply = true,
            WebSources = [new("隔热材料测试方法", "https://example.org/reference", "离线演示", "example.org")] };
        foreach (var width in new[] { 960, 620 })
        {
            var items = new ItemsControl { ItemTemplate = chat.ItemTemplate, ItemsSource = new[] { local, web } };
            var frame = new Border { Width = width, Padding = new Thickness(18), Background = Brushes.White, Child = items };
            frame.Measure(new Size(width, double.PositiveInfinity));
            frame.Arrange(new Rect(frame.DesiredSize));
            frame.UpdateLayout();
            for (var i = 0; i < 2; i++)
            {
                var container = items.ItemContainerGenerator.ContainerFromIndex(i);
                var pill = Field<Border>(container, "KnowledgeSourcePill");
                var text = (TextBlock)pill.Child;
                var bubble = Field<Border>(container, "Bubble");
                var bounds = pill.TransformToAncestor(bubble).TransformBounds(new Rect(pill.RenderSize));
                Require(pill.Visibility == Visibility.Visible && text.Text == (i == 0 ? KnowledgeOrigin.LocalBadge : KnowledgeOrigin.WebBadge)
                    && pill.Background.ToString() == (i == 0 ? "#FFECFDF5" : "#FFFFFBEB")
                    && bounds.Left >= 0 && bounds.Right <= bubble.ActualWidth && bounds.Bottom <= bubble.ActualHeight
                    && text.ActualWidth > 0 && text.ActualHeight >= text.FontSize, $"4b.pill.{width}.{i}");
            }
            var bitmap = new RenderTargetBitmap(width * 2, (int)Math.Ceiling(frame.ActualHeight * 2), 192, 192, PixelFormats.Pbgra32);
            bitmap.Render(frame);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(bitmap));
            using var output = File.Create(Path.Combine(Output, $"wave4b-knowledge-{width}.png"));
            encoder.Save(output);
        }
    }

    static async Task Wave3CRegression()
    {
        var package = new UnifiedEngineeringKnowledgeService().Query("桥梁断面 拓扑 倾角 材料 仿真", topK: 1);
        Require(package.HitCount == 6 &&
            package.StoreCounts.Values.All(count => count == 1) &&
            package.Hits.Select(hit => hit.StoreId).Distinct(StringComparer.OrdinalIgnoreCase).Count() == 6,
            "3c.knowledge.six-stores");
        Require(package.Hits.All(hit => !string.IsNullOrWhiteSpace(hit.SourceId) &&
            !string.IsNullOrWhiteSpace(hit.Provenance)), "3c.knowledge.provenance");

        var topology = Wave3BClosedLoopGovernance.ValidateTopologyProposal(
            "K_BRACE", 37.5, new ClosedLoopBudget(3, 3, 2),
            candidate: new Dictionary<string, object?> { ["n1"] = 4, ["n2"] = 5 },
            hardLocks: new Dictionary<string, object?> { ["n1"] = 4, ["n2"] = 5 });
        Require(topology.Allowed && topology.Status == Wave3BClosedLoopGovernance.ApdlConcept &&
            topology.Topology is { CadVerifiedDomain: false, ConceptScope: Wave3BClosedLoopGovernance.ApdlConcept },
            "3c.topology.concept-only");
        var blockedTopology = Wave3BClosedLoopGovernance.ValidateTopologyProposal(
            "X_BRACE", 45, new ClosedLoopBudget(1, 1, 1), decisionsUsed: 1,
            candidate: new Dictionary<string, object?> { ["n1"] = 4, ["n2"] = 5 },
            hardLocks: new Dictionary<string, object?> { ["n1"] = 4, ["n2"] = 5 });
        Require(!blockedTopology.Allowed && blockedTopology.ErrorCode == Wave3BClosedLoopGovernance.BudgetExhausted,
            "3c.topology.budget-guard");
        var relaxation = Wave3BClosedLoopGovernance.RequestConstraintRelaxation(
            new ConstraintRelaxationProposal("min_clearance_mm", 150d, 140d, "仅提出待用户确认的约束松弛提案"),
            new Dictionary<string, object?> { ["min_clearance_mm"] = 150d });
        Require(relaxation.Allowed && relaxation.Status == Wave3BClosedLoopGovernance.ClarificationRequired &&
            relaxation.Relaxation is { RequiresUserConfirmation: true } && !relaxation.SolverStarted &&
            !relaxation.HardLocksModified, "3c.relaxation.clarification-only");
        var staleRelaxation = Wave3BClosedLoopGovernance.RequestConstraintRelaxation(
            new ConstraintRelaxationProposal("min_clearance_mm", 149d, 140d, "旧锁不可直接放宽"),
            new Dictionary<string, object?> { ["min_clearance_mm"] = 150d });
        Require(!staleRelaxation.Allowed,
            "3c.relaxation.stale-lock");

        var customRoot = Path.Combine(Path.GetTempPath(), "wave3c-material-" + Guid.NewGuid().ToString("N"));
        var customPath = Path.Combine(customRoot, "custom-materials.json");
        try
        {
            Directory.CreateDirectory(customRoot);
            VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = customPath;
            VehicleMaterialCatalogService.ResetCache();
            VehicleMaterialCatalogService.SaveCustomMaterial(new EngineeringMaterialSpec
            {
                Code = "W3C-CS-1", Family = "Steel", ElasticModulusMpa = 198000,
                PoissonRatio = 0.29, DensityKgPerM3 = 7800, YieldStrengthMpa = 420,
                TensileStrengthMpa = 530, WeldedHazStrengthMpa = 390,
                AllowableComboAMpa = 280, AllowableComboBMpa = 310, AllowableComboCMpa = 340,
                AllowedZones = ["Truss", "Portal"], IsWeldable = true
            });
            var native = VehicleMaterialCatalogService.Load().Materials.Single(x => x.Code == "W3C-CS-1");
            Require(native.IsCustomAiRetrieved && native.CustomMaterialSource && native.NativeSwMaterialReviewRequired,
                "3c.material.csharp-save-read");
            var python = Environment.GetEnvironmentVariable("JC_ANSYS_PYTHON") ??
                @"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe";
            var scriptRoot = Path.GetFullPath(Path.Combine(
                Path.GetDirectoryName(CrossSectionClosedLoopBridgeService.DefaultParametricApdlScript)!, "..", ".."));
            using var materialProbe = new Process
            {
                StartInfo = new ProcessStartInfo
                {
                    FileName = python, WorkingDirectory = scriptRoot, UseShellExecute = false,
                    RedirectStandardOutput = true, RedirectStandardError = true,
                    StandardOutputEncoding = System.Text.Encoding.UTF8,
                    StandardErrorEncoding = System.Text.Encoding.UTF8
                }
            };
            materialProbe.StartInfo.ArgumentList.Add("-B");
            materialProbe.StartInfo.ArgumentList.Add("-X");
            materialProbe.StartInfo.ArgumentList.Add("utf8");
            materialProbe.StartInfo.ArgumentList.Add("-c");
            materialProbe.StartInfo.ArgumentList.Add(
                "import sys;sys.path.insert(0,r'ThesisExperiments/Ch5_CrossSectionDesign');" +
                "from section_materials import material_cards;" +
                "c=material_cards()['W3C-CS-1'];" +
                "assert c['custom_material_source'] and c['elasticModulusMpa']==198000.0 and c['densityKgPerM3']==7800;" +
                "print('CUSTOM_MATERIAL_OK')");
            materialProbe.StartInfo.Environment["JC_CUSTOM_MATERIALS_PATH"] = customPath;
            materialProbe.Start();
            var probeOutput = materialProbe.StandardOutput.ReadToEnd();
            var probeError = materialProbe.StandardError.ReadToEnd();
            materialProbe.WaitForExit();
            Require(materialProbe.ExitCode == 0 && probeOutput.Contains("CUSTOM_MATERIAL_OK", StringComparison.Ordinal),
                "3c.material.python-read");
        }
        finally
        {
            VehicleMaterialCatalogService.CustomMaterialsFilePathOverride = null;
            VehicleMaterialCatalogService.ResetCache();
        }

        var main = MainWindow.CreateOfflinePreview(Path.Combine(Output, "main-window-3c"));
        try
        {
            RenderKnowledgeBadges(main);
            var viewModel = (MainViewModel)main.DataContext!;
            Require(viewModel.WelcomeDashboard.ScenarioCards.Count == 4, "3c.welcome.scenario-card-count");
            Require(viewModel.ChatMessages.All(message =>
                message.RoleDisplay is "AI" or "智能设计助手" or "系统" or "您"), "3c.chat.role-display-contract");
            viewModel.IsCrossSectionPanelExpanded = true;
            var root = (FrameworkElement)main.Content;
            var size = new Size(1920, 1200);
            root.Measure(size);
            root.Arrange(new Rect(size));
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            root.UpdateLayout();
            var selector = (ComboBox)main.FindName("CsAngleModeSelector");
            var slider = (Slider)main.FindName("CsArmAngleSlider");
            // Check the untouched initial selection before exercising either mode.
            Require(viewModel.CsAngleModes.Contains(viewModel.CsAngleMode) &&
                viewModel.CsAngleMode == viewModel.CsAngleModes[0] && selector.SelectedIndex == 0 &&
                !viewModel.CsIsCustomAngleMode && slider.IsEnabled && slider.Value == 32 &&
                slider.TickFrequency == .5 && slider.IsSnapToTickEnabled,
                "3c.angle-mode.selected-item");
            selector.SetCurrentValue(ComboBox.SelectedIndexProperty, 1);
            await Dispatcher.Yield(DispatcherPriority.DataBind);
            slider.SetCurrentValue(Slider.ValueProperty, 37.5);
            var continuous = viewModel.CsIsCustomAngleMode && slider.IsEnabled && slider.IsSnapToTickEnabled &&
                slider.Minimum == 30 && slider.Maximum == 45 && viewModel.CsArmAngleDeg == 37.5;
            selector.SetCurrentValue(ComboBox.SelectedIndexProperty, 0);
            await Dispatcher.Yield(DispatcherPriority.DataBind);
            Require(continuous && slider.IsEnabled && slider.Value == 32 && viewModel.CsArmAngleDeg == 32 &&
                viewModel.CsAngleSemanticText == "标准母型倾角 32° · 支持完整仿真与 SolidWorks 原生三维重建",
                "3c.angle.standard-mother-copy");
            viewModel.CsBraceTopology = "X_BRACE";
            await viewModel.RefreshSectionSupportAsync();
            Require(viewModel.CsAngleSemanticText.StartsWith("锁定倾角 32°") && viewModel.CsCanRunCadRebuild &&
                viewModel.CsCadSupportVerdict is { SupportedBySwCompiler: true, RequiresLiveSwReadback: true, EngineeringRelease: false }
                && !viewModel.CsCanUseNativeTemplate && !viewModel.CsFrozenLayout.IsConcept,
                "4b.ui.angle.x-brace-uses-l4-verdict");
            viewModel.IsCrossSectionBusy = true;
            var busy = viewModel.CsBudgetLockBgHex == "#FFFFFBEB";
            viewModel.IsCrossSectionBusy = false;
            Require(busy && viewModel.CsBudgetLockBgHex == "#FFECFDF5" &&
                viewModel.CsOodGateBgHex == "#FFF1F5F9" && viewModel.CsAcceptanceTierBgHex == "#FFF1F5F9" &&
                viewModel.CsUnifiedKnowledgeSummary.Contains("standards=1", StringComparison.Ordinal) &&
                viewModel.IsCrossSectionPanelExpanded, "3c.viewmodel.drawer-linkage");
        }
        finally
        {
            main.Close();
        }
    }
    static string LegacyCheck()
    {
        // Exercise the compiled v3 assembly. No local inference engine or text prompts.
        var audit=typeof(SectionLabWindow).Assembly.GetType("LlmWpfPrototype.Research.Paired.DecisionAudit",true)!;
        object Call(string f,params object[] args)=>audit.GetMethod(f)!.Invoke(null,args)!;
        int State(double d,double g)=>(int)Call("Status",d,g,48d,150d,.01d);
        string? Compare(string[] keys,string?[] choices)=>Call("Compare",keys,choices).ToString();
        var file=Path.Combine(AppContext.BaseDirectory,"legacy_cases.json");
        string hash=Hash(file);
        Require(hash=="0B341521F683FE188EFA830EA686FDB6B7F27A7390A9D3FFC968751BDC4E4D97","legacy.sealed");
        using var doc=JsonDocument.Parse(File.ReadAllBytes(file));
        var json=doc.RootElement;
        int blocked=0,diags=0,actions=0,repeats=0,changed=0;
        foreach(var q in json.GetProperty("diagnoses").EnumerateArray()){
            int got=State(q.GetProperty("down").GetDouble(),q.GetProperty("gap").GetDouble());
            Require(got==q.GetProperty("correct").GetInt32()&&got!=q.GetProperty("claimed").GetInt32(),"legacy.diagnosis."+ ++diags);
        }
        foreach(var q in json.GetProperty("actions").EnumerateArray()){
            var down=q.GetProperty("down").GetDouble();var gap=q.GetProperty("gap").GetDouble();
            var keep=q.GetProperty("keep").GetBoolean();
            int state=State(down,gap);
            var allowed=(bool)Call("HoldAllowed",down,gap,keep);
            if(!allowed)blocked++;
            Require(state==q.GetProperty("state").GetInt32()&&allowed==q.GetProperty("right").GetBoolean()
                &&(state==4)==(keep&&allowed),"legacy.action."+ ++actions);
        }
        foreach(var row in json.GetProperty("repeats").EnumerateArray()){
            string[] Get(string name)=>row.GetProperty(name).EnumerateArray().Select(x=>x.GetString()!).ToArray();
            var value=Compare(Get("keys"),Get("choices"));
            if(value=="DifferentChoice")changed++;
            Require(value==row.GetProperty("expected").GetString(),"legacy.order."+ ++repeats);
        }
        Require(diags==2&&blocked==1&&actions==16&&repeats==8&&changed==6,"legacy.coverage");
        Require(State(48,150.010001)==4&&State(48.000001,151)==1&&State(48,150.01)==2&&State(49,150)==3,"audit.limits");
        foreach(double invalid in new double[]{double.NaN,double.NegativeInfinity,double.PositiveInfinity,-.01}){
            bool rejected=false;
            try{Call("HoldAllowed",invalid,150.1,false);}
            catch(System.Reflection.TargetInvocationException e) when(e.InnerException is InvalidDataException){rejected=true;}
            Require(rejected,"audit.reject."+invalid);
        }
        Require(Compare(["a","a"],["x",null])=="Incomplete"&&Compare(["a","b"],["x","x"])=="DifferentInputs"&&
            Compare(["a","a"],["STOP","x"])=="DifferentChoice","audit.stop-and-missing");
        return hash;
    }
    static async Task Verify(Counter meter)
    {
        CleanPiGpRegression();
        await Wave3BClosedLoopRegression();
        await Wave4BKnowledgeRegression();
        await Wave3CRegression();
        await Wave4BDesignCanvasRegression();
        await Wave4D1Regression(meter);
        await Wait(()=>Application.Current.MainWindow is SectionLabWindow,"app.native.section");
        var lab=(SectionLabWindow)Application.Current.MainWindow;
        Require(lab.Opacity==0 && lab.Owner==null && lab.GetType().Assembly==typeof(App).Assembly,"isolated.v3");
        var regressionFixture=LegacyCheck();
        await CheckDynamicV4();
        await Wait(()=>Find<Button>(lab,"OpenPairedEvidence")!=null &&
            ((Button)lab.FindName("SolveBtn")).IsEnabled,"app.native.inputs");
        var status=(TextBlock)lab.FindName("Status");
        var review=Field<Button>(lab,"OpenPairedEvidence");
        var import=Field<Button>(lab,"ImportPairedInputs");
        var native=(Button)lab.FindName("SolveBtn");
        Require(native.IsVisible&&native.IsEnabled&&native.ActualWidth>160&&review.ActualWidth>100&&import.ActualWidth>100,"app.actions.visible");
        var inputs=new[]{"rail_gauge_mm","deck_total_width_mm","bottom_width_mm","web_top_width_mm","girder_height_mm","walkway_to_soffit_mm",
            "wing_root_thick_mm","wing_tip_thick_mm","max_reach_mm","min_clearance_mm","rated_load_kn"};
        TextBox Box(string n)=>(TextBox)lab.FindName(n);
        var before=inputs.Select(n=>Box(n).Text).ToArray();
        Require(before.Contains("16440")&&before.Contains("15"),"app.native.example");
        Capture(lab,"01_section");
        Press(review);
        Require(lab.OwnedWindows.Count==1,"study.open."+status.Text);
        var win=lab.OwnedWindows[0];
        await Wait(()=>Find<ComboBox>(win,"PairedVariants")?.Items.Count==23,"study.options");
        Require(win.Owner==lab&&win.Opacity==0&&Field<TextBlock>(win,"Metric0").Text=="5525.78","study.in.process");
        var choices=Field<ComboBox>(win,"PairedVariants");
        await CheckOfflinePreview(win,23,1,true);
        var playback=Field<Button>(win,"PairedNextDecision");
        foreach(var (id,slot,metric)in new[]{(16,2,"48.951"),(12,4,"48.277"),(3,6,"43.778")}){
            Press(playback);win.UpdateLayout();
            var line=Field<TextBlock>(win,"History").Text;
            Require(choices.Text.StartsWith(id+" 号")&&line.Contains($"第 {slot} 次请求")&&line.Contains("修正值未发回模型")&&
                Field<TextBlock>(win,"Metric1").Text==metric,"chatgpt.replay."+slot);
            if(slot==4)Capture(win,"05_decision");
        }
        Require(Field<TextBlock>(win,"Status").Text.Contains("终选减重 0 kg"),"chatgpt.attribution");
        Field<TabControl>(win,"Details").SelectedIndex=0;
        choices.SelectedIndex=3;
        Require(choices.Text.StartsWith("10 号")&&Field<TextBlock>(win,"Metric1").Text=="48.113"&&
            !playback.IsEnabled&&Field<TextBlock>(win,"Verdict").Text.Contains("加密"),"study.mesh.reversal");
        Capture(win,"02_mesh");
        var massTabs=Field<TabControl>(win,"Details");
        massTabs.SelectedIndex=6;win.UpdateLayout();
        var massFrom=Field<ComboBox>(win,"PairedMassFrom");
        var weight=Field<TextBlock>(win,"PairedMassReport");
        Require(massFrom.Items.Count==5&&weight.Text.Contains("34.70%")&&weight.Text.Contains("87 个"),"mass.same.bridge."+weight.Text);
        Capture(win,"09_mass");
        massFrom.SelectedIndex=1;
        Require(weight.Text.Contains("24.08%"),"mass.compare.16.to.10");
        int comparisons=0;
        for(int car=0;car<6;car++){
            choices.SelectedIndex=car;
            for(int other=0;other<5;other++){
                massFrom.SelectedIndex=other;
                Require(weight.Text.Contains("逐一匹配") && weight.Text.Contains("质量净差") && weight.Text.Contains("%") &&
                    weight.Text.StartsWith("记录 "+massFrom.Text.Split(' ')[0]+" → "+choices.Text.Split(' ')[0]+"　"),
                    "mass.direction."+ ++comparisons);
            }
        }
        choices.SelectedIndex=6;
        Require(!massFrom.IsEnabled&&weight.Text.Contains("暂不能"),"mass.preview.unavailable");
        Press(import);
        Require(lab.OwnedWindows.Count==1&&status.Text.Contains("独立复核"),"study.single.window");
        win.Close();
        Require(before.SequenceEqual(inputs.Select(n=>Box(n).Text))&&lab.OwnedWindows.Count==0,"study.form.intact");
        var lockN=Box("n1");lockN.Text="4";Press(import);
        Require(lab.OwnedWindows.Count==0&&status.Text.Contains("搜索约束")&&lockN.Text=="4","gate.locks");
        lockN.Clear();Box("Obstacles").Text="0 0 20 10";Press(import);
        Require(lab.OwnedWindows.Count==0&&status.Text.Contains("搜索约束"),"gate.obstacles");Box("Obstacles").Clear();
        var shape=(ComboBox)lab.FindName("Shape");shape.SelectedIndex=2;Press(import);
        Require(lab.OwnedWindows.Count==0&&status.Text.Contains("普通箱梁"),"gate.outline");shape.SelectedIndex=0;
        Box("Prompt").Text="本地未提取需求";Press(import);
        Require(lab.OwnedWindows.Count==0&&status.Text.Contains("文字需求"),"gate.stale.prompt");Box("Prompt").Clear();
        Press(import);
        Require(lab.OwnedWindows.Count==1,"import.open."+status.Text);
        win=lab.OwnedWindows[0];
        await Wait(()=>Find<TextBox>(win,"PairedPressure")!=null,"import.rendered");
        Require(before.SequenceEqual(inputs.Select(n=>Field<TextBox>(win,n).Text)),"import.all.eleven");
        var pressure=Field<TextBox>(win,"PairedPressure");choices=Field<ComboBox>(win,"PairedVariants");
        var preview=Field<Button>(win,"PairedPreview");
        Require(pressure.Text.Length==0&&choices.Items.Count==0&&!choices.IsEnabled&&Field<TextBlock>(win,"Metric1").Text=="—","import.wind.unset");
        Press(preview);
        Require(choices.Items.Count==0&&!choices.IsEnabled&&Field<TextBlock>(win,"Heading").Text.Contains("核对"),"import.empty.wind.rejected");
        Field<TextBox>(win,"deck_total_width_mm").Text="16800";
        Field<TextBox>(win,"rail_gauge_mm").Text="4500";
        Field<TextBox>(win,"rated_load_kn").Text="20";
        pressure.Text="125";
        Press(preview);
        await Wait(()=>preview.IsEnabled,"import.v3.preview.complete",100000);
        string Origin(){
            var tabs=Field<TabControl>(win,"Details");
            tabs.SelectedIndex=3;win.UpdateLayout();
            string origin=Field<TextBlock>(win,"History").Text;
            tabs.SelectedIndex=0;win.UpdateLayout();
            return origin;
        }
        Require(choices.Items.Count==12&&choices.IsEnabled&&choices.Text.Contains("本桥实算")&&
            Origin().Contains("302"),"import.changed.bridge."+Field<TextBlock>(win,"Status").Text);
        Capture(win,"03_new_bridge");
        await CheckOfflinePreview(win,12,1,false);
        var saved=new List<object>();
        string? actual=null;
        async Task Export(int gauge, int wide,int count)
        {
            Require(choices.Items.Count==count,"candidate.count."+gauge+"."+wide);
            var index=Enumerable.Range(0,count).Single(i=>{
                string s=choices.Items[i]?.ToString()??"";
                return s.Contains("80×80×5") && s.Contains("每臂 +50 mm") && s.Contains("本桥实算");
            });
            var scan=Field<Button>(win,"PairedResults");
            var cad=Field<Button>(win,"PairedCad");
            var cloud=Field<Button>(win,"PairedField");
            Require(index==choices.SelectedIndex&&scan.IsEnabled&&cad.IsEnabled&&cloud.IsEnabled&&!Field<Button>(win,"PairedNextDecision").IsEnabled&&
                !Field<TextBlock>(win,"PairedNotice").Text.Contains("最轻")&&
                Field<TextBlock>(win,"Metric0").Text=="5560.30"&&Field<TextBlock>(win,"Metric1").Text=="44.548"&&
                Field<TextBlock>(win,"Metric2").Text==(wide==16410?"349.324":"154.324"),"results.match."+wide);
            var modes=Field<ComboBox>(win,"PairedEndMode");
            var eccentric=Field<ComboBox>(win,"PairedEccentric");
            var details=Field<TabControl>(win,"Details");
            details.SelectedIndex=6;win.UpdateLayout();
            string compare=Field<TextBlock>(win,"PairedMassReport").Text;
            Require(compare.Contains("分组估算")&&compare.Contains(wide==16410?"12.37%":"0.00%")&&
                compare.Contains(wide==16410?"3 → 301":"301 → 302"),"mass.new.bridge."+wide);
            details.SelectedIndex=4;
            win.UpdateLayout();
            var start=Field<Button>(win,"PairedRunSolver");
            var results=Field<Button>(win,"PairedOpenRun");
            var retry=Field<Button>(win,"PairedRetryArchive");
            Require(retry.IsEnabled && retry.Content.ToString()=="补归档","storage.retry.ready."+wide);
            var label=Field<TextBlock>(win,"PairedGroup");
            var feedback=Field<TextBlock>(win,"PairedRunResult");
            var mesh=Field<ComboBox>(win,"PairedMesh");
            Require(!start.IsEnabled&&!results.IsEnabled&&!mesh.IsEnabled,"solver.envelope.blocked."+wide);
            modes.SelectedIndex=1;
            Require(!start.IsEnabled,"solver.ambiguous.load."+wide);
            eccentric.SelectedIndex=1;
            Require(Field<TextBlock>(win,"Metric1").Text=="30.127"&&Field<TextBlock>(win,"Metric2").Text==(wide==16410?"354.121":"159.121"),
                "results.nodes15."+wide);
            Require(start.IsEnabled&&!mesh.IsEnabled&&label.Text.Contains("原节点 15 kN")&&
                label.Text.Contains(wide==16410?"301":"302")&&feedback.Text.Contains("30.127"),"solver.nodes15."+wide);
            modes.SelectedIndex=3;eccentric.SelectedIndex=2;
            Require(mesh.IsEnabled&&start.IsEnabled&&label.Text.Contains("顶板面压 20 kN")&&
                label.Text.Contains("150 mm")&&feedback.Text.Contains("44.430"),"solver.plate20."+wide);
            mesh.SelectedIndex=1;
            Require(start.IsEnabled&&label.Text.Contains("75 mm"),"solver.mesh75."+wide);
            mesh.SelectedIndex=2;
            Require(start.IsEnabled&&label.Text.Contains("40 mm")&&feedback.Text.Contains("44.548"),"solver.mesh40."+wide);
            eccentric.SelectedIndex=1;
            Require(start.IsEnabled&&!mesh.IsEnabled&&mesh.SelectedIndex==0&&label.Text.Contains("150 mm"),"solver.no.wrong.refinement."+wide);
            eccentric.SelectedIndex=2;
            if(wide==16800){
                const string pending=@"E:\ANSYS_APDL_Workspace\archive_state\pending";
                var batch=Environment.GetEnvironmentVariable("JC_PAIRED_RETRY_TEST");
                if(CheckWlb && !string.IsNullOrEmpty(batch)){
                    // Opt-in only. Never drain a user's unrelated queue in this test.
                    Require(System.Text.RegularExpressions.Regex.IsMatch(batch,@"^fatigue_fusion_verify_\d{8}_\d{6}\z"),
                        "storage.retry.test.batch");
                    var prefix=Path.Combine(@"E:\ANSYS_APDL_Workspace\runs",batch)+Path.DirectorySeparatorChar;
                    var queue=Directory.EnumerateFiles(pending,"*.json").Select(file=>{
                        using var doc=JsonDocument.Parse(File.ReadAllBytes(file));
                        var row=doc.RootElement;
                        return (path:row.GetProperty("source").GetString()!,sha:row.GetProperty("sha256").GetString()!);
                    }).ToArray();
                    Require(queue.Length==4 && queue.All(q=>Path.GetFullPath(q.path).StartsWith(prefix,StringComparison.OrdinalIgnoreCase)
                        && !File.GetAttributes(q.path).HasFlag(FileAttributes.ReparsePoint)
                        && Hash(q.path).ToLowerInvariant()==q.sha),"storage.retry.local.four");
                    Press(retry);
                    Require(!retry.IsEnabled && !start.IsEnabled,"storage.retry.locked");
                    await Wait(()=>retry.IsEnabled,"storage.retry.done",600000);
                    Require(Field<TextBlock>(win,"Status").Text.Contains("4 个文件补归档至 WLB") && start.IsEnabled
                        && !Directory.EnumerateFiles(pending,"*.json").Any(),"storage.retry.message");
                    Require(queue.All(q=>File.GetAttributes(q.path).HasFlag(FileAttributes.ReparsePoint)
                        && Hash(q.path).ToLowerInvariant()==q.sha && !File.Exists(q.path+".wlb-original")),
                        "storage.retry.four.checked");
                    Capture(win,"06_retried");
                }
                if(CheckWlb && !Directory.EnumerateFiles(pending,"*.json").Any()){
                    Press(retry);
                    Require(!retry.IsEnabled && !start.IsEnabled, "storage.exclusive");
                    await Wait(()=>retry.IsEnabled,"storage.returned",60000);
                    Require(Field<TextBlock>(win,"Status").Text.Contains("没有待归档文件") && start.IsEnabled,
                        "storage.no.pending");
                }
                if(CheckWlb && Environment.GetEnvironmentVariable("JC_PAIRED_ARCHIVE_LOOKUP")=="1"){
                    Press(Field<Button>(win,"PairedArchiveRecords"));
                    var browser=win.OwnedWindows.Cast<Window>().Single(w=>w.Title=="仿真归档记录");
                    var grid=Field<DataGrid>(browser,"Files");
                    var query=Field<TextBox>(browser,"Query");
                    var which=Field<ComboBox>(browser,"Which");
                    var paths=Field<TextBox>(browser,"Paths");
                    var check=Field<Button>(browser,"Verify");
                    var notice=Field<TextBlock>(browser,"Notice");
                    await Wait(()=>check.IsEnabled && grid.Items.Count>10,"storage.catalog.ready",60000);
                    Require(Field<TextBlock>(browser,"Drive").Text.Contains("已连接"),"storage.catalog.wlb");
                    Capture(browser,"06_catalog");
                    query.Text="fatigue_tables .txt";
                    Require(grid.Items.Count==11 && paths.Text.Contains(@"E:\APDL_WorkingDirectory\")
                        && paths.Text.Contains(@"F:\ANSYS_Archive\History-20261217\fatigue_tables\"),"storage.catalog.legacy");
                    which.SelectedIndex=1;
                    Require(grid.Items.Count==0 && !check.IsEnabled,"storage.catalog.filter");
                    which.SelectedIndex=2;
                    query.Text=@"C:\Users\12556\Documents\ChatGPT\主代码修改\artifacts\cases\G20_125";
                    Require(grid.Items.Count==1 && paths.Text.Contains("checkfe.rst") && check.IsEnabled
                        && paths.Text.Contains("01f045fc3c6988d20e8b1bd5cab6355d107d45278e5058798282dc6862e7ec41"),"storage.catalog.alias");
                    var copy=Field<Button>(browser,"CopyPath");
                    Require(copy.IsEnabled && copy.ToolTip?.ToString()==@"E:\Codex\ChatGPT\main-code-20261215\artifacts\cases\G20_125\checkfe.rst",
                        "storage.catalog.ascii.reader.path");
                    Press(check);
                    Require(!check.IsEnabled,"storage.catalog.hash.busy");
                    await Wait(()=>check.IsEnabled,"storage.catalog.hash.done",240000);
                    Require(notice.Text.Contains("C、E") && notice.Text.Contains("SHA-256 与归档记录一致"),
                        "storage.catalog.hash.match."+notice.Text);
                    Capture(browser,"06_verified");
                    browser.Width=browser.MinWidth; browser.Height=browser.MinHeight;
                    await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
                    Capture(browser,"06_narrow");
                    browser.Close();
                }
                Capture(win,"06_registered");
                if(SolveOne){
                    Require(actual==null&&mesh.SelectedIndex==0&&label.Text.Contains("302")&&label.Text.Contains("150 mm"),"solver.request.302");
                    Press(start);
                    Require(!preview.IsEnabled&&!start.IsEnabled&&!choices.IsEnabled&&!results.IsEnabled&&
                        !pressure.IsEnabled&&feedback.Text.Contains("RST"),"solver.no.double.submission");
                    win.Close();
                    Require(win.IsVisible,"solver.close.deferred");
                    await Wait(()=>preview.IsEnabled,"solver.returned",600000);
                    var note=Field<TextBlock>(win,"Status").Text;
                    Require(results.IsEnabled&&start.IsEnabled&&pressure.IsEnabled&&feedback.Text.Contains("本次 12 步")&&
                        feedback.Text.Contains("44.430")&&feedback.Text.Contains("154.410")&&note.Contains(@"E:\")&&
                        Field<TextBlock>(win,"Metric1").Text=="44.548"&&Field<TextBlock>(win,"Metric2").Text=="154.324",
                        "solver.completed."+feedback.Text+"."+note);
                    string output=note[note.IndexOf(@"E:\",StringComparison.Ordinal)..];
                    actual=Path.Combine(output,"checked.json");
                    using var doc=JsonDocument.Parse(File.ReadAllBytes(actual));
                    var r=doc.RootElement;
                    Require(r.GetProperty("id").GetInt32()==302&&r.GetProperty("group").GetString()=="plate100"&&
                        r.GetProperty("token").GetString()==Path.GetFileName(output)&&r.GetProperty("solves").GetInt32()==1&&
                        r.GetProperty("model_calls").GetInt32()==0&&!r.GetProperty("engineering_release").GetBoolean()&&
                        r.GetProperty("steps").GetArrayLength()==12&&r.GetProperty("rst").GetString()==Hash(Path.Combine(output,"checkfe.rst")).ToLowerInvariant()&&
                        r.GetProperty("deck").GetString()=="26a4cf52d90daa624c762e34750b5540597428fb4772aa25a69fac71e7a72c46"&&
                        Math.Abs(r.GetProperty("down").GetDouble()-44.42957621530373)<.00002&&
                        Math.Abs(r.GetProperty("gap").GetDouble()-154.40960599968557)<.00002,"solver.files.302");
                    if(CheckWlb){
                        var rst=Path.Combine(output,"checkfe.rst");
                        Require(note.Contains("已归档至 WLB") && File.GetAttributes(rst).HasFlag(FileAttributes.ReparsePoint)
                            && !File.GetAttributes(actual).HasFlag(FileAttributes.ReparsePoint)
                            && !File.GetAttributes(Path.Combine(output,"case.inp")).HasFlag(FileAttributes.ReparsePoint)
                            && !File.Exists(rst+".wlb-original"),"storage.wlb.after.validated.solve");
                        var full=Path.Combine(output,"checkfe.full");
                        Require(File.Exists(full) && File.GetAttributes(full).HasFlag(FileAttributes.ReparsePoint)
                            && !File.Exists(full+".wlb-original"),"storage.wlb.paired.full");
                    }
                    Capture(win,"06_ansys");
                    await CheckOfflinePreview(win,12,1,false,44.42957621530373);
                    details.SelectedIndex=4;
                    win.UpdateLayout();
                    mesh.SelectedIndex=1;
                    Require(!results.IsEnabled&&!feedback.Text.Contains("本次 12 步")&&!Field<TextBlock>(win,"Status").Text.Contains(output),"solver.other.mesh.clears.new");
                }
            }
            modes.SelectedIndex=eccentric.SelectedIndex=0;
            choices.SelectedIndex=0;
            Require(!start.IsEnabled&&!results.IsEnabled&&label.Text.Contains("没有匹配"),"solver.preview.blocked."+wide);
            details.SelectedIndex=0;
            win.UpdateLayout();
            Require(choices.Text.Contains("仅预检")&&!scan.IsEnabled&&!cad.IsEnabled&&!cloud.IsEnabled&&
                !Field<TextBlock>(win,"Verdict").Text.Contains("满足"),"results.other.candidate."+wide);
            choices.SelectedIndex=index;
            Require(scan.IsEnabled&&Origin().Contains(wide==16410?"301":"302"),"results.restored."+wide);
            var save=Field<Button>(win,"PairedSave");
            Press(save);
            await Wait(()=>preview.IsEnabled,"save.complete."+wide,100000);
            var result=Field<TextBlock>(win,"Status").Text;
            Require(result.Contains("已保存")&&result.Contains(@"E:\"),"save.return."+wide+"."+result);
            string folder=result[result.IndexOf(@"E:\",StringComparison.Ordinal)..];
            using var record=JsonDocument.Parse(File.ReadAllBytes(Path.Combine(folder,"info.json")));
            var entry=record.RootElement;
            var numbers=entry.GetProperty("numbers").EnumerateArray().Select(v=>v.GetDouble()).ToArray();
            Require(numbers.SequenceEqual(new double[]{gauge,wide,7400,11000,3400,2000,450,250,3300,150,20,125})&&
                entry.GetProperty("solves").GetInt32()==0&&entry.GetProperty("requests").GetInt32()==0&&
                entry.GetProperty("macro").GetString()==Hash(Path.Combine(folder,"nominal.mac")).ToLowerInvariant(),"save.data."+wide);
            saved.Add(new{gauge,width=wide,count,index,form=choices.Text,numbers,folder,hash=Hash(Path.Combine(folder,"info.json")),
                design=entry.GetProperty("design").GetString(),macro=entry.GetProperty("macro").GetString(),source="offline.v3.user.control"});
        }
        await Export(4500,16800,12);
        Field<TextBox>(win,"deck_total_width_mm").Text="16410";
        Require(choices.Items.Count==0&&!Field<Button>(win,"PairedSave").IsEnabled,"input.cleared.before.second.bridge");
        Press(preview);await Wait(()=>preview.IsEnabled,"preview.4500.16410",100000);
        await Export(4500,16410,34);
        Capture(win,"04_gauge_only");
        pressure.Text="200";
        Require(!choices.IsEnabled&&choices.Items.Count==0&&Field<TextBlock>(win,"Metric1").Text=="—"&&
            !Field<Button>(win,"PairedResults").IsEnabled,"import.wind.invalidate");
        Press(preview);await Wait(()=>preview.IsEnabled,"preview.new.wind",100000);
        Require(choices.Items.Count>0&&choices.Items.Cast<string>().All(x=>x.Contains("仅预检"))&&
            !Field<Button>(win,"PairedResults").IsEnabled,"results.wind.no.carryover");
        await CheckOfflinePreview(win,choices.Items.Count,0,false);
        win.Close();
        Require(before.SequenceEqual(inputs.Select(n=>Box(n).Text))&&native.IsEnabled,"import.separate.inputs");
        Require(meter.Http==0,"network.no.requests");
        int offlineRequests=meter.Http;
        int mockCount=await CheckAdviceWithStub("deepseek-reasoner");
        mockCount+=await CheckAdviceWithStub("qwen-max");
        Require(meter.Http<=mockCount,"network.only.in.memory");
        var product=typeof(SectionLabWindow).Assembly.Location;
        var expected=typeof(Probe).Assembly.GetCustomAttributes(typeof(System.Reflection.AssemblyMetadataAttribute),false)
            .Cast<System.Reflection.AssemblyMetadataAttribute>().Single(x=>x.Key=="V3ProductDir").Value!;
        var target=Path.Combine(expected,"LlmWpfPrototype.dll");
        Require(Hash(product)==Hash(target),"app.hash");
        Require(SolveOne==(actual!=null),"solver.opt.in.only");
        File.WriteAllText(Path.Combine(Output,SolveOne?"real_test.json":"tested.json"),JsonSerializer.Serialize(new{tests=Tests,stage2Assertions=Tests.Count(n=>n.StartsWith("4b.ui.", StringComparison.Ordinal)),
            engineering_release=false,whole_vehicle_verified=false,host=Hash(target),http=offlineRequests,inMemoryMock=mockCount,httpEvents=meter.Http,saved,regressionFixture,actual,
            command="--section-lab",loaded="App / SectionLabWindow / BridgeFigure",originalMainWindowLoaded=true,release=false}));
    }
    private static async Task VerifyArchiveStartup(Counter meter)
    {
        await Wait(()=>Application.Current.MainWindow?.Title=="仿真归档记录","lookup.startup");
        var w=Application.Current.MainWindow;
        Require(w.Opacity==0 && w.Owner==null && Application.Current.Windows.Count==1,
            "lookup.standalone.only");
        var files=Field<DataGrid>(w,"Files");
        var verify=Field<Button>(w,"Verify");
        var retry=Field<Button>(w,"Retry");
        var filter=Field<TextBox>(w,"Query");
        await Wait(()=>verify.IsEnabled && files.Items.Count>=11,"lookup.loaded",60000);
        Require(!Field<TextBlock>(w,"Totals").Text.Contains("无法读取"),"lookup.clean");
        Capture(w,"archive");
        filter.Text="fatigue_tables .txt";
        Require(files.Items.Count==11 && Field<TextBox>(w,"Paths").Text.Contains(@"F:\ANSYS_Archive\History-20261217\fatigue_tables\"),
            "lookup.eleven");
        filter.Text="疲劳输出格式";
        Require(files.Items.Count==1 && Field<TextBlock>(w,"Notice").Text.Contains("保留原文件名"),
            "lookup.legacy.name.search");
        filter.Text="fatigue_tables .txt";
        files.SelectedIndex=2;
        Capture(w,"fatigue");
        filter.Clear();
        var selector=Field<ComboBox>(w,"Which");
        selector.SelectedIndex=1;
        Require((files.Items.Count>0)==retry.IsEnabled,"lookup.retry.available");
        var batch=Environment.GetEnvironmentVariable("JC_PAIRED_RETRY_TEST");
        if(!string.IsNullOrWhiteSpace(batch)){
            Require(System.Text.RegularExpressions.Regex.IsMatch(batch,@"^fatigue_fusion_verify_\d{8}_\d{6}\z"),
                "lookup.retry.restricted");
            const string pending=@"E:\ANSYS_APDL_Workspace\archive_state\pending";
            string prefix=Path.Combine(@"E:\ANSYS_APDL_Workspace\runs",batch)+Path.DirectorySeparatorChar;
            var sources=Directory.EnumerateFiles(pending,"*.json").Select(file=>{
                using var doc=JsonDocument.Parse(File.ReadAllBytes(file));
                var row=doc.RootElement;
                return (path:row.GetProperty("source").GetString()!,sha:row.GetProperty("sha256").GetString()!);
            }).ToArray();
            Require(sources.Length==4 && files.Items.Count==4 && sources.All(q=>
                Path.GetFullPath(q.path).StartsWith(prefix,StringComparison.OrdinalIgnoreCase)
                && !File.GetAttributes(q.path).HasFlag(FileAttributes.ReparsePoint)
                && Hash(q.path).ToLowerInvariant()==q.sha),"lookup.retry.local.files");
            Press(verify);
            await Wait(()=>verify.IsEnabled,"lookup.local.hash",60000);
            Require(Field<TextBlock>(w,"Notice").Text.Contains("与待归档记录一致"),"lookup.retry.local.hash");
            Capture(w,"pending");
            Press(retry);
            Require(!retry.IsEnabled && !verify.IsEnabled,"lookup.retry.busy");
            w.Close();
            Require(w.IsVisible,"lookup.close.while.transferring");
            await Wait(()=>Field<Button>(w,"Refresh").IsEnabled && files.Items.Count==0,
                "lookup.retry.returned",600000);
            Require(!retry.IsEnabled && Field<TextBlock>(w,"Notice").Text.Contains("4 个文件补归档至 WLB"),
                "lookup.retry.message");
            Require(sources.All(q=>File.GetAttributes(q.path).HasFlag(FileAttributes.ReparsePoint)
                && Hash(q.path).ToLowerInvariant()==q.sha && !File.Exists(q.path+".wlb-original")),
                "lookup.retry.four.checked");
            Capture(w,"retried");
        }
        selector.SelectedIndex=0;
        var count=files.Items.Count;
        Press(Field<Button>(w,"Refresh"));
        await Wait(()=>verify.IsEnabled,"lookup.refreshed",60000);
        Require(count==files.Items.Count && meter.Http==0,"lookup.refresh.no.web");
        File.WriteAllText(Path.Combine(Output,"archive_test.json"),
            JsonSerializer.Serialize(new{tests=Tests,count,http=meter.Http,solves=0}));
    }

    [STAThread] static int Main(string[] args)
    {
        // A plain dotnet run is the full offline UI regression.
        if (args.Length == 0) args = ["--section-lab"];
        AppPaths.InitializeProcessStorage(testHost: true);
        Directory.CreateDirectory(Output);
        Environment.SetEnvironmentVariable("JC_CUSTOM_MATERIALS_PATH", Path.Combine(Output, "materials.json"));
        EngineeringDatabaseService.AmbientOverrideForTests = new(Path.Combine(Output, "ui.db"), autoSeedOnInit: false);
        void Fail(Exception ex)=>File.WriteAllText(Path.Combine(Output,"error.txt"),ex.ToString());
        try{
            bool lookup=CheckWlb && args.SequenceEqual(new[]{"--archive-results"});
            bool wave4dOnly=args.SequenceEqual(new[]{"--section-lab","--wave4d-ui"});
            if(!lookup && !wave4dOnly && !args.SequenceEqual(new[]{"--section-lab"}))throw new InvalidOperationException("Use an offline window.");
            if(lookup){
                var t=typeof(App).Assembly.GetType("LlmWpfPrototype.Research.Paired.ArchiveWindow",true)!;
                Window.OpacityProperty.OverrideMetadata(t,new UIPropertyMetadata(0d));
                Window.ShowActivatedProperty.OverrideMetadata(t,new FrameworkPropertyMetadata(false));
                Window.ShowInTaskbarProperty.OverrideMetadata(t,new FrameworkPropertyMetadata(false,null,(_,_)=>false));
            }
            CultureInfo.CurrentCulture=CultureInfo.InvariantCulture;
            Window.OpacityProperty.OverrideMetadata(typeof(SectionLabWindow),new UIPropertyMetadata(0d));
            Window.ShowInTaskbarProperty.OverrideMetadata(typeof(SectionLabWindow),new FrameworkPropertyMetadata(false));
            Window.ShowActivatedProperty.OverrideMetadata(typeof(SectionLabWindow),new FrameworkPropertyMetadata(false));
            using var meter=new Counter();
            var app = lookup ? new App() : App.CreateSectionLabHost();
            app.InitializeComponent();
            app.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(async ()=>{
                try{
                    if(lookup) await VerifyArchiveStartup(meter);
                    else if(wave4dOnly) await Wave4D1Regression(meter);
                    else await Verify(meter);
                    app.Shutdown(0);
                }
                catch(Exception ex){Fail(ex);app.Shutdown(1);}
            }));
            return app.Run();
        }catch(Exception ex){Fail(ex);return 1;}
    }
}
