using System.Text;

namespace LlmWpfPrototype.Services.Chat;

public sealed record ActionAuditEntry(
    DateTime Timestamp,
    string ActionName,
    string Summary,
    bool Succeeded);

public sealed record AssistantRuntimeContextSnapshot(
    bool IsSolidWorksModelOpened,
    string ActiveDocumentName,
    bool IsWorkspaceInitialized,
    IReadOnlyList<string> EditableMemberSummaries,
    bool IsApdlLauncherConfigured,
    bool IsApdlLauncherAvailable,
    bool IsApdlSolverConfigured,
    bool IsApdlSolverAvailable,
    bool IsLightweightStudyConfigured,
    bool IsLocalKnowledgeBaseAvailable,
    string? PendingCadEditSummary,
    bool PendingResetConfirmation,
    string? PendingSlotSummary,
    string? LastModifiedParameterSummary,
    int ApdlLauncherStartCount,
    DateTime? LastApdlLauncherStartedAt,
    IReadOnlyList<ActionAuditEntry> RecentActions,
    string? ProjectContextBlock = null,
    string? LiveStructureDimensionsBlock = null,
    string? EngineeringKnowledgeGuidanceBlock = null,
    string? LocalKnowledgeBaseCatalogSummary = null,
    string? SolidWorksStatusDetail = null,
    bool IsFiveDomainApdlVerificationReady = false,
    string? DynamicCapabilityManifestBlock = null)
{
    // A conversational turn has no vehicle state. Never format missing data as a
    // disconnected CAD session, a missing solver or an empty knowledge base.
    private string? ConversationSummary { get; init; }

    public static AssistantRuntimeContextSnapshot ForConversation(string summary) =>
        new(false, "", false, [], false, false, false, false, false, false,
            null, false, null, null, 0, null, []) { ConversationSummary = summary };

    public string ToPromptBlock()
    {
        if (ConversationSummary is not null) return ConversationSummary;
        var sb = new StringBuilder();
        sb.AppendLine("【当前程序实时能力与运行状态（事实依据，禁止编造未配置能力或隐瞒已配置能力）】");

        var modelState = !string.IsNullOrWhiteSpace(SolidWorksStatusDetail)
            ? SolidWorksStatusDetail.Trim()
            : IsSolidWorksModelOpened
                ? $"已打开（文档：{(string.IsNullOrWhiteSpace(ActiveDocumentName) ? "当前活动模型" : ActiveDocumentName)}）"
                : "尚未打开";
        sb.AppendLine($"- SolidWorks 模型状态：{modelState}；工作区已初始化：{(IsWorkspaceInitialized ? "是" : "否")}");

        if (EditableMemberSummaries.Count > 0)
        {
            sb.AppendLine($"- 已配置可编辑杆件：{string.Join("；", EditableMemberSummaries)}（修改尺寸均需用户确认后再写入 SolidWorks）");
        }
        else
        {
            sb.AppendLine("- 已配置可编辑杆件：当前未读取到启用项");
        }

        var launcherState = IsApdlLauncherAvailable
            ? "已配置且本机可用（可响应“打开 APDL / 打开仿真软件”启动本地界面）"
            : IsApdlLauncherConfigured
                ? "配置了路径但本机未找到 launcher.exe"
                : "未配置";
        sb.AppendLine($"- 本地 ANSYS APDL 启动器：{launcherState}");

        var solverState = IsApdlSolverAvailable
            ? "已配置且本机可用"
            : IsApdlSolverConfigured
                ? "配置了路径但本机未找到可执行文件"
                : "未配置";
        var studyState = IsFiveDomainApdlVerificationReady
            ? "已就绪本机 ANSYS 整车多工况参数化实算通道（发送“用本地 ANSYS 实算复核方案1 / 纯钢整车轻量化方案”等指令即可自动执行本地有限元批处理求解）"
            : IsLightweightStudyConfigured
                ? "已配置（可发送“运行轻量化仿真”执行批处理对比）"
                : "尚未配置算例文件（当前可先基于截面力学计算与规范分析方案，或启动本地 APDL 界面/起草脚本，暂不可一键自动批处理求解）";
        sb.AppendLine($"- ANSYS 批处理求解器：{solverState}；自动轻量化算例：{studyState}");

        if (ApdlLauncherStartCount > 0)
        {
            var timeText = LastApdlLauncherStartedAt.HasValue
                ? $"，最近于 {LastApdlLauncherStartedAt.Value:HH:mm:ss}"
                : string.Empty;
            sb.AppendLine($"- 本会话 APDL 启动器记录：已启动 {ApdlLauncherStartCount} 次{timeText}");
        }

        var kbSummary = !IsLocalKnowledgeBaseAvailable
            ? "未检测到"
            : !string.IsNullOrWhiteSpace(DynamicCapabilityManifestBlock)
                ? "已接入可扩展多标准知识库（标准清单见下方实时能力自省块，规范类问题自动检索并附条文引用）"
                : string.IsNullOrWhiteSpace(LocalKnowledgeBaseCatalogSummary)
                    ? "已接入（规范校核类问题会自动检索并附依据引用）"
                    : $"已接入可扩展多标准知识库：{LocalKnowledgeBaseCatalogSummary}（规范校核类问题会自动检索并附依据引用）";
        sb.AppendLine($"- 本地工程规范知识库：{kbSummary}");

        if (!string.IsNullOrWhiteSpace(LastModifiedParameterSummary))
        {
            sb.AppendLine($"- 最近一次成功修改：{LastModifiedParameterSummary}");
        }

        if (!string.IsNullOrWhiteSpace(PendingCadEditSummary))
        {
            sb.AppendLine($"- 当前有待确认的尺寸修改计划：{PendingCadEditSummary}（等待用户发送“确认修改”或“取消修改”，尚未写入 SolidWorks）");
        }

        if (PendingResetConfirmation)
        {
            sb.AppendLine("- 当前有待确认的工作区重置请求（等待用户发送“确认重置并打开初始模型”）");
        }

        if (!string.IsNullOrWhiteSpace(PendingSlotSummary))
        {
            sb.AppendLine($"- 当前有待补全的修改槽位：{PendingSlotSummary}");
        }

        if (RecentActions.Count > 0)
        {
            sb.AppendLine("- 本会话最近执行记录：");
            foreach (var entry in RecentActions)
            {
                var status = entry.Succeeded ? "成功" : "未完成/失败";
                sb.AppendLine($"  * [{entry.Timestamp:HH:mm:ss}] {entry.ActionName}：{entry.Summary}（{status}）");
            }
        }

        if (!string.IsNullOrWhiteSpace(ProjectContextBlock))
        {
            sb.AppendLine();
            sb.AppendLine(ProjectContextBlock.Trim());
        }

        if (!string.IsNullOrWhiteSpace(LiveStructureDimensionsBlock))
        {
            sb.AppendLine();
            sb.AppendLine(LiveStructureDimensionsBlock.Trim());
        }

        if (!string.IsNullOrWhiteSpace(EngineeringKnowledgeGuidanceBlock))
        {
            sb.AppendLine();
            sb.AppendLine(EngineeringKnowledgeGuidanceBlock.Trim());
        }

        if (!string.IsNullOrWhiteSpace(DynamicCapabilityManifestBlock))
        {
            sb.AppendLine();
            sb.AppendLine(DynamicCapabilityManifestBlock.Trim());
        }

        return sb.ToString().TrimEnd();
    }
}
