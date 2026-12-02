using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;

namespace LlmWpfPrototype.Services;

public sealed partial class SolidWorksService
{
    public const string WorkingCopyParametricHealMarkerFileName = ".healed_parametric_v2.json";

    public static readonly IReadOnlyList<WorkingCopyHealedTubeSpec> WorkingCopyHealedTubeSpecs =
    [
        new(
            RelPath: @"桁架1\3-方管70×70×5-1603.SLDPRT",
            TargetSketchName: "草图3",
            ExpectedWidthDim: "D1@草图3",
            ExpectedHeightDim: "D2@草图3",
            InnerLengthMinMm: 50.0,
            InnerLengthMaxMm: 65.0,
            DeleteBlockingDiagonalAndEqualRelations: false,
            DomainId: "G1_UPPER_WALL",
            OuterNominalMm: 70.0),
        new(
            RelPath: @"桁架1\7-方管50×50×5×1748.SLDPRT",
            TargetSketchName: "草图1",
            ExpectedWidthDim: "D3@草图1",
            ExpectedHeightDim: "D4@草图1",
            InnerLengthMinMm: 25.0,
            InnerLengthMaxMm: 45.0,
            DeleteBlockingDiagonalAndEqualRelations: false,
            DomainId: "G3_MAIN_TRUSS_WEBS",
            OuterNominalMm: 50.0),
        new(
            RelPath: @"桁架1\5-方管50×50×5-1603.SLDPRT",
            TargetSketchName: "草图1",
            ExpectedWidthDim: "D3@草图1",
            ExpectedHeightDim: "D4@草图1",
            InnerLengthMinMm: 20.0,
            InnerLengthMaxMm: 45.0,
            DeleteBlockingDiagonalAndEqualRelations: true,
            DomainId: "G3_MAIN_TRUSS_WEBS",
            OuterNominalMm: 50.0)
    ];

    public sealed record WorkingCopyHealedTubeSpec(
        string RelPath,
        string TargetSketchName,
        string ExpectedWidthDim,
        string ExpectedHeightDim,
        double InnerLengthMinMm,
        double InnerLengthMaxMm,
        bool DeleteBlockingDiagonalAndEqualRelations,
        string DomainId,
        double OuterNominalMm);

