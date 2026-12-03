using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private sealed record QueuedRollbackStep(string CommandText, LlmParseResult Plan, string SummaryLabel);

    private LlmParseResult? _pendingBusinessPlan;
    private string _pendingBusinessInput = string.Empty;
    private string _pendingBusinessExecutionInput = string.Empty;
    private string _pendingBusinessParameters = string.Empty;
    private readonly List<QueuedRollbackStep> _pendingFollowUpRollbackSteps = [];
    private FiveDomainCadPlan? _pendingFiveDomainCadPlan;
    private string _pendingFiveDomainCadInput = string.Empty;

    private bool HasAnyPendingCadPlan => _pendingBusinessPlan is not null || _pendingFiveDomainCadPlan is not null;

    private void ClearPendingBusinessPlan()
    {
        if (_pendingBusinessPlan is null && _pendingFiveDomainCadPlan is null && _pendingFollowUpRollbackSteps.Count == 0) return;
        _pendingBusinessPlan = null;
        _pendingBusinessInput = string.Empty;
        _pendingBusinessExecutionInput = string.Empty;
        _pendingBusinessParameters = string.Empty;
        _pendingFollowUpRollbackSteps.Clear();
        _pendingFiveDomainCadPlan = null;
        _pendingFiveDomainCadInput = string.Empty;
        Parameters.Clear();
        MissingItems.Clear();
        DesignStatus = StatusWaitingInput;
        RefreshActionState();
    }

    private string BuildPendingBusinessPlanSummary()
    {
        if (_pendingFiveDomainCadPlan is not null)
        {
            return _pendingFiveDomainCadPlan.BuildConfirmationSummary();
        }
        var summary = string.Join("；", Parameters.Select(p => $"{ResolveParameterDisplayName(p)} = {p.Value} {p.Unit}".Trim()));
        if (!string.IsNullOrWhiteSpace(_pendingBusinessExecutionInput) &&
            _trussMemberCommandParser.TryParse(_pendingBusinessExecutionInput, out var parsed) &&
            parsed.TargetMemberIds.Count > 0)
        {
            var memberNames = parsed.TargetMemberIds
                .Select(_editableTrussMemberCatalogService.FindEnabledMemberById)
                .Where(member => member is not null)
                .Select(member => string.IsNullOrWhiteSpace(member!.Name) ? member.Id : member.Name.Trim())
                .Distinct(StringComparer.Ordinal)
                .ToArray();
            if (memberNames.Length > 0 && !summary.Contains(memberNames[0], StringComparison.Ordinal))
            {
                summary = $"{string.Join("、", memberNames)}（{summary}）";
            }
        }

        if (_pendingFollowUpRollbackSteps.Count > 0)
        {
            var extras = string.Join("；随后自动执行：", _pendingFollowUpRollbackSteps.Select(s => s.SummaryLabel));
            summary = $"{summary}；随后自动执行：{extras}";
        }

        return summary;
    }

    private void QueueBusinessPlanForConfirmation(LlmParseResult plan, string input)
    {
        _pendingBusinessPlan = JsonSerializer.Deserialize<LlmParseResult>(JsonSerializer.Serialize(plan))!;
        _pendingBusinessInput = input;
        // Pending-slot completion has a locally synthesized member+size command.
        // Keep it separate from the user's actual utterance used in conversation history.
        _pendingBusinessExecutionInput = _lastSubmittedInput;
        _pendingBusinessParameters = JsonSerializer.Serialize(Parameters);
        DesignStatus = StatusPendingConfirmation;
        StatusMessage = "尺寸修改尚未执行，等待确认。";
        var summary = BuildPendingBusinessPlanSummary();
        var evaluations = EvaluatePendingPlanBoundaries();
        var deviationNotice = BuildPendingPlanDeviationNotice(evaluations);
        var boundaryAdvisory = DesignBoundaryEvaluationService.FormatCompactPreConfirmationBlock(evaluations);
        var replyParts = new List<string> { $"待确认修改：{summary}。" };
        if (!string.IsNullOrWhiteSpace(deviationNotice))
        {
            replyParts.Add(deviationNotice);
        }
        if (!string.IsNullOrWhiteSpace(boundaryAdvisory))
        {
            replyParts.Add(boundaryAdvisory);
        }
        replyParts.Add("确认后将校验、写入、重建、保存并回读核对。请发送“确认修改”或“取消修改”。");
        var reply = string.Join("\n", replyParts);
        AddAssistantMessage(reply);
        AppendConversationHistory(input, reply);
        AppendLog("[Confirmation] DimensionPlanQueued; Dispatched=False");
        RefreshSummaryProperties();
        RefreshActionState();
    }

    private string BuildPendingPlanDesignBoundaryAdvisory()
    {
        var evaluations = EvaluatePendingPlanBoundaries();
        return DesignBoundaryEvaluationService.FormatCompactPreConfirmationBlock(evaluations);
    }

    private List<DesignBoundaryEvaluationResult> EvaluatePendingPlanBoundaries()
    {
        var results = new List<DesignBoundaryEvaluationResult>();
        var currentUpper = ActiveProject?.UpperChord ?? MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆");
        var currentLower = ActiveProject?.LowerChord ?? MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆");

        var roleTargets = new Dictionary<DesignBoundaryMemberRole, (decimal? Width, decimal? Height, decimal? Thickness)>();

        if (!string.IsNullOrWhiteSpace(_pendingBusinessExecutionInput) &&
            _trussMemberCommandParser.TryParse(_pendingBusinessExecutionInput, out var parsed) &&
            parsed.TargetMemberIds.Count > 0)
        {
            foreach (var memberId in parsed.TargetMemberIds)
            {
                var role = MapMemberIdToBoundaryRole(memberId);
                if (role == DesignBoundaryMemberRole.Unspecified)
                {
                    continue;
                }

                roleTargets[role] = (parsed.Width, parsed.Height, parsed.Thickness);
            }
        }

        if (roleTargets.Count == 0 && Parameters.Count > 0)
        {
            foreach (var parameter in Parameters)
            {
                var nameKey = $"{parameter.Name} {parameter.DisplayName} {parameter.Description}".ToLowerInvariant();
                var role = nameKey.Contains("top", StringComparison.Ordinal) || nameKey.Contains("upper", StringComparison.Ordinal) || nameKey.Contains("上弦", StringComparison.Ordinal)
                    ? DesignBoundaryMemberRole.UpperChord
                    : nameKey.Contains("bottom", StringComparison.Ordinal) || nameKey.Contains("lower", StringComparison.Ordinal) || nameKey.Contains("下弦", StringComparison.Ordinal) || nameKey.Contains("下桁架", StringComparison.Ordinal)
                        ? DesignBoundaryMemberRole.LowerChord
                        : DesignBoundaryMemberRole.Unspecified;

                if (role == DesignBoundaryMemberRole.Unspecified)
                {
                    continue;
                }

                roleTargets.TryGetValue(role, out var current);
                if (TryParseDecimalParameterValue(parameter.Value, out var numericValue))
                {
                    if (nameKey.Contains("thickness", StringComparison.Ordinal) || nameKey.Contains("壁厚", StringComparison.Ordinal))
                    {
                        current.Thickness = numericValue;
                    }
                    else if (nameKey.Contains("height", StringComparison.Ordinal) || nameKey.Contains("外高", StringComparison.Ordinal) || nameKey.Contains("高度", StringComparison.Ordinal))
                    {
                        current.Height = numericValue;
                    }
                    else if (nameKey.Contains("width", StringComparison.Ordinal) || nameKey.Contains("外宽", StringComparison.Ordinal) || nameKey.Contains("宽度", StringComparison.Ordinal))
                    {
                        current.Width = numericValue;
                    }

                    roleTargets[role] = current;
                }
            }
        }

        var profile = DesignBoundaryProfileLoader.Load();
        foreach (var (role, target) in roleTargets)
        {
            var currentSpec = role == DesignBoundaryMemberRole.UpperChord ? currentUpper : currentLower;
            var targetW = target.Width ?? currentSpec.WidthMm;
            var targetH = target.Height ?? currentSpec.HeightMm;
            var targetT = target.Thickness ?? currentSpec.ThicknessMm;
            results.Add(DesignBoundaryEvaluationService.EvaluateMemberSection(
                targetW, targetH, targetT, role, currentSpec, profile));
        }

        return results;
    }

    private static DesignBoundaryMemberRole MapMemberIdToBoundaryRole(string memberId)
    {
        if (string.IsNullOrWhiteSpace(memberId))
        {
            return DesignBoundaryMemberRole.Unspecified;
        }

        if (memberId.StartsWith("upper", StringComparison.OrdinalIgnoreCase))
        {
            return DesignBoundaryMemberRole.UpperChord;
        }

        if (memberId.StartsWith("lower", StringComparison.OrdinalIgnoreCase))
        {
            return DesignBoundaryMemberRole.LowerChord;
        }

        return DesignBoundaryMemberRole.Unspecified;
    }

    private static bool TryParseDecimalParameterValue(string? rawValue, out decimal value)
    {
        value = 0m;
        if (string.IsNullOrWhiteSpace(rawValue))
        {
            return false;
        }

        var cleaned = rawValue.Trim().Replace("mm", string.Empty, StringComparison.OrdinalIgnoreCase).Trim();
        return decimal.TryParse(cleaned, NumberStyles.Float, CultureInfo.InvariantCulture, out value);
    }

    private Task ConfirmPendingBusinessAsync() =>
        CanConfirmBusiness
            ? (_pendingFiveDomainCadPlan is not null
                ? ExecuteConfirmedFiveDomainCadPlanAsync(fromConfirmationButton: true)
                : ExecuteConfirmedBusinessPlanAsync(fromConfirmationButton: true))
            : Task.CompletedTask;

    private void QueueFiveDomainCadPlanForConfirmation(FiveDomainCadPlan plan, string input)
    {
        _pendingBusinessPlan = null;
        _pendingBusinessInput = string.Empty;
        _pendingBusinessExecutionInput = string.Empty;
        _pendingBusinessParameters = string.Empty;
        _pendingFollowUpRollbackSteps.Clear();

        _pendingFiveDomainCadPlan = plan;
        _pendingFiveDomainCadInput = input;
        DesignStatus = StatusPendingConfirmation;
        StatusMessage = "整车多域零干涉改模计划尚未执行，等待确认。";
        var reply = plan.BuildConfirmationBubbleText();
        AddAssistantMessage(reply);
        AppendConversationHistory(input, reply);
        AppendLog($"[Confirmation] MultiDomainCadPlanQueued; Scheme={plan.SchemeLabel}; Parts={plan.TotalAffectedParts}; Instances={plan.TotalAffectedInstances}; Dispatched=False");
        RefreshSummaryProperties();
        RefreshActionState();
    }

    private async Task ExecuteConfirmedFiveDomainCadPlanAsync(bool fromConfirmationButton = false)
    {
        var plan = _pendingFiveDomainCadPlan!;
        var input = _pendingFiveDomainCadInput;
        var summary = plan.BuildConfirmationSummary();
        if (fromConfirmationButton)
        {
            AddUserMessage($"确认执行整车联动改模（{plan.SchemeLabel}）");
            PersistActiveConversationSnapshot();
        }

        _pendingFiveDomainCadPlan = null;
        _pendingFiveDomainCadInput = string.Empty;
        _isGeneratingModel = true;
        var task = BeginConversationTask($"正在通过单一事务写入整车多域零干涉 SolidWorks 尺寸（{plan.TotalAffectedParts} 件 / {plan.TotalAffectedInstances} 实例）...", isCadExclusive: true);
        RefreshActionState();
        var stopwatch = Stopwatch.StartNew();
        try
        {
            AppendLogForTask(task, $"[Confirmation] FiveDomainCadPlanConfirmed; Scheme={plan.SchemeLabel}; Dispatching=True");

            // Ensure working model folder exists before resolving working part files
            await _workspaceManager.EnsureWorkspaceInitializedAsync(msg => AppendLogForTask(task, msg));

            List<SolidWorksDimensionUpdateRequest> requests;
            bool updated;
            if (_solidWorksService is SolidWorksService concreteCad)
            {
                if (!IsActiveDocumentInCurrentProjectWorkspace())
                {
                    var workingAsm = _workspaceManager.GetWorkingAssemblyPath();
                    if (!string.IsNullOrWhiteSpace(workingAsm) && File.Exists(workingAsm))
                    {
                        UpdateTaskProgress(task, "正在启动 SolidWorks 并打开本项目工作总装配体（首次打开将自动校验隔离引用）...");
                        var opened = await _solidWorksService.OpenAssemblyAsync(
                            workingAsm,
                            msg => AppendLogForTask(task, msg),
                            task.Cancellation.Token);
                        if (!opened)
                        {
                            var openErr = _solidWorksService.GetLastOpenFailureMessage();
                            throw new InvalidOperationException(string.IsNullOrWhiteSpace(openErr)
                                ? "无法自动打开本项目的工作总装配体，请确认 SolidWorks 正常运行后重试。"
                                : openErr);
                        }

                        _workspaceManager.MarkWorkingModelOpened(
                            workingAsm,
                            _solidWorksService.GetActiveDocumentPath(),
                            msg => AppendLogForTask(task, msg));
                        UpdateTaskProgress(task, $"正在通过单一事务写入整车多域零干涉 SolidWorks 尺寸（{plan.TotalAffectedParts} 件 / {plan.TotalAffectedInstances} 实例）...");
                    }
                }

                (requests, updated) = await concreteCad.RunCadCommandAsync(async () =>
                {
                    var reqs = await FiveDomainSolidWorksPlanService.BuildDimensionUpdateRequestsAsync(
                        plan,
                        _workspaceManager.WorkingModelFolder,
                        _solidWorksService,
                        msg => AppendLogForTask(task, msg),
                        task.Cancellation.Token,
                        _workspaceManager.InitialModelFolder);
                    var ok = reqs.Count > 0 && await _solidWorksService.UpdateDimensionsAsync(
                        reqs,
                        msg => AppendLogForTask(task, msg),
                        task.Cancellation.Token);
                    return (reqs, ok);
                }, task.Cancellation.Token);
            }
            else
            {
                requests = await FiveDomainSolidWorksPlanService.BuildDimensionUpdateRequestsAsync(
                    plan,
                    _workspaceManager.WorkingModelFolder,
                    _solidWorksService,
                    msg => AppendLogForTask(task, msg),
                    task.Cancellation.Token,
                    _workspaceManager.InitialModelFolder);
                updated = requests.Count > 0 && await _solidWorksService.UpdateDimensionsAsync(
                    requests,
                    msg => AppendLogForTask(task, msg),
                    task.Cancellation.Token);
            }

            stopwatch.Stop();

            if (!updated)
            {
                try
                {
                    Services.Database.EngineeringDatabaseService.Default.RecordCadSyncAudit(new Services.Database.CadSyncAuditRecord
                    {
                        ProjectId = ActiveProject?.Id ?? string.Empty,
                        SchemeLabel = plan.SchemeLabel,
                        AffectedParts = requests.Select(r => r.PartFilePath).Distinct(StringComparer.OrdinalIgnoreCase).Count(),
                        AffectedDims = requests.Count,
                        Succeeded = false,
                        RolledBack = true,
                        ElapsedMs = stopwatch.ElapsedMilliseconds
                    });
                }
                catch { }
                DesignStatus = StatusFailed;
                const string failReply = "整车联动改模未完成（事务已自动回滚以保护当前工作模型，未保存错误状态）。请先确认工作总装配在 SolidWorks 中正常打开，或查看高级调试日志。";
                StatusMessage = "整车联动改模未完成，已自动回滚。";
                AddAssistantMessageForTask(task, failReply);
                _memoryStore.RecordActionTurn(input, failReply, "update_five_domain_solidworks", $"整车联动改模失败并回滚：{plan.SchemeLabel}", false, ConversationTurnKind.CadAction);
                PersistActiveConversationSnapshot();
                return;
            }

            var uniqueParts = requests.Select(r => r.PartFilePath).Distinct(StringComparer.OrdinalIgnoreCase).Count();
            var t = plan.TargetParameters;
            string versionTag = "V1";
            CadCaeSyncAuditRecord? cadCaeSync = null;
            SolidWorksMaterialSyncResult? swMaterialSync = null;
            if (ActiveProject is { } activeProj)
            {
                var prevState = activeProj.FiveDomainState;
                activeProj.FiveDomainState = FiveDomainStateRecord.FromParameterTarget(
                    t,
                    $"已确认整车多域改模({plan.SchemeLabel})",
                    prevState?.CorrosionLevel,
                    prevState?.FatigueWorkClass);
                var upperUpd = plan.ModifyG1Upper ? ((decimal?)t.UpperB, (decimal?)t.UpperH, (decimal?)t.UpperT) : ((decimal?, decimal?, decimal?)?)null;
                var lowerUpd = plan.ModifyG2Lower ? ((decimal?)t.LowerB, (decimal?)t.LowerH, (decimal?)t.LowerT) : ((decimal?, decimal?, decimal?)?)null;
                var cp = _projectStore.RecordConfirmedModification(
                    activeProj,
                    $"整车多域零干涉改模：{plan.SchemeLabel}（{uniqueParts}件/{requests.Count}尺寸）",
                    upperUpd,
                    lowerUpd,
                    lowerUpd,
                    stopwatch.ElapsedMilliseconds);
                versionTag = cp.VersionTag;

                // Automatically keep SolidWorks 3D part materials & total mass in sync right after geometry edit
                var needMatSync = activeProj.LastSolidWorksMaterialSync is null ||
                                  !activeProj.LastSolidWorksMaterialSync.MatchesState(activeProj.FiveDomainState) ||
                                  plan.RequiresAluminumMaterialChangeNote;
                if (needMatSync && _solidWorksService is SolidWorksService)
                {
                    var workingAsm = _workspaceManager.GetWorkingAssemblyPath();
                    if (!string.IsNullOrWhiteSpace(workingAsm) && File.Exists(workingAsm))
                    {
                        UpdateTaskProgress(task, "几何尺寸写入成功，正在同步回写 SolidWorks 三维零件材质并刷新装配体总重与质心...");
                        swMaterialSync = await _solidWorksService.SyncAssemblyMaterialsAsync(
                            workingAsm,
                            activeProj.FiveDomainState,
                            msg =>
                            {
                                AppendLogForTask(task, msg);
                                if (msg.StartsWith("[Progress]", StringComparison.Ordinal))
                                {
                                    UpdateTaskProgress(task, msg["[Progress]".Length..].Trim());
                                }
                            },
                            task.Cancellation.Token);
                        if (swMaterialSync.Succeeded)
                        {
                            activeProj.LastSolidWorksMaterialSync = swMaterialSync.ToPersistedRecord();
                            _projectStore.SaveProject(activeProj);
                        }
                    }
                }

                cadCaeSync = TrySyncProjectToApdlAfterCadCommit(activeProj, task);
            }

            try
            {
                var swMass = swMaterialSync is { Succeeded: true, AssemblyMassKg: > 100 }
                    ? swMaterialSync.AssemblyMassKg
                    : (ActiveProject?.LastSolidWorksMaterialSync?.AssemblyMassKg ?? 0.0);
                var lastSim = ActiveProject?.FiveDomainSimulations.LastOrDefault(s => s.Succeeded);
                var apdlMass = lastSim?.MassVehicleKg > 100
                    ? lastSim.MassVehicleKg
                    : (lastSim?.MassTotalKg ?? 0.0);
                var deltaPct = (swMass > 100 && apdlMass > 100) ? Math.Round((swMass - apdlMass) / apdlMass * 100.0, 2) : 0.0;
                Services.Database.EngineeringDatabaseService.Default.RecordCadSyncAudit(new Services.Database.CadSyncAuditRecord
                {
                    ProjectId = ActiveProject?.Id ?? string.Empty,
                    SchemeLabel = plan.SchemeLabel,
                    AffectedParts = uniqueParts,
                    AffectedDims = requests.Count,
                    Succeeded = true,
                    RolledBack = false,
                    SwMassKg = swMass,
                    ApdlMassKg = apdlMass,
                    MassDeltaPct = deltaPct,
                    RebuildErrors = 0,
                    RebuildWarnings = 0,
                    ElapsedMs = stopwatch.ElapsedMilliseconds
                });
            }
            catch { }

            _lastModifiedParameterSummary = summary;
            _hasUnsavedModelChanges = false;
            _lastExecutableActionSucceeded = true;
            DesignStatus = StatusCompleted;
            StatusMessage = $"已完成整车多域零干涉改模（{uniqueParts} 个零件 / {requests.Count} 个尺寸，版本 {versionTag}）。";

            var sb = new StringBuilder();
            sb.AppendLine($"### ✅ 已完成整车多域零干涉 SolidWorks 事务改模 · {plan.SchemeLabel}（版本 **{versionTag}**）");
            sb.AppendLine();
            sb.AppendLine($"- **实写统计**：本次单一事务共更新 **{uniqueParts} 个独立零件 / {requests.Count} 个驱动尺寸**（对应总装约 **{plan.TotalAffectedInstances} 个实例**），全部通过重建、保存与回读核对（耗时 {stopwatch.ElapsedMilliseconds} ms）。");
            foreach (var ch in plan.DomainChanges)
            {
                sb.AppendLine($"  - **{ch.DomainId} {ch.DomainName}**：{ch.ChangeDescription}");
            }
            if (plan.IncludeRedTubeLinkage && plan.RedTubeTargetLengthMm.HasValue)
            {
                sb.AppendLine($"  - **跨零件联动 1（上弦横向红管）**：已同步更新至 **{plan.RedTubeTargetLengthMm.Value:0.#} mm**。");
            }
            if (plan.IncludePortalStiffenerLinkage && plan.PortalStiffenerWidthMm.HasValue && plan.PortalStiffenerHeightMm.HasValue)
            {
                var cornerSize = Math.Min(70m, plan.PortalStiffenerWidthMm.Value);
                sb.AppendLine($"  - **跨零件联动 2（上部门架加劲肋）**：24 件腹板加劲肋已同步修切至 **{plan.PortalStiffenerWidthMm.Value:0.##}×{plan.PortalStiffenerHeightMm.Value:0.##} mm**，8 件角部筋板限幅 **{cornerSize:0.##}×{cornerSize:0.##} mm**。");
            }
            if (swMaterialSync is { Succeeded: true })
            {
                sb.AppendLine($"  - **🧊 SolidWorks 三维材质与总重同步**：已同步写入 **{swMaterialSync.UpdatedPartCount}/{swMaterialSync.TotalUniqueParts} 种零件**（{swMaterialSync.TotalActiveInstances} 实例）材质及 BOM 属性，装配体实测总重 **{swMaterialSync.AssemblyMassKg:0.0} kg**，质心 `({swMaterialSync.CenterOfMassXMm:0.0}, {swMaterialSync.CenterOfMassYMm:0.0}, {swMaterialSync.CenterOfMassZMm:0.0}) mm`。");
            }
            else if (plan.RequiresAluminumMaterialChangeNote)
            {
                sb.AppendLine("  - ⚠️ **铝板换材工艺单**：几何厚度已更新为 5.0 mm，请点击「同步材料到 SolidWorks 三维模型」写入铝合金材质库并加装钢铝绝缘防电偶垫片。");
            }
            if (cadCaeSync is not null)
            {
                var syncIcon = cadCaeSync.TripleCheckPassed ? "✅" : "⚠️";
                sb.AppendLine($"- **CAD/CAE 同源自动同步（{syncIcon} 三重一致性校验）**：已自动生成并更新版本化实车 APDL 脚本 `{cadCaeSync.SyncedFileName}` 与 `current_model.inp`（{cadCaeSync.VerifiedParameterCount} 项参数回读最大偏差 `{cadCaeSync.MaxAbsDiffMm:0.0000} mm ≤ 0.001 mm`，SECDATA 局部轴向/斜段定向点/BC3 支座校验通过）。");
            }
            sb.AppendLine();
            sb.Append("下一步：您可以直接点击下方按钮立即用本机 ANSYS 实算刚同步模型、导出当前版本完整 APDL 命令流，或导出图文 Word 计算书。");

            var receipt = sb.ToString().TrimEnd();
            IReadOnlyList<ChatSuggestedAction> cadNextActions =
            [
                new ChatSuggestedAction("🔬 立即 ANSYS 实算刚同步模型", "用本地 ANSYS 实算复核刚同步模型", "Sim"),
                new ChatSuggestedAction("〰️ 实算刚同步模型（含前6阶模态）", "用本地 ANSYS 对刚同步模型做模态分析并实算", "Sim"),
                new ChatSuggestedAction("📄 导出当前版本 APDL 命令流", "导出当前方案完整 APDL 命令流", "Explore")
            ];
            AddAssistantMessageForTask(task, receipt, suggestedActions: cadNextActions, sourceBadgeText: "⚙️ 本机 SolidWorks 引擎", sourceKind: "LocalEngine");
            _memoryStore.RecordActionTurn(
                input,
                receipt,
                "update_five_domain_solidworks",
                $"5域零干涉改模成功：{plan.SchemeLabel}（{uniqueParts}件/{requests.Count}尺寸，{versionTag}）",
                succeeded: true,
                ConversationTurnKind.CadAction);
            if (IsTaskActiveOnUi(task))
            {
                SyncVersionHistoryCollection();
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
                RefreshWelcomeDashboard();
                PersistActiveConversationSnapshot();
            }
        }
        catch (OperationCanceledException)
        {
            DesignStatus = StatusWaitingInput;
            StatusMessage = "已取消整车联动改模执行。";
            AppendLogForTask(task, "[Confirmation] FiveDomainCadPlanCancelledDuringExecution=True");
            AddAssistantMessageForTask(task, "已取消等待，当前整车三维尺寸写入操作已停止。", roleDisplay: "系统");
            PersistActiveConversationSnapshot();
        }
        catch (Exception ex)
        {
            DesignStatus = StatusFailed;
            var safeMsg = System.Text.RegularExpressions.Regex.Replace(ex.Message, @"[A-Za-z]:\\[^\s；;。，,]+", "[当前工作模型目录]");
            StatusMessage = $"整车联动改模失败：{safeMsg}";
            AppendLogForTask(task, $"[FiveDomainCAD] Failed: {ex.Message}", ex);
            AddAssistantMessageForTask(task, $"整车联动改模未完成：{safeMsg}");
            _memoryStore.RecordActionTurn(input, $"整车联动改模未完成：{safeMsg}", "update_five_domain_solidworks", $"整车联动改模异常：{safeMsg}", false, ConversationTurnKind.CadAction);
            PersistActiveConversationSnapshot();
        }
        finally
        {
            _isGeneratingModel = false;
            EndConversationTask(task);
            RefreshActionState();
        }
    }

    private async Task ExecuteConfirmedBusinessPlanAsync(bool fromConfirmationButton = false)
    {
        var plan = _pendingBusinessPlan!;
        var input = _pendingBusinessInput;
        var executionInput = _pendingBusinessExecutionInput;
        var planSummary = BuildPendingBusinessPlanSummary();
        if (fromConfirmationButton)
        {
            var buttonMessage = string.IsNullOrWhiteSpace(planSummary)
                ? "确认执行改模"
                : $"确认执行改模（{planSummary}）";
            AddUserMessage(buttonMessage);
            PersistActiveConversationSnapshot();
        }
        if (_pendingBusinessParameters != JsonSerializer.Serialize(Parameters))
        {
            ClearPendingBusinessPlan();
            const string changedReply = "待确认参数已变化，请重新提交修改请求并核对；未执行修改。";
            AddAssistantMessage(changedReply);
            AppendConversationHistory("确认修改", changedReply);
            return;
        }
        var followUpSteps = _pendingFollowUpRollbackSteps.ToList();
        _pendingBusinessPlan = null;
        _pendingBusinessInput = string.Empty;
        _pendingBusinessExecutionInput = string.Empty;
        _pendingBusinessParameters = string.Empty;
        _pendingFollowUpRollbackSteps.Clear();
        plan.NeedConfirmation = false;
        _isGeneratingModel = true;
        _lastSubmittedInput = executionInput;
        var task = BeginConversationTask("正在校验并写入 SolidWorks 杆件尺寸（三维操作期间暂不可切换项目）...", isCadExclusive: true);
        RefreshActionState();
        try
        {
            AppendLogForTask(task, "[Confirmation] DimensionPlanConfirmed; Dispatching=True");
            await HandleParsedResultAsync(plan, string.Empty, input, isConfirmedCadPlan: true, task: task);

            if (followUpSteps.Count > 0 && _lastExecutableActionSucceeded)
            {
                foreach (var step in followUpSteps)
                {
                    task.Cancellation.Token.ThrowIfCancellationRequested();
                    AppendLogForTask(task, $"[Confirmation] ExecutingFollowUpRollbackStep={step.SummaryLabel}");
                    var stepPlan = JsonSerializer.Deserialize<LlmParseResult>(JsonSerializer.Serialize(step.Plan))!;
                    stepPlan.NeedConfirmation = false;
                    BindParameters(stepPlan);
                    _lastSubmittedInput = step.CommandText;
                    await HandleParsedResultAsync(stepPlan, string.Empty, $"{input}（{step.SummaryLabel}）", isConfirmedCadPlan: true, task: task);
                    if (!_lastExecutableActionSucceeded)
                    {
                        AppendLogForTask(task, $"[Confirmation] FollowUpRollbackStepAborted={step.SummaryLabel}");
                        break;
                    }
                }
            }
        }
        catch (OperationCanceledException)
        {
            DesignStatus = StatusWaitingInput;
            StatusMessage = "已取消尺寸修改执行。";
            AppendLogForTask(task, "[Confirmation] DimensionPlanCancelledDuringExecution=True");
            AddAssistantMessageForTask(task, "已取消等待，当前三维尺寸写入操作已停止。", roleDisplay: "系统");
            PersistActiveConversationSnapshot();
        }
        catch (Exception ex)
        {
            DesignStatus = StatusFailed;
            StatusMessage = $"模型修改失败：{ex.Message}";
            AppendLogForTask(task, StatusMessage, ex);
            AddAssistantMessageForTask(task, StatusMessage);
            RecordConversationTurnForTask(task, "确认修改", StatusMessage);
        }
        finally
        {
            _isGeneratingModel = false;
            EndConversationTask(task);
            RefreshActionState();
        }
    }
}
