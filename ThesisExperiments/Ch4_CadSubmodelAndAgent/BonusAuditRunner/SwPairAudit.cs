using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Windows.Threading;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace BonusAuditRunner;

public sealed record InterferencePairRecord(
    int Index,
    string PairKey,
    string CompA,
    string CompB,
    string PartARel,
    string PartBRel,
    double VolumeCm3,
    bool IsFastener,
    string Category);

public sealed record CasePairAuditResult(
    string CaseId,
    string DisplayName,
    double SwAssemblyMassKg,
    int MaterialUpdatedParts,
    int MaterialFailedParts,
    int DimUpdatesRequested,
    bool DimUpdateSucceeded,
    int InterferenceCount,
    double TotalInterferenceVolCm3,
    long ElapsedMs,
    List<InterferencePairRecord> Pairs);

public static class SwPairAuditRunner
{
    private const string MasterModelFolder = @"E:\反力架\反力架\三六重工v2\不伸缩单层检查车\Solidworks模型\初始模型";
    private const string AuditRoot = @"E:\Sw_Ch4_PairAudit\cases";
    private const string OutDir = @"E:\反力架\反力架\三六重工v2\ThesisExperiments\Ch4_CadSubmodelAndAgent";
    private const string AssemblyRel = @"总装配\总装配体.SLDASM";

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
    };

    public static async Task<int> RunAsync()
    {
        Console.OutputEncoding = Encoding.UTF8;
        Console.WriteLine("=== Bonus B: SolidWorks 2018 Pair-Level B-rep Interference Audit (C0 / C1 / C4) ===");

        // 1. Fingerprint read-only master model BEFORE running
        var beforeFp = FingerprintMasterFolder(MasterModelFolder);
        Console.WriteLine($"[Master-Before] Files={beforeFp.FileCount}, AsmSha256={beforeFp.AsmSha256[..16]}..., MaxWriteUtc={beforeFp.MaxWriteUtc:O}");

        var cases = new List<(string Id, string Label, FiveDomainParameterTarget Target, bool ApplyDims)>
        {
            (
                "C0_BASE_Q355B",
                "母型基准 (Q355B 70×70×5)",
                FiveDomainStateRecord.CreateBaseline().ToParameterTarget(),
                false
            ),
            (
                "C1_STEEL_WALL_T4",
                "壁厚内缩 C1 (Q355B 70×70×4)",
                FiveDomainStateRecord.CreateBaseline().ToParameterTarget() with
                {
                    UpperT = 4m,
                    LowerT = 4m,
                    Col70T = 4m
                },
                true
            ),
            (
                "C4_COAST_80x80_5083",
                "重腐蚀全8域强化 C4 (80×80×6 + 5083铝板6mm + 门架tf8/法兰22)",
                FiveDomainStateRecord.CreateBaseline().ToParameterTarget() with
                {
                    UpperB = 80m, UpperH = 80m, UpperT = 6m,
                    LowerB = 80m, LowerH = 80m, LowerT = 6m,
                    Col70T = 6m, WebT = 6m, TowerT = 6m,
                    PlateMidT = 6m, PlateIncT = 6m, PlateKickT = 4m,
                    PlateMatRatio = 0.34395,
                    PortalTf = 8m, PortalTw = 10m,
                    GuardrailB = 30m, GuardrailT = 3m,
                    FlangeT = 22m,
                    RatedLiveLoadKg = 2200.0,
                    WindPressurePa = 280.0,
                    TrussMaterialCode = "Q355B",
                    PortalMaterialCode = "Q355B",
                    GuardrailMaterialCode = "Q355B",
                    PlateMaterialCode = "5083-H116"
                },
                true
            )
        };

        var results = new Dictionary<string, CasePairAuditResult>(StringComparer.OrdinalIgnoreCase);

        foreach (var item in cases)
        {
            Console.WriteLine();
            Console.WriteLine($"--- Running {item.Id}: {item.Label} ---");
            var res = await RunSingleCaseAsync(item.Id, item.Label, item.Target, item.ApplyDims);
            results[item.Id] = res;
            var outJson = Path.Combine(OutDir, $"sw_pair_audit_{item.Id}.json");
            File.WriteAllText(outJson, JsonSerializer.Serialize(res, JsonOpts), new UTF8Encoding(false));
            Console.WriteLine($"[Saved] {outJson} (Pairs={res.InterferenceCount}, TotalVol={res.TotalInterferenceVolCm3:F3} cm3, Mass={res.SwAssemblyMassKg:F2} kg)");
        }

        // 2. Verify master model UNTOUCHED after running
        var afterFp = FingerprintMasterFolder(MasterModelFolder);
        Console.WriteLine($"[Master-After]  Files={afterFp.FileCount}, AsmSha256={afterFp.AsmSha256[..16]}..., MaxWriteUtc={afterFp.MaxWriteUtc:O}");
        if (beforeFp != afterFp)
        {
            Console.Error.WriteLine("CRITICAL: Master model fingerprint changed!");
            return 2;
        }
        Console.WriteLine("[Master-Verify] PASS: Read-only master model 100% untouched.");

        // 3. Build pair-level diff reports (C1 vs C0, C4 vs C0)
        WriteDiffReports(results["C0_BASE_Q355B"], results["C1_STEEL_WALL_T4"], results["C4_COAST_80x80_5083"], beforeFp, afterFp);
        return 0;
    }

    private static async Task<CasePairAuditResult> RunSingleCaseAsync(
        string caseId,
        string label,
        FiveDomainParameterTarget target,
        bool applyDims)
    {
        var sw = Stopwatch.StartNew();
        var caseDir = Path.Combine(AuditRoot, caseId);
        var opts = new SolidWorksWorkspaceOptions
        {
            InitialModelFolder = MasterModelFolder,
            WorkingModelFolder = caseDir,
            AssemblyFileName = AssemblyRel
        };
        var swService = new SolidWorksService(opts);
        Action<string> logger = msg =>
        {
            if (msg.Contains("错误") || msg.Contains("失败") || msg.Contains("保存完成") || msg.Contains("Progress"))
                Console.WriteLine($"  [{caseId}] {msg}");
        };

        // Ensure SolidWorks is connected & close any leftover open docs under caseDir before cleaning folder
        await swService.EnsureSolidWorksAsync(logger);
        if (Directory.Exists(caseDir))
        {
            await swService.CloseDocumentsUnderFolderAsync(caseDir, logger);
            Directory.Delete(caseDir, recursive: true);
        }
        Directory.CreateDirectory(caseDir);
        CopyDirectory(MasterModelFolder, caseDir);

        var asmPath = Path.Combine(caseDir, AssemblyRel);

        var opened = await swService.OpenAssemblyAsync(asmPath, logger);
        if (!opened)
            throw new InvalidOperationException($"OpenAssemblyAsync failed for {caseId}: {swService.GetLastOpenFailureMessage()}");

        var heal = await swService.EnsureWorkingCopyParametricHealedAsync(caseDir, MasterModelFolder, logger);
        if (!heal.Succeeded)
            throw new InvalidOperationException($"Heal failed for {caseId}: {heal.ErrorMessage}");

        int dimCount = 0;
        bool dimOk = true;
        if (applyDims)
        {
            var plan = FiveDomainSolidWorksPlanService.BuildPlanFromCustomTarget(label, caseId, activeProject: null, target);
            var reqs = await FiveDomainSolidWorksPlanService.BuildDimensionUpdateRequestsAsync(
                plan, caseDir, swService, logger, CancellationToken.None, MasterModelFolder);
            dimCount = reqs.Count;
            Console.WriteLine($"  [{caseId}] Applying {dimCount} dimension updates across {plan.DomainChanges.Count} domains...");
            dimOk = await swService.UpdateDimensionsAsync(reqs, logger);
            if (!dimOk)
                throw new InvalidOperationException($"UpdateDimensionsAsync failed for {caseId}: {swService.LastDimensionOperationMessage}");
        }

        var state = FiveDomainStateRecord.FromParameterTarget(target, caseId);
        var matRes = await swService.SyncAssemblyMaterialsAsync(asmPath, state, logger);
        if (!matRes.Succeeded)
            throw new InvalidOperationException($"SyncAssemblyMaterialsAsync failed for {caseId}: {matRes.FailureReason}");

        // Run pair-level InterferenceDetectionManager on SolidWorksService's own COM STA thread using its live _swApp!
        Console.WriteLine($"  [{caseId}] Running SolidWorks B-rep InterferenceDetectionManager (pair-level export)...");
        var pairs = await RunInterferenceDetectionOnServiceThreadAsync(swService, asmPath, caseDir);

        // Close docs under caseDir before next case
        await swService.CloseDocumentsUnderFolderAsync(caseDir, logger);
        sw.Stop();

        var totalVol = pairs.Sum(p => p.VolumeCm3);
        return new CasePairAuditResult(
            CaseId: caseId,
            DisplayName: label,
            SwAssemblyMassKg: matRes.AssemblyMassKg,
            MaterialUpdatedParts: matRes.UpdatedPartCount,
            MaterialFailedParts: matRes.FailedPartCount,
            DimUpdatesRequested: dimCount,
            DimUpdateSucceeded: dimOk,
            InterferenceCount: pairs.Count,
            TotalInterferenceVolCm3: Math.Round(totalVol, 4),
            ElapsedMs: sw.ElapsedMilliseconds,
            Pairs: pairs);
    }

    private static async Task<List<InterferencePairRecord>> RunInterferenceDetectionOnServiceThreadAsync(
        SolidWorksService swService, string expectedAsmPath, string caseDir)
    {
        var dispField = typeof(SolidWorksService).GetField("_cadDispatcher", BindingFlags.NonPublic | BindingFlags.Instance)
            ?? throw new InvalidOperationException("Missing _cadDispatcher field.");
        var appField = typeof(SolidWorksService).GetField("_swApp", BindingFlags.NonPublic | BindingFlags.Instance)
            ?? throw new InvalidOperationException("Missing _swApp field.");

        var lazyDisp = (Lazy<Task<Dispatcher>>)dispField.GetValue(swService)!;
        var dispatcher = await lazyDisp.Value;

        return await dispatcher.InvokeAsync(() =>
        {
            var swApp = appField.GetValue(swService) as ISldWorks
                ?? throw new InvalidOperationException("SolidWorksService._swApp is null.");
            var activeDoc = swApp.ActiveDoc as IModelDoc2
                ?? throw new InvalidOperationException("No active document in SolidWorks.");
            var activePath = Path.GetFullPath(activeDoc.GetPathName());
            if (!string.Equals(activePath, Path.GetFullPath(expectedAsmPath), StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException($"Active doc mismatch! Expected={expectedAsmPath}, Actual={activePath}");

            var asm = (IAssemblyDoc)activeDoc;
            var mgr = asm.InterferenceDetectionManager;
            mgr.TreatCoincidenceAsInterference = false;
            mgr.TreatSubAssembliesAsComponents = false;
            mgr.IncludeMultibodyPartInterferences = true;
            mgr.MakeInterferingPartsTransparent = false;
            mgr.CreateFastenersFolder = false;
            mgr.IgnoreHiddenBodies = true;
            mgr.ShowIgnoredInterferences = false;

            var rawObj = mgr.GetInterferences();
            var list = new List<InterferencePairRecord>();
            var normCaseDir = Path.GetFullPath(caseDir).TrimEnd('\\') + "\\";

            if (rawObj is object[] arr)
            {
                int idx = 0;
                foreach (var o in arr)
                {
                    if (o is not IInterference inf) continue;
                    idx++;
                    double volCm3 = Math.Round(inf.Volume * 1e6, 5);
                    bool isFastener = false;
                    try { isFastener = inf.IsFastener; } catch { }

                    var compsObj = inf.Components as object[] ?? [];
                    var names = new List<(string Name, string Rel)>();
                    foreach (var cObj in compsObj)
                    {
                        if (cObj is not IComponent2 c) continue;
                        var cname = c.Name2 ?? "<unknown>";
                        var cpath = c.GetPathName() ?? "";
                        var rel = cpath;
                        try
                        {
                            var full = Path.GetFullPath(cpath);
                            if (full.StartsWith(normCaseDir, StringComparison.OrdinalIgnoreCase))
                                rel = full[normCaseDir.Length..];
                        }
                        catch { }
                        names.Add((cname, rel));
                    }
                    while (names.Count < 2) names.Add(("<single/multibody>", ""));

                    if (string.Compare(names[0].Name, names[1].Name, StringComparison.OrdinalIgnoreCase) > 0)
                    {
                        (names[0], names[1]) = (names[1], names[0]);
                    }

                    var pairKey = $"{names[0].Name} || {names[1].Name}";
                    var cat = ClassifyPair(names[0].Rel, names[1].Rel, names[0].Name, names[1].Name, isFastener);
                    list.Add(new InterferencePairRecord(
                        Index: idx,
                        PairKey: pairKey,
                        CompA: names[0].Name,
                        CompB: names[1].Name,
                        PartARel: names[0].Rel,
                        PartBRel: names[1].Rel,
                        VolumeCm3: volCm3,
                        IsFastener: isFastener,
                        Category: cat));
                }
            }
            mgr.Done();
            return list;
        });
    }

    private static string ClassifyPair(string relA, string relB, string nameA, string nameB, bool isFastener)
    {
        var both = $"{relA} | {relB} | {nameA} | {nameB}";
        if (relA.Contains("12-方管50×50×5-6187", StringComparison.OrdinalIgnoreCase) &&
            relB.Contains("12-方管50×50×5-6187", StringComparison.OrdinalIgnoreCase))
            return "OEM_DUPLICATE_TUBE";

        if (isFastener ||
            both.Contains("螺栓", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("螺母", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("垫圈", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("GB_", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("销", StringComparison.OrdinalIgnoreCase))
            return "FASTENER_OR_HARDWARE";

        if (both.Contains("轮", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("减速", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("电机", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("轨道", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("轴承", StringComparison.OrdinalIgnoreCase))
            return "DRIVE_OR_TRACK_CLEARANCE";

        if (both.Contains("法兰", StringComparison.OrdinalIgnoreCase))
            return "FLANGE_JOINT_INTERFACE";

        if (both.Contains("门架", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("型钢", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("槽钢", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("筋板", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("8-板-8", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("2-板-8", StringComparison.OrdinalIgnoreCase))
            return "PORTAL_OR_STIFFENER_INTERFACE";

        if (both.Contains("花纹", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("踏板", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("中间板", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("翻盖", StringComparison.OrdinalIgnoreCase) ||
            both.Contains("踢脚", StringComparison.OrdinalIgnoreCase))
            return "WALKWAY_PLATE_OR_STAIR_CONTACT";

        if (both.Contains("方管", StringComparison.OrdinalIgnoreCase))
            return "TUBE_TO_TUBE_WELD_JOINT";

        return "OTHER_STRUCTURAL_CONTACT";
    }

    private static void WriteDiffReports(
        CasePairAuditResult c0,
        CasePairAuditResult c1,
        CasePairAuditResult c4,
        MasterFp beforeFp,
        MasterFp afterFp)
    {
        var diffC1 = CompareCase(c0, c1);
        var diffC4 = CompareCase(c0, c4);

        var summaryObj = new
        {
            GeneratedAt = DateTime.Now.ToString("O"),
            MasterModelVerifiedUntouched = beforeFp == afterFp,
            MasterFileCount = beforeFp.FileCount,
            MasterAsmSha256 = beforeFp.AsmSha256,
            C0 = new { c0.SwAssemblyMassKg, c0.InterferenceCount, c0.TotalInterferenceVolCm3 },
            C1 = new
            {
                c1.SwAssemblyMassKg, c1.InterferenceCount, c1.TotalInterferenceVolCm3,
                DeltaVolCm3 = Math.Round(c1.TotalInterferenceVolCm3 - c0.TotalInterferenceVolCm3, 4),
                AddedPairCount = diffC1.Added.Count,
                RemovedPairCount = diffC1.Removed.Count,
                ChangedPairCount = diffC1.Changed.Count,
                AddedPairs = diffC1.Added,
                RemovedPairs = diffC1.Removed,
                ChangedPairs = diffC1.Changed
            },
            C4 = new
            {
                c4.SwAssemblyMassKg, c4.InterferenceCount, c4.TotalInterferenceVolCm3,
                DeltaVolCm3 = Math.Round(c4.TotalInterferenceVolCm3 - c0.TotalInterferenceVolCm3, 4),
                AddedPairCount = diffC4.Added.Count,
                RemovedPairCount = diffC4.Removed.Count,
                ChangedPairCount = diffC4.Changed.Count,
                AddedByCategory = diffC4.Added.GroupBy(x => x.Category).Select(g => new
                {
                    Category = g.Key,
                    Count = g.Count(),
                    TotalVolCm3 = Math.Round(g.Sum(x => x.VolumeCm3), 4)
                }).OrderByDescending(x => x.TotalVolCm3).ToList(),
                ChangedByCategory = diffC4.Changed.GroupBy(x => x.Category).Select(g => new
                {
                    Category = g.Key,
                    Count = g.Count(),
                    DeltaVolCm3 = Math.Round(g.Sum(x => x.DeltaVolCm3), 4)
                }).OrderByDescending(x => Math.Abs(x.DeltaVolCm3)).ToList(),
                RemovedByCategory = diffC4.Removed.GroupBy(x => x.Category).Select(g => new
                {
                    Category = g.Key,
                    Count = g.Count(),
                    TotalVolCm3 = Math.Round(g.Sum(x => x.VolumeCm3), 4)
                }).ToList(),
                AddedPairs = diffC4.Added,
                RemovedPairs = diffC4.Removed,
                ChangedPairs = diffC4.Changed
            }
        };

        var jsonPath = Path.Combine(OutDir, "sw_pair_audit_diff_report.json");
        File.WriteAllText(jsonPath, JsonSerializer.Serialize(summaryObj, JsonOpts), new UTF8Encoding(false));

        // Write C4 pair-level CSV for easy inspection & thesis table generation
        var csv = new StringBuilder();
        csv.AppendLine("status,category,pair_key,part_a,part_b,vol_c0_cm3,vol_c4_cm3,delta_vol_cm3,is_fastener");
        foreach (var p in diffC4.Added.OrderByDescending(x => x.VolumeCm3))
            csv.AppendLine($"ADDED,{p.Category},\"{p.PairKey}\",\"{p.PartARel}\",\"{p.PartBRel}\",0,{p.VolumeCm3:F4},{p.VolumeCm3:F4},{p.IsFastener}");
        foreach (var p in diffC4.Changed.OrderByDescending(x => Math.Abs(x.DeltaVolCm3)))
            csv.AppendLine($"CHANGED,{p.Category},\"{p.PairKey}\",\"{p.PartARel}\",\"{p.PartBRel}\",{p.VolBaseCm3:F4},{p.VolNewCm3:F4},{p.DeltaVolCm3:F4},{p.IsFastener}");
        foreach (var p in diffC4.Removed.OrderByDescending(x => x.VolumeCm3))
            csv.AppendLine($"REMOVED,{p.Category},\"{p.PairKey}\",\"{p.PartARel}\",\"{p.PartBRel}\",{p.VolumeCm3:F4},0,{-p.VolumeCm3:F4},{p.IsFastener}");
        File.WriteAllText(Path.Combine(OutDir, "sw_pair_audit_diff_C4_pairs.csv"), csv.ToString(), new UTF8Encoding(true));

        // Write clean Markdown summary
        var md = new StringBuilder();
        md.AppendLine("# SolidWorks 2018 逐对 B-rep 干涉审计报告（C0 / C1 / C4）");
        md.AppendLine();
        md.AppendLine($"- **只读母版零污染核验**：`{beforeFp.FileCount} -> {afterFp.FileCount}` 文件，主装配 SHA-256 `{beforeFp.AsmSha256}` 完全一致。");
        md.AppendLine($"- **C0 母型基线**：总质量 `{c0.SwAssemblyMassKg:F2} kg`，总干涉对 `{c0.InterferenceCount}` 处，总干涉体积 `{c0.TotalInterferenceVolCm3:F3} cm³`。");
        md.AppendLine($"- **C1 壁厚内缩 (70×70×4)**：总质量 `{c1.SwAssemblyMassKg:F2} kg`，总干涉对 `{c1.InterferenceCount}` 处，总干涉体积 `{c1.TotalInterferenceVolCm3:F3} cm³`（`ΔV = {c1.TotalInterferenceVolCm3 - c0.TotalInterferenceVolCm3:+0.000;-0.000;0.000} cm³`）；**新增干涉对 = `{diffC1.Added.Count}` 处，消失干涉对 = `{diffC1.Removed.Count}` 处，既有对体积变化 = `{diffC1.Changed.Count}` 处**。");
        md.AppendLine($"- **C4 全 8 域扩廓换材 (80×80×6 + 5083 铝板)**：总质量 `{c4.SwAssemblyMassKg:F2} kg`，总干涉对 `{c4.InterferenceCount}` 处，总干涉体积 `{c4.TotalInterferenceVolCm3:F3} cm³`（`ΔV_raw = {c4.TotalInterferenceVolCm3 - c0.TotalInterferenceVolCm3:+0.000;-0.000;0.000} cm³`）；**新增干涉对 = `{diffC4.Added.Count}` 处，消失干涉对 = `{diffC4.Removed.Count}` 处，既有对体积变化 = `{diffC4.Changed.Count}` 处**。");
        md.AppendLine();
        md.AppendLine("## C4 相对 C0 逐类干涉变动拆解");
        md.AppendLine();
        md.AppendLine("| 变动类型 | 工程位置分类 | 干涉对数 | 净体积变动 ΔV (cm³) |");
        md.AppendLine("| :--- | :--- | :---: | :---: |");
        foreach (var g in diffC4.Added.GroupBy(x => x.Category).OrderByDescending(g => g.Sum(x => x.VolumeCm3)))
            md.AppendLine($"| 新增干涉对 (ADDED) | `{g.Key}` | {g.Count()} | +{g.Sum(x => x.VolumeCm3):F3} |");
        foreach (var g in diffC4.Changed.GroupBy(x => x.Category).OrderByDescending(g => Math.Abs(g.Sum(x => x.DeltaVolCm3))))
            md.AppendLine($"| 既有对体积变化 (CHANGED) | `{g.Key}` | {g.Count()} | {g.Sum(x => x.DeltaVolCm3):+0.000;-0.000;0.000} |");
        foreach (var g in diffC4.Removed.GroupBy(x => x.Category).OrderByDescending(g => g.Sum(x => x.VolumeCm3)))
            md.AppendLine($"| 消失干涉对 (REMOVED) | `{g.Key}` | {g.Count()} | -{g.Sum(x => x.VolumeCm3):F3} |");

        File.WriteAllText(Path.Combine(OutDir, "sw_pair_audit_summary.md"), md.ToString(), new UTF8Encoding(false));
        Console.WriteLine($"[Summary] Written to {Path.Combine(OutDir, "sw_pair_audit_summary.md")}");
    }

    private sealed record ChangedPair(
        string PairKey, string PartARel, string PartBRel, string Category, bool IsFastener,
        double VolBaseCm3, double VolNewCm3, double DeltaVolCm3);

    private sealed record PairDiff(
        List<InterferencePairRecord> Added,
        List<InterferencePairRecord> Removed,
        List<ChangedPair> Changed);

    private static PairDiff CompareCase(CasePairAuditResult baseRes, CasePairAuditResult newRes)
    {
        // Group by PairKey (handles rare duplicate component pair entries by summing volume)
        var baseMap = baseRes.Pairs
            .GroupBy(p => p.PairKey, StringComparer.OrdinalIgnoreCase)
            .ToDictionary(g => g.Key, g => g.First() with { VolumeCm3 = Math.Round(g.Sum(x => x.VolumeCm3), 5) }, StringComparer.OrdinalIgnoreCase);
        var newMap = newRes.Pairs
            .GroupBy(p => p.PairKey, StringComparer.OrdinalIgnoreCase)
            .ToDictionary(g => g.Key, g => g.First() with { VolumeCm3 = Math.Round(g.Sum(x => x.VolumeCm3), 5) }, StringComparer.OrdinalIgnoreCase);

        var added = new List<InterferencePairRecord>();
        var removed = new List<InterferencePairRecord>();
        var changed = new List<ChangedPair>();

        foreach (var kv in newMap)
        {
            if (!baseMap.TryGetValue(kv.Key, out var b))
            {
                added.Add(kv.Value);
            }
            else
            {
                var dv = Math.Round(kv.Value.VolumeCm3 - b.VolumeCm3, 5);
                if (Math.Abs(dv) > 1e-3)
                {
                    changed.Add(new ChangedPair(kv.Key, kv.Value.PartARel, kv.Value.PartBRel, kv.Value.Category, kv.Value.IsFastener, b.VolumeCm3, kv.Value.VolumeCm3, dv));
                }
            }
        }
        foreach (var kv in baseMap)
        {
            if (!newMap.ContainsKey(kv.Key))
            {
                removed.Add(kv.Value);
            }
        }
        return new PairDiff(added, removed, changed);
    }

    private sealed record MasterFp(int FileCount, string AsmSha256, DateTime MaxWriteUtc);

    private static MasterFp FingerprintMasterFolder(string root)
    {
        var files = Directory.GetFiles(root, "*", SearchOption.AllDirectories);
        var maxUtc = files.Max(f => File.GetLastWriteTimeUtc(f));
        var asmPath = Path.Combine(root, AssemblyRel);
        using var sha = SHA256.Create();
        using var fs = File.OpenRead(asmPath);
        var hash = Convert.ToHexString(sha.ComputeHash(fs));
        return new MasterFp(files.Length, hash, maxUtc);
    }

    private static void CopyDirectory(string src, string dst)
    {
        Directory.CreateDirectory(dst);
        foreach (var dir in Directory.GetDirectories(src, "*", SearchOption.AllDirectories))
            Directory.CreateDirectory(dir.Replace(src, dst));
        foreach (var file in Directory.GetFiles(src, "*", SearchOption.AllDirectories))
            File.Copy(file, file.Replace(src, dst), overwrite: true);
    }
}