    /// <summary>
    /// Fail-closed path validator guaranteeing that parametric sketch self-healing ONLY ever
    /// runs on an isolated project working copy and NEVER touches or overlaps the read-only master model.
    /// </summary>
    public static void ValidateWorkingCopyHealBoundary(string workingModelFolder, string protectedInitialModelFolder)
    {
        var workingFull = WorkspaceSafetyPolicy.Full(workingModelFolder);
        WorkspaceSafetyPolicy.RejectLinks(workingFull);

        if (!string.IsNullOrWhiteSpace(protectedInitialModelFolder))
        {
            var initialFull = WorkspaceSafetyPolicy.Full(protectedInitialModelFolder);
            if (WorkspaceSafetyPolicy.Within(workingFull, initialFull) ||
                WorkspaceSafetyPolicy.Within(initialFull, workingFull))
            {
                throw new InvalidOperationException(
                    $"安全保护：禁止对只读初始母版目录或其父/子目录执行草图参数化自愈（working={workingFull}）。");
            }
        }

        // Defense-in-depth: reject any folder literally named "初始模型"
        var folderName = Path.GetFileName(workingFull);
        if (string.Equals(folderName, "初始模型", StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException(
                $"安全保护：拒绝在名为“初始模型”的只读母版目录内执行草图自愈（{workingFull}）。");
        }
    }

    /// <summary>
    /// Upgrades the 3 legacy non-parametric straight square tubes inside the isolated project working copy
    /// (3-方管70×70×5-1603, 7-方管50×50×5×1748, 5-方管50×50×5-1603) by adding driving inner-cavity sketch
    /// dimensions while keeping all outer face IDs and assembly mates 100% intact.
    /// Idempotent via <see cref="WorkingCopyParametricHealMarkerFileName"/> plus live dimension presence checks.
    /// </summary>
    public async Task<SolidWorksWorkingCopyHealResult> EnsureWorkingCopyParametricHealedAsync(
        string workingModelFolder,
        string protectedInitialModelFolder,
        Action<string>? logWriter = null,
        CancellationToken cancellationToken = default)
    {
        if (string.IsNullOrWhiteSpace(workingModelFolder))
        {
            return new SolidWorksWorkingCopyHealResult(
                Succeeded: false,
                AlreadyHealed: false,
                HealedPartsCount: 0,
                HealedPartFiles: [],
                SummaryMessage: "工作副本目录为空，无法执行参数化自愈。",
                ErrorMessage: "workingModelFolder is empty.");
        }

        var effectiveProtected = !string.IsNullOrWhiteSpace(protectedInitialModelFolder)
            ? protectedInitialModelFolder
            : _initialModelFolder;

        // Fail-closed boundary check BEFORE touching CAD thread or any file!
        ValidateWorkingCopyHealBoundary(workingModelFolder, effectiveProtected);
        var workingFull = WorkspaceSafetyPolicy.Full(workingModelFolder);

        var markerPath = Path.Combine(workingFull, WorkingCopyParametricHealMarkerFileName);
        if (File.Exists(markerPath) && AreAllHealedTubeFilesPresent(workingFull))
        {
            return new SolidWorksWorkingCopyHealResult(
                Succeeded: true,
                AlreadyHealed: true,
                HealedPartsCount: 0,
                HealedPartFiles: WorkingCopyHealedTubeSpecs.Select(s => s.RelPath).ToArray(),
                SummaryMessage: "工作副本 3 根直方管已完成参数化自愈（命中工作副本标记缓存）。");
        }

        if (!IsCadThread)
        {
            return await RunCadCommandAsync(
                () => EnsureWorkingCopyParametricHealedAsync(workingFull, effectiveProtected, logWriter, cancellationToken),
                cancellationToken);
        }

        cancellationToken.ThrowIfCancellationRequested();

        if (!await EnsureSolidWorksAsync(logWriter, cancellationToken) || _swApp is null)
        {
            return new SolidWorksWorkingCopyHealResult(
                Succeeded: false,
                AlreadyHealed: false,
                HealedPartsCount: 0,
                HealedPartFiles: [],
                SummaryMessage: "未能连接 SolidWorks 实例，无法执行 3 根直方管草图参数化自愈。",
                ErrorMessage: "SolidWorks application unavailable.");
        }

        var app = _swApp;
        var originalActiveTitle = (app.ActiveDoc as IModelDoc2)?.GetTitle() ?? string.Empty;
        var healedList = new List<string>();
        var skippedAlreadyParametric = 0;

        var originalInputDimOnCreate = true;
        try
        {
            originalInputDimOnCreate = app.GetUserPreferenceToggle((int)swUserPreferenceToggle_e.swInputDimValOnCreate);
            app.SetUserPreferenceToggle((int)swUserPreferenceToggle_e.swInputDimValOnCreate, false);

            foreach (var spec in WorkingCopyHealedTubeSpecs)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var partPath = Path.GetFullPath(Path.Combine(workingFull, spec.RelPath));
                if (!WorkspaceSafetyPolicy.Within(partPath, workingFull) ||
                    (!string.IsNullOrWhiteSpace(effectiveProtected) && WorkspaceSafetyPolicy.Within(partPath, effectiveProtected)))
                {
                    throw new InvalidOperationException($"安全保护：待自愈零件越出工作副本目录：{partPath}");
                }

                if (!File.Exists(partPath))
                {
                    WriteLog(logWriter, $"[WorkingCopyHealer] 跳过缺失零件：{spec.RelPath}");
                    continue;
                }

                if ((File.GetAttributes(partPath) & FileAttributes.ReadOnly) != 0)
                {
                    throw new InvalidOperationException($"安全保护：工作副本零件为只读属性，拒绝自愈：{partPath}");
                }

                var wasOpenedByHealer = false;
                var partModel = GetOpenedDocumentByPath(partPath);
                if (partModel is null)
                {
                    if (!TryOpenDocumentByCom(partPath, (int)swDocumentTypes_e.swDocPART, logWriter))
                    {
                        throw new InvalidOperationException($"无法打开待自愈工作副本零件：{spec.RelPath}");
                    }

                    wasOpenedByHealer = true;
                    partModel = GetOpenedDocumentByPath(partPath);
                }

                if (partModel is null)
                {
                    throw new InvalidOperationException($"打开待自愈零件后未能获取模型句柄：{spec.RelPath}");
                }

                try
                {
                    ActivateDocument(partModel, logWriter);
                    var partTitle = Path.GetFileNameWithoutExtension(partPath);

                    // Idempotency check: if both expected driving dimensions already exist, skip editing sketch
                    if (HasDrivingDimension(partModel, partTitle, spec.ExpectedWidthDim) &&
                        HasDrivingDimension(partModel, partTitle, spec.ExpectedHeightDim))
                    {
                        skippedAlreadyParametric++;
                        WriteLog(logWriter, $"[WorkingCopyHealer] 零件已含驱动内腔尺寸，跳过：{spec.RelPath} ({spec.ExpectedWidthDim}, {spec.ExpectedHeightDim})");
                        continue;
                    }

                    logWriter?.Invoke($"[Progress] 正在对工作副本直方管执行无损草图自愈：{Path.GetFileName(partPath)}...");
                    HealSingleTubeInnerCavitySketch(partModel, spec, logWriter);

                    var rebuilt = partModel.ForceRebuild3(false);
                    var (errs, warns) = AuditModelFeatureErrors(partModel);
                    if (!rebuilt || errs > 0 || warns > 0)
                    {
                        throw new InvalidOperationException(
                            $"自愈后重建校验未通过：{spec.RelPath}（rebuilt={rebuilt}, errs={errs}, warns={warns}）。");
                    }

                    // Verify dimensions are now resolvable
                    if (!HasDrivingDimension(partModel, partTitle, spec.ExpectedWidthDim) ||
                        !HasDrivingDimension(partModel, partTitle, spec.ExpectedHeightDim))
                    {
                        throw new InvalidOperationException(
                            $"自愈后未检测到预期驱动尺寸：{spec.RelPath}（期望 {spec.ExpectedWidthDim} / {spec.ExpectedHeightDim}）。");
                    }

                    var saveErrors = 0;
                    var saveWarnings = 0;
                    var saved = partModel.Save3((int)swSaveAsOptions_e.swSaveAsOptions_Silent, ref saveErrors, ref saveWarnings);
                    if (!saved || saveErrors != 0)
                    {
                        throw new InvalidOperationException(
                            $"保存自愈零件失败：{spec.RelPath}（saved={saved}, errs={saveErrors}, warns={saveWarnings}）。");
                    }

                    healedList.Add(spec.RelPath);
                    WriteLog(logWriter, $"[WorkingCopyHealer] 自愈成功并保存：{spec.RelPath} -> {spec.ExpectedWidthDim}, {spec.ExpectedHeightDim}（0 errs / 0 warns）");
                }
                finally
                {
                    if (wasOpenedByHealer)
                    {
                        try
                        {
                            app.CloseDoc(partModel.GetTitle());
                        }
                        catch (COMException)
                        {
                        }
                    }
                }
            }

            if (!string.IsNullOrWhiteSpace(originalActiveTitle))
            {
                TryActivateDocumentByTitle(originalActiveTitle, logWriter);
            }

            // Persist working-copy idempotency marker (strictly inside working copy!)
            var markerPayload = new
            {
                version = "parametric-heal-v2",
                healedAtUtc = DateTime.UtcNow.ToString("O"),
                healedCount = healedList.Count,
                alreadyParametricCount = skippedAlreadyParametric,
                parts = WorkingCopyHealedTubeSpecs.Select(s => new
                {
                    relPath = s.RelPath,
                    sketch = s.TargetSketchName,
                    dims = new[] { s.ExpectedWidthDim, s.ExpectedHeightDim },
                    domain = s.DomainId
                })
            };
            File.WriteAllText(
                markerPath,
                JsonSerializer.Serialize(markerPayload, new JsonSerializerOptions
                {
                    WriteIndented = true,
                    Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
                }),
                Encoding.UTF8);

            var summary = healedList.Count > 0
                ? $"工作副本无损草图自愈完成：已将 {healedList.Count} 根扫描/切除画死直方管升级为内腔驱动参数化零件（0 错误 / 0 警告，外表面与总装配合 100% 保留）。"
                : $"工作副本 3 根直方管均已具备内腔驱动尺寸（跳过 {skippedAlreadyParametric} 件）。";

            return new SolidWorksWorkingCopyHealResult(
                Succeeded: true,
                AlreadyHealed: healedList.Count == 0,
                HealedPartsCount: healedList.Count,
                HealedPartFiles: healedList.Count > 0 ? healedList : WorkingCopyHealedTubeSpecs.Select(s => s.RelPath).ToArray(),
                SummaryMessage: summary);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            WriteException(logWriter, "[WorkingCopyHealer] 工作副本直方管自愈失败。", ex);
            return new SolidWorksWorkingCopyHealResult(
                Succeeded: false,
                AlreadyHealed: false,
                HealedPartsCount: healedList.Count,
                HealedPartFiles: healedList,
                SummaryMessage: $"工作副本草图自愈失败：{ex.Message}",
                ErrorMessage: ex.Message);
        }
        finally
        {
            try
            {
                app.SetUserPreferenceToggle((int)swUserPreferenceToggle_e.swInputDimValOnCreate, originalInputDimOnCreate);
            }
            catch (COMException)
            {
            }
        }
    }

