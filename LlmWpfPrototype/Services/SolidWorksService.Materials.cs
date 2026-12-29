using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using SolidWorks.Interop.sldworks;
using SolidWorks.Interop.swconst;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services;

public sealed partial class SolidWorksService
{
    /// <summary>
    /// Task 1: Writes per-domain GB/custom engineering materials from VehicleMaterialCatalogService
    /// into every active .SLDPRT inside the current project's isolated SolidWorks working assembly,
    /// writes BOM custom properties, rebuilds &amp; saves parts and top-level assembly,
    /// and reads back authoritative SolidWorks 3D assembly total mass, zone mass breakdown, and center of mass.
    ///
    /// Strictly compatible with SolidWorks 2018 SP0 (v26) COM vtable:
    ///   - Uses IComponent2.GetSuppression() (vtable[33], never GetSuppression2)
    ///   - Uses IPartDoc.SetMaterialPropertyName2 / GetMaterialPropertyName2 (SW 2007+)
    ///   - Uses IModelDocExtension.CreateMassProperty() (SW 2005+, never CreateMassProperty2)
    ///   - Uses ICustomPropertyManager.Add3 (SW 2014+)
    /// </summary>
    public async Task<SolidWorksMaterialSyncResult> SyncAssemblyMaterialsAsync(
        string assemblyPath,
        FiveDomainStateRecord materialState,
        Action<string>? logWriter = null,
        CancellationToken cancellationToken = default)
    {
        if (!IsCadThread)
        {
            return await RunCadCommandAsync(
                () => SyncAssemblyMaterialsAsync(assemblyPath, materialState, logWriter, cancellationToken),
                cancellationToken);
        }

        cancellationToken.ThrowIfCancellationRequested();
        var stopwatch = Stopwatch.StartNew();
        var effectiveState = materialState ?? FiveDomainStateRecord.CreateBaseline();
        var signature = SolidWorksMaterialZoneClassifier.ComputeMaterialSignature(effectiveState);

        var result = new SolidWorksMaterialSyncResult
        {
            AssemblyPath = assemblyPath ?? string.Empty,
            MaterialSignature = signature,
            TrussMaterialCode = effectiveState.TrussMaterialCode,
            PortalMaterialCode = effectiveState.PortalMaterialCode,
            GuardrailMaterialCode = effectiveState.GuardrailMaterialCode,
            PlateMaterialCode = effectiveState.EffectivePlateMaterialCode
        };

        try
        {
            if (string.IsNullOrWhiteSpace(assemblyPath) || !File.Exists(assemblyPath))
            {
                result.FailureReason = $"未找到本项目工作总装配体文件：{assemblyPath}。";
                return result;
            }

            if (string.IsNullOrWhiteSpace(_workingModelFolder))
            {
                result.FailureReason = "当前项目尚未初始化独立 SolidWorks 工作副本目录。";
                return result;
            }

            EnsureSafeWorkingFilePath(assemblyPath);

            // 1. Refresh project-local SolidWorks custom material database (.sldmat) on non-C working drive
            logWriter?.Invoke("[Progress] 正在生成本机 SolidWorks 国标/自定义材料库 (.sldmat)...");
            var materialDbPath = SolidWorksMaterialLibraryBuilder.EnsureDatabaseFile(_workingModelFolder);
            result.MaterialDatabasePath = materialDbPath;
            WriteLog(logWriter, $"已生成 SolidWorks 专用国标材料库：{materialDbPath}");

            // 2. Ensure working assembly is open and active in SolidWorks
            var assembly = TryGetActiveWorkingAssemblyWithoutThrowing(assemblyPath);
            if (assembly is null)
            {
                logWriter?.Invoke("[Progress] 正在启动 SolidWorks 并打开当前项目工作总装配体...");
                var opened = await OpenAssemblyAsync(assemblyPath, logWriter, cancellationToken);
                if (!opened)
                {
                    var openErr = GetLastOpenFailureMessage();
                    result.FailureReason = string.IsNullOrWhiteSpace(openErr)
                        ? "无法自动打开本项目工作总装配体，请确认 SolidWorks 正常运行后重试。"
                        : openErr;
                    return result;
                }

                assembly = RequireActiveWorkingAssembly(assemblyPath);
            }

            // 2.5 Register the material database directory in SolidWorks Material Databases search path
            //     so SolidWorks 2018+ loads Bridge_GB_Materials.sldmat immediately in the current session.
            EnsureMaterialDatabaseFolderRegistered(_swApp!, Path.GetDirectoryName(materialDbPath)!, logWriter);

            // 3. Scan all active assembly components once (resolving any lightweight sub-assemblies first)
            logWriter?.Invoke("[Progress] 正在扫描总装配体所有活动零件清单...");
            var (byPath, totalRawComponents) = ScanAssemblyComponentsByPath(assembly, cancellationToken);
            var resolvedAnySubAssembly = false;
            using (SuspendFeatureTreeUpdates(assembly))
            {
                foreach (var kvp in byPath)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    if (!kvp.Key.EndsWith(".sldasm", StringComparison.OrdinalIgnoreCase)) continue;
                    foreach (var comp in kvp.Value)
                    {
                        var st = GetComponentSuppressionState(comp);
                        if (st is swComponentSuppressionState_e.swComponentLightweight or swComponentSuppressionState_e.swComponentFullyLightweight)
                        {
                            comp.SetSuppression2((int)swComponentSuppressionState_e.swComponentResolved);
                            resolvedAnySubAssembly = true;
                        }
                    }
                }
            }
            if (resolvedAnySubAssembly)
            {
                (byPath, totalRawComponents) = ScanAssemblyComponentsByPath(assembly, cancellationToken);
            }
            WriteLog(logWriter, $"材质回写扫描完成：RawComponents={totalRawComponents}，UniquePaths={byPath.Count}");

            // Filter to unique .SLDPRT paths inside _workingModelFolder with at least 1 non-suppressed instance
            var partTargets = new List<(string PartPath, List<IComponent2> ActiveComponents, string PreferredConfig)>();
            var suppressedUniqueCount = 0;
            foreach (var kvp in byPath.OrderBy(k => k.Key, StringComparer.OrdinalIgnoreCase))
            {
                cancellationToken.ThrowIfCancellationRequested();
                var candidatePath = kvp.Key;
                if (!candidatePath.EndsWith(".sldprt", StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }

                if (!WorkspaceSafetyPolicy.Within(candidatePath, _workingModelFolder) ||
                    (!string.IsNullOrWhiteSpace(_initialModelFolder) && WorkspaceSafetyPolicy.Within(candidatePath, _initialModelFolder)))
                {
                    WriteLog(logWriter, $"跳过工作副本目录外零件：{candidatePath}");
                    continue;
                }

                var activeComps = new List<IComponent2>();
                var preferredConfig = string.Empty;
                foreach (var comp in kvp.Value)
                {
                    var state = GetComponentSuppressionState(comp);
                    if (state == swComponentSuppressionState_e.swComponentSuppressed)
                    {
                        continue;
                    }

                    activeComps.Add(comp);
                    if (string.IsNullOrWhiteSpace(preferredConfig))
                    {
                        try
                        {
                            var rc = comp.ReferencedConfiguration;
                            if (!string.IsNullOrWhiteSpace(rc))
                            {
                                preferredConfig = rc;
                            }
                        }
                        catch (COMException)
                        {
                        }
                    }
                }

                if (activeComps.Count == 0)
                {
                    suppressedUniqueCount++;
                    continue;
                }

                partTargets.Add((candidatePath, activeComps, preferredConfig));
            }

            result.TotalUniqueParts = partTargets.Count;
            result.SkippedSuppressedCount = suppressedUniqueCount;
            result.TotalActiveInstances = partTargets.Sum(t => t.ActiveComponents.Count);

            if (partTargets.Count == 0)
            {
                result.FailureReason = "当前工作总装配体中未扫描到可写入的活动 .SLDPRT 零件。";
                return result;
            }

            // 4. Write materials & BOM custom properties to each unique active part
            var zoneMap = new Dictionary<string, SolidWorksZoneMassSummary>(StringComparer.OrdinalIgnoreCase);
            using (SuspendFeatureTreeUpdates(assembly))
            {
                for (var i = 0; i < partTargets.Count; i++)
                {
                    cancellationToken.ThrowIfCancellationRequested();
                    var (partPath, activeComps, preferredConfig) = partTargets[i];
                    var fileName = Path.GetFileName(partPath);
                    var relativePath = GetRelativePathSafe(_workingModelFolder, partPath);
                    var classification = SolidWorksMaterialZoneClassifier.ClassifyPart(partPath, _workingModelFolder, effectiveState);

                    if (i == 0 || i == partTargets.Count - 1 || (i + 1) % 10 == 0)
                    {
                        logWriter?.Invoke($"[Progress] 正在回写 SolidWorks 零件材质 ({i + 1}/{partTargets.Count})：{fileName} → {classification.MaterialSpec.Code}");
                    }

                    var itemResult = new SolidWorksPartMaterialAssignment
                    {
                        PartPath = partPath,
                        RelativePath = relativePath,
                        PartFileName = fileName,
                        ZoneKey = classification.ZoneKey,
                        ZoneDisplayName = classification.ZoneDisplayName,
                        MaterialCode = classification.MaterialSpec.Code,
                        MaterialDisplayName = classification.MaterialSpec.DisplayName,
                        DensityKgPerM3 = classification.MaterialSpec.DensityKgPerM3,
                        InstanceCount = activeComps.Count,
                        IsFixedHardware = classification.IsFixedHardware
                    };

                    try
                    {
                        EnsureSafeWorkingFilePath(partPath);
                        if (File.Exists(partPath) && (File.GetAttributes(partPath) & FileAttributes.ReadOnly) != 0)
                        {
                            throw new InvalidOperationException("零件文件为只读属性，无法保存材质。");
                        }

                        var partModel = ResolveOrOpenPartModel(activeComps, partPath, logWriter);
                        if (partModel is not IPartDoc partDoc)
                        {
                            throw new InvalidOperationException("未能解析或加载该零件模型文档（IPartDoc）。");
                        }
                        EnsureSafeDocumentOperation(partModel, logWriter);

                        var targetConfig = !string.IsNullOrWhiteSpace(preferredConfig)
                            ? preferredConfig
                            : TryGetActiveConfigurationName(partModel);
                        if (string.IsNullOrWhiteSpace(targetConfig) || targetConfig.StartsWith('<'))
                        {
                            targetConfig = string.Empty;
                        }

                        // Read previous material name for audit trail & incremental skip optimization
                        string prevDb = string.Empty;
                        try
                        {
                            itemResult.PreviousMaterial = partDoc.GetMaterialPropertyName2(targetConfig, out prevDb) ?? string.Empty;
                        }
                        catch (COMException)
                        {
                            itemResult.PreviousMaterial = string.Empty;
                        }

                        var alreadyAssignedExact =
                            string.Equals(itemResult.PreviousMaterial, classification.MaterialSpec.Code, StringComparison.OrdinalIgnoreCase) &&
                            !string.IsNullOrWhiteSpace(prevDb) &&
                            prevDb.Contains(Path.GetFileNameWithoutExtension(SolidWorksMaterialLibraryBuilder.DatabaseFileName), StringComparison.OrdinalIgnoreCase);

                        if (alreadyAssignedExact)
                        {
                            itemResult.AppliedMaterial = itemResult.PreviousMaterial;
                        }
                        else
                        {
                            // Apply custom GB/AI material from Bridge_GB_Materials.sldmat
                            partDoc.SetMaterialPropertyName2(targetConfig, materialDbPath, classification.MaterialSpec.Code);
                            string verifyDb = string.Empty;
                            var appliedName = partDoc.GetMaterialPropertyName2(targetConfig, out verifyDb) ?? string.Empty;

                            // Fallback to active config ("") if named config didn't take effect
                            if (!string.Equals(appliedName, classification.MaterialSpec.Code, StringComparison.OrdinalIgnoreCase) &&
                                !string.IsNullOrEmpty(targetConfig))
                            {
                                partDoc.SetMaterialPropertyName2(string.Empty, materialDbPath, classification.MaterialSpec.Code);
                                appliedName = partDoc.GetMaterialPropertyName2(string.Empty, out verifyDb) ?? string.Empty;
                            }

                            if (!string.Equals(appliedName, classification.MaterialSpec.Code, StringComparison.OrdinalIgnoreCase))
                            {
                                throw new InvalidOperationException(
                                    $"SolidWorks 材质回读不一致：期望 '{classification.MaterialSpec.Code}'，实际 '{appliedName}'（库 '{verifyDb}'）。");
                            }

                            itemResult.AppliedMaterial = appliedName;

                            // Write standard BOM custom properties (consumed by SolidWorks drawings & Phase 2/3 BOM exporters)
                            WritePartMaterialCustomProperties(partModel, targetConfig, classification);

                            // Rebuild part so density & mass properties refresh immediately
                            partModel.ForceRebuild3(false);
                        }

                        // Read back single-part mass & volume in SI (kg, m^3)
                        if (TryReadModelMassProperties(partModel, out var partMassKg, out var partVolM3, out _, out _))
                        {
                            itemResult.SinglePartMassKg = partMassKg;
                            itemResult.SinglePartVolumeM3 = partVolM3;
                            itemResult.TotalZoneInstanceMassKg = partMassKg * activeComps.Count;
                        }

                        // Save updated part silently (only when modified)
                        if (!alreadyAssignedExact)
                        {
                            var saveErrors = 0;
                            var saveWarnings = 0;
                            var saved = partModel.Save3((int)swSaveAsOptions_e.swSaveAsOptions_Silent, ref saveErrors, ref saveWarnings);
                            if (!saved || saveErrors != 0)
                            {
                                WriteLog(logWriter, $"警告：零件保存返回异常 Saved={saved} Errors={saveErrors} Warnings={saveWarnings} Path={fileName}");
                            }
                        }

                        itemResult.Succeeded = true;
                        result.UpdatedPartCount++;

                        // Aggregate per-zone mass breakdown
                        var zoneBucketKey = $"{classification.ZoneKey}|{classification.MaterialSpec.Code}";
                        if (!zoneMap.TryGetValue(zoneBucketKey, out var zoneSummary))
                        {
                            zoneSummary = new SolidWorksZoneMassSummary
                            {
                                ZoneKey = classification.ZoneKey,
                                ZoneDisplayName = classification.ZoneDisplayName,
                                MaterialCode = classification.MaterialSpec.Code,
                                DensityKgPerM3 = classification.MaterialSpec.DensityKgPerM3
                            };
                            zoneMap[zoneBucketKey] = zoneSummary;
                        }

                        zoneSummary.UniquePartCount++;
                        zoneSummary.InstanceCount += activeComps.Count;
                        zoneSummary.TotalMassKg += itemResult.TotalZoneInstanceMassKg;
                        zoneSummary.TotalVolumeM3 += itemResult.SinglePartVolumeM3 * activeComps.Count;
                    }
                    catch (Exception ex) when (ex is not (AccessViolationException or OperationCanceledException))
                    {
                        itemResult.Succeeded = false;
                        itemResult.ErrorMessage = ex.Message;
                        result.FailedPartCount++;
                        WriteLog(logWriter, $"零件材质回写失败：{fileName} -> {ex.Message}");
                    }

                    result.PartResults.Add(itemResult);
                }
            }

            // 5. Force rebuild top-level assembly & read authoritative 3D assembly Mass, Volume, Surface Area, Center of Mass
            logWriter?.Invoke("[Progress] 正在重建总装配体并读取实测总重与三维质心...");
            assembly.ForceRebuild3(false);

            if (TryReadModelMassProperties(assembly, out var asmMassKg, out var asmVolM3, out var asmAreaM2, out var comMm))
            {
                result.AssemblyMassKg = Math.Round(asmMassKg, 3);
                result.AssemblyVolumeM3 = Math.Round(asmVolM3, 6);
                result.AssemblySurfaceAreaM2 = Math.Round(asmAreaM2, 3);
                result.CenterOfMassXMm = Math.Round(comMm[0], 2);
                result.CenterOfMassYMm = Math.Round(comMm[1], 2);
                result.CenterOfMassZMm = Math.Round(comMm[2], 2);
            }

            // Save top-level assembly silently so assembly cache & mass properties persist on disk
            var asmErrors = 0;
            var asmWarnings = 0;
            assembly.Save3((int)swSaveAsOptions_e.swSaveAsOptions_Silent, ref asmErrors, ref asmWarnings);
            WriteLog(logWriter, $"总装配体保存完成：Errors={asmErrors}，Warnings={asmWarnings}，实测总重={result.AssemblyMassKg:0.00} kg，质心=({result.CenterOfMassXMm:0.0}, {result.CenterOfMassYMm:0.0}, {result.CenterOfMassZMm:0.0}) mm");

            // Order zone breakdown in intuitive vehicle order
            var zoneOrder = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase)
            {
                [SolidWorksMaterialZoneClassifier.ZoneTruss] = 1,
                [SolidWorksMaterialZoneClassifier.ZonePortal] = 2,
                [SolidWorksMaterialZoneClassifier.ZoneWalkwayPlate] = 3,
                [SolidWorksMaterialZoneClassifier.ZoneGuardrail] = 4,
                [SolidWorksMaterialZoneClassifier.ZoneHardware] = 5
            };
            result.ZoneBreakdown = zoneMap.Values
                .OrderBy(z => zoneOrder.GetValueOrDefault(z.ZoneKey, 99))
                .ThenBy(z => z.MaterialCode, StringComparer.OrdinalIgnoreCase)
                .ToList();
            result.TheoreticalPartSumMassKg = Math.Round(result.ZoneBreakdown.Sum(z => z.TotalMassKg), 3);

            // Reset component index so subsequent dimension reads see freshly rebuilt docs
            _assemblyComponentIndex = null;

            stopwatch.Stop();
            result.ElapsedMs = stopwatch.ElapsedMilliseconds;
            result.Succeeded = result.UpdatedPartCount > 0 && result.FailedPartCount == 0 && result.AssemblyMassKg > 10.0;
            if (!result.Succeeded && string.IsNullOrWhiteSpace(result.FailureReason))
            {
                result.FailureReason = result.FailedPartCount > 0
                    ? $"部分零件材质写入失败（成功 {result.UpdatedPartCount} 件，失败 {result.FailedPartCount} 件）。"
                    : "总装配体质量属性读取异常，请确认装配体已完成完全解析并重建。";
            }

            return result;
        }
        catch (OperationCanceledException)
        {
            stopwatch.Stop();
            result.ElapsedMs = stopwatch.ElapsedMilliseconds;
            result.Succeeded = false;
            result.FailureReason = "用户已取消 SolidWorks 材质回写操作。";
            throw;
        }
        catch (Exception ex) when (ex is not AccessViolationException)
        {
            stopwatch.Stop();
            result.ElapsedMs = stopwatch.ElapsedMilliseconds;
            result.Succeeded = false;
            result.FailureReason = ex.Message;
            WriteException(logWriter, "同步 SolidWorks 零件材质失败。", ex);
            return result;
        }
    }

    private void EnsureSafeWorkingFilePath(string filePath)
    {
        WorkspaceSafetyPolicy.RejectLinks(filePath);
        if (!WorkspaceSafetyPolicy.Within(filePath, _workingModelFolder))
        {
            throw new InvalidOperationException($"安全保护：目标模型不在当前项目工作副本目录内，禁止写入：{filePath}");
        }
        if (!string.IsNullOrWhiteSpace(_initialModelFolder) &&
            WorkspaceSafetyPolicy.Within(filePath, _initialModelFolder))
        {
            throw new InvalidOperationException($"安全保护：目标模型位于受保护的初始母版目录内，禁止写入：{filePath}");
        }
    }

    private static void EnsureMaterialDatabaseFolderRegistered(SldWorks app, string materialFolder, Action<string>? logWriter)
    {
        if (string.IsNullOrWhiteSpace(materialFolder))
        {
            return;
        }

        try
        {
            var normalizedTarget = Path.TrimEndingDirectorySeparator(Path.GetFullPath(materialFolder));
            var currentRaw = app.GetUserPreferenceStringValue((int)swUserPreferenceStringValue_e.swFileLocationsMaterialDatabases) ?? string.Empty;
            var entries = currentRaw
                .Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
                .Where(e =>
                {
                    // Prune stale deleted temp/project _bridge_materials folders so SW search path stays clean
                    if (e.EndsWith(SolidWorksMaterialLibraryBuilder.SubFolderName, StringComparison.OrdinalIgnoreCase) &&
                        !Directory.Exists(e))
                    {
                        return false;
                    }
                    return true;
                })
                .ToList();

            var alreadyPresent = entries.Any(e =>
                string.Equals(Path.TrimEndingDirectorySeparator(e), normalizedTarget, StringComparison.OrdinalIgnoreCase));
            if (!alreadyPresent)
            {
                entries.Add(normalizedTarget);
            }

            var updated = string.Join(";", entries);
            if (!string.Equals(updated, currentRaw, StringComparison.Ordinal))
            {
                app.SetUserPreferenceStringValue((int)swUserPreferenceStringValue_e.swFileLocationsMaterialDatabases, updated);
                WriteLog(logWriter, $"已在 SolidWorks 材料库搜索路径注册国标材质目录：{normalizedTarget}");
            }

            // Trigger SolidWorks to refresh its material database cache in-session
            _ = app.GetMaterialDatabases();
        }
        catch (Exception ex) when (ex is not AccessViolationException)
        {
            WriteLog(logWriter, $"注册 SolidWorks 材料库路径时出现非致命异常：{ex.Message}");
        }
    }

    private IModelDoc2? TryGetActiveWorkingAssemblyWithoutThrowing(string expectedAssemblyPath)
    {
        try
        {
            return RequireActiveWorkingAssembly(expectedAssemblyPath);
        }
        catch
        {
            return null;
        }
    }

    private IModelDoc2? ResolveOrOpenPartModel(
        IReadOnlyList<IComponent2> activeComponents,
        string partPath,
        Action<string>? logWriter)
    {
        foreach (var comp in activeComponents)
        {
            var state = GetComponentSuppressionState(comp);
            if (state is swComponentSuppressionState_e.swComponentLightweight
                or swComponentSuppressionState_e.swComponentFullyLightweight)
            {
                var status = comp.SetSuppression2((int)swComponentSuppressionState_e.swComponentResolved);
                if (status != (int)swSuppressionError_e.swSuppressionChangeOk)
                {
                    WriteLog(logWriter, $"轻化组件解析返回状态码 {status}：{comp.Name2}");
                }
            }

            if (comp.GetModelDoc2() is IModelDoc2 loaded &&
                string.Equals(NormalizeFilePath(loaded.GetPathName()), NormalizeFilePath(partPath), StringComparison.OrdinalIgnoreCase))
            {
                return loaded;
            }
        }

        // Fallback: check already-open documents in the SolidWorks session
        var opened = GetOpenedDocumentByPath(partPath);
        if (opened is not null)
        {
            return opened;
        }

        return null;
    }

    private static void WritePartMaterialCustomProperties(
        IModelDoc2 partModel,
        string configName,
        SolidWorksPartZoneClassification classification)
    {
        try
        {
            var ext = partModel.Extension;
            if (ext is null) return;

            // Write to document-level ("") custom properties (standard SolidWorks BOM / title-block binding)
            var docProps = ext.CustomPropertyManager[string.Empty];
            if (docProps is not null)
            {
                SetCustomPropSafe(docProps, "材料", classification.MaterialSpec.Code);
                SetCustomPropSafe(docProps, "Material", classification.MaterialSpec.Code);
                SetCustomPropSafe(docProps, "材料名称", classification.MaterialSpec.DisplayName);
                SetCustomPropSafe(docProps, "材料标准", classification.MaterialSpec.StandardRef);
                SetCustomPropSafe(docProps, "结构部位", classification.ZoneDisplayName);
            }

            // Also mirror to active configuration properties when named configuration exists
            if (!string.IsNullOrWhiteSpace(configName))
            {
                var cfgProps = ext.CustomPropertyManager[configName];
                if (cfgProps is not null)
                {
                    SetCustomPropSafe(cfgProps, "材料", classification.MaterialSpec.Code);
                    SetCustomPropSafe(cfgProps, "Material", classification.MaterialSpec.Code);
                    SetCustomPropSafe(cfgProps, "结构部位", classification.ZoneDisplayName);
                }
            }
        }
        catch (COMException)
        {
            // Non-fatal: material database assignment itself already succeeded
        }
    }

    private static void SetCustomPropSafe(ICustomPropertyManager mgr, string name, string value)
    {
        mgr.Add3(
            name,
            (int)swCustomInfoType_e.swCustomInfoText,
            value ?? string.Empty,
            (int)swCustomPropertyAddOption_e.swCustomPropertyDeleteAndAdd);
    }

    private static bool TryReadModelMassProperties(
        IModelDoc2 document,
        out double massKg,
        out double volumeM3,
        out double surfaceAreaM2,
        out double[] centerOfMassMm)
    {
        massKg = 0;
        volumeM3 = 0;
        surfaceAreaM2 = 0;
        centerOfMassMm = [0, 0, 0];

        try
        {
            var ext = document.Extension;
            if (ext is null) return false;
            var mp = ext.CreateMassProperty();
            if (mp is null) return false;

            // Always enforce MKS system units: Mass=kg, Volume=m^3, Area=m^2, CoM=m
            mp.UseSystemUnits = true;
            var m = mp.Mass;
            var v = mp.Volume;
            var a = mp.SurfaceArea;
            if (!double.IsFinite(m) || m < 0) return false;

            massKg = m;
            volumeM3 = double.IsFinite(v) && v >= 0 ? v : 0;
            surfaceAreaM2 = double.IsFinite(a) && a >= 0 ? a : 0;

            if (mp.CenterOfMass is double[] com && com.Length >= 3)
            {
                centerOfMassMm =
                [
                    double.IsFinite(com[0]) ? com[0] * 1000.0 : 0,
                    double.IsFinite(com[1]) ? com[1] * 1000.0 : 0,
                    double.IsFinite(com[2]) ? com[2] * 1000.0 : 0
                ];
            }

            return true;
        }
        catch (COMException)
        {
            return false;
        }
    }

    private static string GetRelativePathSafe(string rootFolder, string filePath)
    {
        try
        {
            return Path.GetRelativePath(rootFolder, filePath);
        }
        catch
        {
            return Path.GetFileName(filePath);
        }
    }
}