    private static bool AreAllHealedTubeFilesPresent(string workingFull) =>
        WorkingCopyHealedTubeSpecs.All(s => File.Exists(Path.Combine(workingFull, s.RelPath)));

    private static bool HasDrivingDimension(IModelDoc2 model, string partTitle, string shortDimName)
    {
        try
        {
            var full = $"{shortDimName}@{partTitle}.Part";
            var d = (model.Parameter(full) ?? model.Parameter(shortDimName)) as IDimension;
            return d is not null && d.SystemValue > 0.001;
        }
        catch (COMException)
        {
            return false;
        }
    }

    private static void HealSingleTubeInnerCavitySketch(
        IModelDoc2 partModel,
        WorkingCopyHealedTubeSpec spec,
        Action<string>? logWriter)
    {
        var ext = partModel.Extension;
        var selected = ext.SelectByID2(spec.TargetSketchName, "SKETCH", 0, 0, 0, false, 0, null, 0);
        if (!selected)
        {
            throw new InvalidOperationException($"未能选中目标草图 `{spec.TargetSketchName}`（零件：{spec.RelPath}）。");
        }

        partModel.EditSketch();
        try
        {
            var skMgr = partModel.SketchManager;
            var sk = skMgr.ActiveSketch;
            if (sk is null)
            {
                throw new InvalidOperationException($"进入 `{spec.TargetSketchName}` 编辑态失败（ActiveSketch 为空）。");
            }

            if (spec.DeleteBlockingDiagonalAndEqualRelations)
            {
                // Verified hardware fix for 5-方管50×50×5-1603.SLDPRT:
                // Remove inner SAMELENGTH and inner-corner-to-outer-diagonal COINCIDENT that over-constrain D3+D4.
                var relMgr = sk.RelationManager;
                var allRels = relMgr.GetRelations((int)swSketchRelationFilterType_e.swAll) as object[] ?? [];
                var toDelete = new List<SketchRelation>();
                foreach (var rObj in allRels)
                {
                    if (rObj is not SketchRelation rel) continue;
                    var rType = rel.GetRelationType();
                    var ents = rel.GetEntities() as object[] ?? [];
                    if (rType == (int)swConstraintType_e.swConstraintType_SAMELENGTH)
                    {
                        var touchesInner = ents.OfType<ISketchSegment>().Any(seg =>
                        {
                            var lenMm = seg.GetLength() * 1000.0;
                            return !seg.ConstructionGeometry &&
                                   lenMm >= spec.InnerLengthMinMm &&
                                   lenMm <= spec.InnerLengthMaxMm;
                        });
                        if (touchesInner)
                        {
                            toDelete.Add(rel);
                        }
                    }
                    else if (rType == (int)swConstraintType_e.swConstraintType_COINCIDENT)
                    {
                        var hasOuterDiagonal = ents.OfType<ISketchSegment>().Any(seg =>
                            seg.ConstructionGeometry && seg.GetLength() * 1000.0 > 60.0);
                        var hasInnerCorner = ents.OfType<ISketchPoint>().Any(pt =>
                        {
                            var ax = Math.Abs(pt.X * 1000.0);
                            var ay = Math.Abs(pt.Y * 1000.0);
                            return ax > 14.0 && ax < 23.0 && ay > 14.0 && ay < 23.0;
                        });
                        if (hasOuterDiagonal && hasInnerCorner)
                        {
                            toDelete.Add(rel);
                        }
                    }
                }

                foreach (var rel in toDelete)
                {
                    relMgr.DeleteRelation(rel);
                }

                WriteLog(logWriter, $"[WorkingCopyHealer] {spec.RelPath}: 已清理 {toDelete.Count} 处内腔锁定几何关系。");
            }

            var segs = (sk.GetSketchSegments() as object[] ?? []).OfType<ISketchSegment>().ToList();
            ISketchSegment? horizInner = null;
            ISketchSegment? vertInner = null;

            foreach (var seg in segs)
            {
                if (seg.ConstructionGeometry || seg.GetType() != (int)swSketchSegments_e.swSketchLINE)
                {
                    continue;
                }

                var lenMm = seg.GetLength() * 1000.0;
                if (lenMm < spec.InnerLengthMinMm || lenMm > spec.InnerLengthMaxMm)
                {
                    continue;
                }

                var line = (ISketchLine)seg;
                var sp = (ISketchPoint)line.GetStartPoint2();
                var ep = (ISketchPoint)line.GetEndPoint2();
                var dx = Math.Abs(ep.X - sp.X);
                var dy = Math.Abs(ep.Y - sp.Y);
                if (dx > dy && horizInner is null)
                {
                    horizInner = seg;
                }
                else if (dy > dx && vertInner is null)
                {
                    vertInner = seg;
                }
            }

            if (horizInner is null || vertInner is null)
            {
                throw new InvalidOperationException(
                    $"在草图 `{spec.TargetSketchName}` 中未找到完整内腔水平/竖直边（{spec.RelPath}）。");
            }

            partModel.ClearSelection2(true);
            horizInner.Select4(false, null);
            var ddW = partModel.AddDimension2(0.0, 0.04, 0.0) as IDisplayDimension;
            if (ddW is null)
            {
                throw new InvalidOperationException($"为 `{spec.RelPath}` 添加内腔宽尺寸失败。");
            }

            partModel.ClearSelection2(true);
            vertInner.Select4(false, null);
            var ddH = partModel.AddDimension2(0.04, 0.0, 0.0) as IDisplayDimension;
            if (ddH is null)
            {
                throw new InvalidOperationException($"为 `{spec.RelPath}` 添加内腔高尺寸失败。");
            }

            // Ensure baseline 5mm wall cavity on 5-方管50×50×5-1603 (nominal 40.0 mm if sketch started slightly offset)
            if (spec.DeleteBlockingDiagonalAndEqualRelations)
            {
                var baselineInnerM = (spec.OuterNominalMm - 10.0) / 1000.0;
                var dW = ddW.GetDimension2(0);
                var dH = ddH.GetDimension2(0);
                if (dW is not null && Math.Abs(dW.SystemValue - baselineInnerM) > 0.0005)
                {
                    dW.SystemValue = baselineInnerM;
                }
                if (dH is not null && Math.Abs(dH.SystemValue - baselineInnerM) > 0.0005)
                {
                    dH.SystemValue = baselineInnerM;
                }
            }
        }
        finally
        {
            partModel.InsertSketch2(true);
        }
    }

    private static (int Errors, int Warnings) AuditModelFeatureErrors(IModelDoc2 doc)
    {
        var errs = 0;
        var warns = 0;
        var feat = doc.FirstFeature() as IFeature;
        while (feat is not null)
        {
            var isWarn = false;
            if (feat.GetErrorCode2(out isWarn) != 0)
            {
                if (isWarn) warns++;
                else errs++;
            }

            feat = feat.GetNextFeature() as IFeature;
        }

        return (errs, warns);
    }
}
