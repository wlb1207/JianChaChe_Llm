using System.Globalization;
using System.Text.Json.Serialization;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.Models;

public sealed class MemberSectionSpecRecord
{
    public string MemberId { get; set; } = string.Empty;

    public string MemberName { get; set; } = string.Empty;

    public decimal WidthMm { get; set; } = 70m;

    public decimal HeightMm { get; set; } = 70m;

    public decimal ThicknessMm { get; set; } = 5m;

    public string Source { get; set; } = "母型基准";

    public DateTime UpdatedAt { get; set; } = DateTime.Now;

    [JsonIgnore]
    public RectangularTubeMechanicsResult Mechanics =>
        SectionMechanicsCalculator.CalculateRectangularTube(WidthMm, HeightMm, ThicknessMm);

    [JsonIgnore]
    public string SpecText =>
        $"{WidthMm.ToString("0.##", CultureInfo.InvariantCulture)}×{HeightMm.ToString("0.##", CultureInfo.InvariantCulture)}×{ThicknessMm.ToString("0.##", CultureInfo.InvariantCulture)}";

    [JsonIgnore]
    public string HudDisplayText => $"{SpecText} mm";

    public MemberSectionSpecRecord Clone() => new()
    {
        MemberId = MemberId,
        MemberName = MemberName,
        WidthMm = WidthMm,
        HeightMm = HeightMm,
        ThicknessMm = ThicknessMm,
        Source = Source,
        UpdatedAt = UpdatedAt
    };

    public static MemberSectionSpecRecord CreateBaseline(string memberId, string memberName) => new()
    {
        MemberId = memberId,
        MemberName = memberName,
        WidthMm = 70m,
        HeightMm = 70m,
        ThicknessMm = 5m,
        Source = "母型基准",
        UpdatedAt = DateTime.Now
    };
}

public sealed class DesignVersionCheckpoint
{
    public int VersionNumber { get; set; }

    public string VersionTag => $"V{VersionNumber}";

    public string Summary { get; set; } = string.Empty;

    public DateTime CreatedAt { get; set; } = DateTime.Now;

    public MemberSectionSpecRecord UpperChord { get; set; } = MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆");

    public MemberSectionSpecRecord LowerChord { get; set; } = MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆");

    public MemberSectionSpecRecord LowerTruss { get; set; } = MemberSectionSpecRecord.CreateBaseline("lower_truss", "下桁架");

    public long CadExecutionElapsedMs { get; set; }

    [JsonIgnore]
    public string TimeDisplay => CreatedAt.ToString("MM-dd HH:mm");

    [JsonIgnore]
    public string SpecsOverviewText =>
        $"上弦杆 {UpperChord.SpecText} | 下弦杆 {LowerChord.SpecText}";

    public DesignVersionCheckpoint Clone() => new()
    {
        VersionNumber = VersionNumber,
        Summary = Summary,
        CreatedAt = CreatedAt,
        UpperChord = UpperChord.Clone(),
        LowerChord = LowerChord.Clone(),
        LowerTruss = LowerTruss.Clone(),
        CadExecutionElapsedMs = CadExecutionElapsedMs
    };
}

public sealed class PersistedLocalEvidence
{
    public string Id { get; set; } = string.Empty;
    public string Standard { get; set; } = string.Empty;
    public string Title { get; set; } = string.Empty;
    public string SourceDocument { get; set; } = string.Empty;
    public string Clause { get; set; } = string.Empty;
    public string ChunkId { get; set; } = string.Empty;
    public string SentText { get; set; } = string.Empty;
    public string FullText { get; set; } = string.Empty;

    public LlmWpfPrototype.Services.Rag.LocalChatEvidence ToRuntimeEvidence(int rank) =>
        new(
            Id,
            new LlmWpfPrototype.Services.Rag.LocalKnowledgeHit(
                rank,
                Title,
                SourceDocument,
                Clause,
                ChunkId,
                0d,
                string.IsNullOrEmpty(FullText) ? SentText : FullText,
                string.Empty)
            {
                Standard = string.IsNullOrWhiteSpace(Standard) ? "本地规范" : Standard
            },
            SentText);

    public static PersistedLocalEvidence FromRuntimeEvidence(LlmWpfPrototype.Services.Rag.LocalChatEvidence evidence) => new()
    {
        Id = evidence.Id,
        Standard = evidence.Source.Standard,
        Title = evidence.Source.Title,
        SourceDocument = evidence.Source.SourceDocument,
        Clause = evidence.Source.Clause,
        ChunkId = evidence.Source.ChunkId,
        SentText = evidence.SentText,
        FullText = evidence.FullText
    };
}

public sealed class PersistedChatImageAttachment
{
    public string Id { get; set; } = string.Empty;
    public string FileName { get; set; } = string.Empty;
    public string RelativePath { get; set; } = string.Empty;
    public string MimeType { get; set; } = "image/png";
    public int Width { get; set; }
    public int Height { get; set; }
    public long ByteSize { get; set; }
    public DateTimeOffset? StartedAt { get; set; }
    public DateTimeOffset? CompletedAt { get; set; }
    public DateTimeOffset? CapturedAt { get; set; }
    public DateTimeOffset? OriginalRunTimestamp { get; set; }
    public bool IsFromCache { get; set; }

    public ChatImageAttachment ToRuntimeAttachment() => new()
    {
        Id = Id,
        FileName = FileName,
        RelativePath = RelativePath,
        MimeType = string.IsNullOrWhiteSpace(MimeType) ? "image/png" : MimeType,
        Width = Width,
        Height = Height,
        StartedAt = StartedAt,
        CompletedAt = CompletedAt,
        CapturedAt = CapturedAt,
        OriginalRunTimestamp = OriginalRunTimestamp,
        IsFromCache = IsFromCache,
        ByteSize = ByteSize
    };

    public static PersistedChatImageAttachment FromRuntimeAttachment(ChatImageAttachment attachment) => new()
    {
        Id = attachment.Id,
        FileName = attachment.FileName,
        RelativePath = attachment.RelativePath,
        MimeType = attachment.MimeType,
        Width = attachment.Width,
        Height = attachment.Height,
        StartedAt = attachment.StartedAt,
        CompletedAt = attachment.CompletedAt,
        CapturedAt = attachment.CapturedAt,
        OriginalRunTimestamp = attachment.OriginalRunTimestamp,
        IsFromCache = attachment.IsFromCache,
        ByteSize = attachment.ByteSize
    };
}

public sealed class PersistedChatSuggestedAction
{
    public string Label { get; set; } = string.Empty;
    public string Prompt { get; set; } = string.Empty;
    public string Kind { get; set; } = "Sim";
}

public sealed class PersistedContextualFigure
{
    public string Title { get; set; } = string.Empty;
    public string RelativeAssetPath { get; set; } = string.Empty;
    public string StandardLabel { get; set; } = string.Empty;
    public string EvidenceId { get; set; } = "CTX";

    public LlmWpfPrototype.Services.Rag.LocalKnowledgeFigureItem ToRuntimeFigure() =>
        new(Title, RelativeAssetPath, StandardLabel, string.IsNullOrWhiteSpace(EvidenceId) ? "CTX" : EvidenceId);

    public static PersistedContextualFigure FromRuntimeFigure(LlmWpfPrototype.Services.Rag.LocalKnowledgeFigureItem fig) => new()
    {
        Title = fig.Title,
        RelativeAssetPath = fig.RelativeAssetPath,
        StandardLabel = fig.StandardLabel,
        EvidenceId = fig.EvidenceId
    };
}

public sealed class PersistedChatMessage
{
    public bool IsUser { get; set; }

    public string RoleDisplay { get; set; } = string.Empty;

    public string SourceBadgeText { get; set; } = string.Empty;

    public string SourceKind { get; set; } = string.Empty;
    public string KnowledgeSourceKind { get; set; } = string.Empty;
    public string KnowledgeSourceBadge { get; set; } = string.Empty;
    public List<WebKnowledgeHit> WebSources { get; set; } = [];

    public string Text { get; set; } = string.Empty;

    public bool IsLocalKnowledgeReply { get; set; }

    public bool IsSystemWelcomeAnchor { get; set; }

    public bool IsFailureOrCancelled { get; set; }

    public string LocalCitationStatus { get; set; } = string.Empty;

    public List<PersistedLocalEvidence> LocalSources { get; set; } = [];

    public List<PersistedChatImageAttachment> AttachedImages { get; set; } = [];

    public List<PersistedChatSuggestedAction> SuggestedActions { get; set; } = [];

    public List<PersistedContextualFigure> ContextualFigures { get; set; } = [];

    public DateTime Timestamp { get; set; } = DateTime.Now;

    public ChatMessage ToRuntimeChatMessage() => new()
    {
        IsUser = IsUser,
        RoleDisplay = RoleDisplay,
        SourceBadgeText = SourceBadgeText ?? string.Empty,
        SourceKind = SourceKind ?? string.Empty,
        KnowledgeSourceKind = KnowledgeSourceKind ?? string.Empty,
        KnowledgeSourceBadge = KnowledgeSourceBadge ?? string.Empty,
        WebSources = KnowledgeSourceKind == KnowledgeOrigin.Web
            ? WebKnowledgeFallbackService.FilterHits(WebSources ?? []) : [],
        Text = Text,
        IsLocalKnowledgeReply = IsLocalKnowledgeReply,
        IsSystemWelcomeAnchor = IsSystemWelcomeAnchor || IsLegacySystemWelcomeText(IsUser, IsLocalKnowledgeReply, Text),
        IsFailureOrCancelled = IsFailureOrCancelled,
        LocalCitationStatus = LocalCitationStatus,
        LocalSources = LocalSources is { Count: > 0 }
            ? LocalSources.Select((s, idx) => s.ToRuntimeEvidence(idx + 1)).ToList()
            : [],
        AttachedImages = AttachedImages is { Count: > 0 }
            ? AttachedImages.Select(a => a.ToRuntimeAttachment()).ToList()
            : [],
        SuggestedActions = SuggestedActions is { Count: > 0 }
            ? SuggestedActions.Where(a => !string.IsNullOrWhiteSpace(a.Label) && !string.IsNullOrWhiteSpace(a.Prompt))
                .Select(a => new ChatSuggestedAction(a.Label, a.Prompt, string.IsNullOrWhiteSpace(a.Kind) ? "Sim" : a.Kind))
                .ToList()
            : [],
        ContextualFigures = ContextualFigures is { Count: > 0 }
            ? ContextualFigures.Where(f => !string.IsNullOrWhiteSpace(f.RelativeAssetPath))
                .Select(f => f.ToRuntimeFigure())
                .ToList()
            : [],
        Timestamp = Timestamp
    };

    public static PersistedChatMessage FromRuntimeChatMessage(ChatMessage message) => new()
    {
        IsUser = message.IsUser,
        RoleDisplay = message.RoleDisplay,
        SourceBadgeText = message.SourceBadgeText,
        SourceKind = message.SourceKind,
        KnowledgeSourceKind = message.KnowledgeSourceKind,
        KnowledgeSourceBadge = message.KnowledgeSourceBadge,
        WebSources = message.WebSources.ToList(),
        Text = message.Text,
        IsLocalKnowledgeReply = message.IsLocalKnowledgeReply,
        IsSystemWelcomeAnchor = message.IsSystemWelcomeAnchor,
        IsFailureOrCancelled = message.IsFailureOrCancelled,
        LocalCitationStatus = message.LocalCitationStatus,
        LocalSources = message.LocalSources is { Count: > 0 }
            ? message.LocalSources.Select(PersistedLocalEvidence.FromRuntimeEvidence).ToList()
            : [],
        AttachedImages = message.AttachedImages is { Count: > 0 }
            ? message.AttachedImages.Select(PersistedChatImageAttachment.FromRuntimeAttachment).ToList()
            : [],
        SuggestedActions = message.SuggestedActions is { Count: > 0 }
            ? message.SuggestedActions.Select(a => new PersistedChatSuggestedAction { Label = a.Label, Prompt = a.Prompt, Kind = a.Kind }).ToList()
            : [],
        ContextualFigures = message.ContextualFigures is { Count: > 0 }
            ? message.ContextualFigures.Select(PersistedContextualFigure.FromRuntimeFigure).ToList()
            : [],
        Timestamp = message.Timestamp
    };

    private static bool IsLegacySystemWelcomeText(bool isUser, bool isLocalKnowledge, string? text)
    {
        if (isUser || isLocalKnowledge || string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        return text.StartsWith("已进入【", StringComparison.Ordinal) ||
               text.StartsWith("您好，我是桥梁检查车智能设计助手", StringComparison.Ordinal) ||
               text.StartsWith("已绑定实车", StringComparison.Ordinal);
    }
}

public sealed class PersistedTurnRecord
{
    public DateTime Timestamp { get; set; } = DateTime.Now;

    public ConversationTurnKind Kind { get; set; } = ConversationTurnKind.Chat;

    public string UserContent { get; set; } = string.Empty;

    public string AssistantContent { get; set; } = string.Empty;
}

public sealed class PersistedActionRecord
{
    public DateTime Timestamp { get; set; } = DateTime.Now;

    public string ActionName { get; set; } = string.Empty;

    public string Summary { get; set; } = string.Empty;

    public bool Succeeded { get; set; }
}

public sealed class DesignConversationSummary
{
    public string Id { get; set; } = string.Empty;

    public string ProjectId { get; set; } = string.Empty;

    public string Title { get; set; } = "新对话";

    public DateTime CreatedAt { get; set; } = DateTime.Now;

    public DateTime UpdatedAt { get; set; } = DateTime.Now;

    public int MessageCount { get; set; }

    [JsonIgnore]
    public bool IsSelected { get; set; }

    [JsonIgnore]
    public string UpdatedTimeShort =>
        UpdatedAt.Date == DateTime.Today ? UpdatedAt.ToString("HH:mm") : UpdatedAt.ToString("MM-dd");

    public DesignConversationSummary Clone() => new()
    {
        Id = Id,
        ProjectId = ProjectId,
        Title = Title,
        CreatedAt = CreatedAt,
        UpdatedAt = UpdatedAt,
        MessageCount = MessageCount
    };
}

public sealed class DesignConversationRecord
{
    public string Id { get; set; } = string.Empty;

    public string ProjectId { get; set; } = string.Empty;

    public string Title { get; set; } = "新对话";

    public bool IsTitleAutoGenerated { get; set; } = true;

    public DateTime CreatedAt { get; set; } = DateTime.Now;

    public DateTime UpdatedAt { get; set; } = DateTime.Now;

    public string DraftInput { get; set; } = string.Empty;

    public List<PersistedChatMessage> Messages { get; set; } = [];

    public List<PersistedTurnRecord> Turns { get; set; } = [];

    public List<PersistedActionRecord> Actions { get; set; } = [];
}

public sealed class DesignProjectMetrics
{
    public int TotalUserTurns { get; set; }

    public int ConfirmedCadModifications { get; set; }

    public int SafetyInterceptions { get; set; }

    public int VerifiedApdlRuns { get; set; }
}

public sealed class FiveDomainStateRecord
{
    public decimal UpperB { get; set; } = 70m;
    public decimal UpperH { get; set; } = 70m;
    public decimal UpperT { get; set; } = 5m;
    public decimal LowerB { get; set; } = 70m;
    public decimal LowerH { get; set; } = 70m;
    public decimal LowerT { get; set; } = 5m;
    public decimal Col70T { get; set; } = 5m;
    public decimal WebT { get; set; } = 5m;
    public decimal TowerT { get; set; } = 5m;
    public decimal PlateMidT { get; set; } = 4.0m;
    public decimal PlateIncT { get; set; } = 4.0m;
    public decimal PlateKickT { get; set; } = 0.0m;
    // Only consumed by the cross-section solver. Null follows the stair group.
    public decimal? CrossSectionPlatformT { get; set; }
    public double StandingLoadN { get; set; } = 3500.0;
    public double PlateMatRatio { get; set; } = 1.0;
    public double RatedLiveLoadKg { get; set; } = 1600.0;
    public decimal PortalTf { get; set; } = 7.0m;
    public decimal PortalTw { get; set; } = 10.0m;
    public decimal GuardrailB { get; set; } = 30.0m;
    public decimal GuardrailT { get; set; } = 3.0m;
    public decimal FlangeT { get; set; } = 20.0m;
    public string CorrosionLevel { get; set; } = "Moderate";
    public string FatigueWorkClass { get; set; } = "E4";
    public double WindPressurePa { get; set; } = 125.0;
    public string TrussMaterialCode { get; set; } = "Q355B";
    public string PortalMaterialCode { get; set; } = "Q355B";
    public string GuardrailMaterialCode { get; set; } = "Q355B";
    public string PlateMaterialCode { get; set; } = "Q355B";
    public string MaterialPresetId { get; set; } = "ALL_STEEL_Q355B";
    public string Source { get; set; } = "母型基准";
    public DateTime UpdatedAt { get; set; } = DateTime.Now;

    [JsonIgnore]
    public CorrosionEnvironmentLevel CorrosionLevelEnum => CorrosionLevel?.Trim() switch
    {
        var s when string.Equals(s, "Mild", StringComparison.OrdinalIgnoreCase) => CorrosionEnvironmentLevel.Mild,
        var s when string.Equals(s, "Severe", StringComparison.OrdinalIgnoreCase) => CorrosionEnvironmentLevel.Severe,
        _ => CorrosionEnvironmentLevel.Moderate
    };

    [JsonIgnore]
    public string WindLevelLabel => WindPressurePa >= 240.0
        ? $"8级强阵风（{WindPressurePa:0} Pa）"
        : WindPressurePa >= 160.0
            ? $"7级强风（{WindPressurePa:0} Pa）"
            : $"6级常规风（{WindPressurePa:0} Pa）";

    [JsonIgnore]
    public bool IsAluminumDeck => PlateMatRatio < 0.6 ||
                                  string.Equals(PlateMaterialCode, "5052-H32", StringComparison.OrdinalIgnoreCase) ||
                                  string.Equals(PlateMaterialCode, "3003", StringComparison.OrdinalIgnoreCase);

    [JsonIgnore]
    public bool IsAluminumTruss => string.Equals(TrussMaterialCode, "6061-T6", StringComparison.OrdinalIgnoreCase) ||
                                   string.Equals(TrussMaterialCode, "6082-T6", StringComparison.OrdinalIgnoreCase);

    [JsonIgnore]
    public string EffectivePlateMaterialCode =>
        !string.IsNullOrWhiteSpace(PlateMaterialCode) &&
        !(string.Equals(PlateMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase) && PlateMatRatio < 0.6)
            ? PlateMaterialCode
            : (PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");

    [JsonIgnore]
    public decimal EffectivePlateKickT => PlateKickT > 0.1m ? PlateKickT : PlateIncT;

    [JsonIgnore]
    public string PlateSpecText
    {
        get
        {
            var kickSuffix = EffectivePlateKickT != PlateIncT ? $"/踢脚 {EffectivePlateKickT:0.#}" : string.Empty;
            return IsAluminumDeck
                ? (PlateMidT == PlateIncT
                    ? $"{EffectivePlateMaterialCode}铝 {PlateMidT:0.#}{kickSuffix} mm"
                    : $"中跨铝 {PlateMidT:0.#}/斜段铝 {PlateIncT:0.#}{kickSuffix} mm")
                : PlateMidT == PlateIncT
                    ? $"{EffectivePlateMaterialCode}钢 {PlateMidT:0.#}{kickSuffix} mm"
                    : $"中跨钢 {PlateMidT:0.#}/斜段钢 {PlateIncT:0.#}{kickSuffix} mm";
        }
    }

    [JsonIgnore]
    public string CompactSummary =>
        $"上弦 {UpperB:0.#}×{UpperH:0.#}×{UpperT:0.#}、下弦 {LowerB:0.#}×{LowerH:0.#}×{LowerT:0.#}、端柱 t{Col70T:0.#}、腹杆 t{WebT:0.#}、端塔/爬梯 t{TowerT:0.#}、门架 H150(翼缘{PortalTf:0.#}/腹板{PortalTw:0.#})、走道板 {PlateSpecText}、护栏 {GuardrailB:0.#}×{GuardrailB:0.#}×{GuardrailT:0.#}、法兰 t{FlangeT:0.#}" +
        (IsAluminumTruss || !string.Equals(TrussMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase) || !string.Equals(PortalMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase)
            ? $"（主桁架{TrussMaterialCode}/门架{PortalMaterialCode}/护栏{GuardrailMaterialCode}）"
            : string.Empty);

    public FiveDomainParameterTarget ToParameterTarget() => new(
        UpperB, UpperH, UpperT,
        LowerB, LowerH, LowerT,
        Col70T, WebT, TowerT,
        PlateMidT, PlateIncT,
        PlateMatRatio, RatedLiveLoadKg,
        PortalTf, PortalTw, GuardrailT, FlangeT,
        TrussMaterialCode, PortalMaterialCode, GuardrailMaterialCode, EffectivePlateMaterialCode,
        GuardrailB > 0m ? GuardrailB : 30.0m,
        WindPressurePa > 0.0 ? WindPressurePa : 125.0,
        EffectivePlateKickT,
        StandingLoadN > 100.0 ? StandingLoadN : 3500.0);

    public static FiveDomainStateRecord FromParameterTarget(
        FiveDomainParameterTarget target,
        string source,
        string? corrosionLevel = null,
        string? fatigueWorkClass = null)
    {
        var plateCode = !string.IsNullOrWhiteSpace(target.PlateMaterialCode)
            ? target.PlateMaterialCode
            : (target.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var trussCode = string.IsNullOrWhiteSpace(target.TrussMaterialCode) ? "Q355B" : target.TrussMaterialCode;
        var portalCode = string.IsNullOrWhiteSpace(target.PortalMaterialCode) ? "Q355B" : target.PortalMaterialCode;
        var guardCode = string.IsNullOrWhiteSpace(target.GuardrailMaterialCode) ? trussCode : target.GuardrailMaterialCode;
        return new()
        {
            UpperB = target.UpperB,
            UpperH = target.UpperH,
            UpperT = target.UpperT,
            LowerB = target.LowerB,
            LowerH = target.LowerH,
            LowerT = target.LowerT,
            Col70T = target.Col70T,
            WebT = target.WebT,
            TowerT = target.TowerT,
            PlateMidT = target.PlateMidT,
            PlateIncT = target.PlateIncT,
            PlateKickT = target.EffectivePlateKickT,
            StandingLoadN = target.StandingLoadN > 100.0 ? target.StandingLoadN : 3500.0,
            PlateMatRatio = target.PlateMatRatio,
            RatedLiveLoadKg = target.RatedLiveLoadKg,
            PortalTf = target.PortalTf,
            PortalTw = target.PortalTw,
            GuardrailB = target.GuardrailB > 0m ? target.GuardrailB : 30.0m,
            GuardrailT = target.GuardrailT,
            FlangeT = target.FlangeT,
            CorrosionLevel = string.IsNullOrWhiteSpace(corrosionLevel) ? "Moderate" : corrosionLevel,
            FatigueWorkClass = string.IsNullOrWhiteSpace(fatigueWorkClass) ? "E4" : fatigueWorkClass,
            WindPressurePa = target.WindPressurePa > 0.0 ? target.WindPressurePa : 125.0,
            TrussMaterialCode = trussCode,
            PortalMaterialCode = portalCode,
            GuardrailMaterialCode = guardCode,
            PlateMaterialCode = plateCode,
            MaterialPresetId = VehicleMaterialCatalogService.InferPresetId(trussCode, portalCode, guardCode, plateCode),
            Source = source,
            UpdatedAt = DateTime.Now
        };
    }

    public FiveDomainStateRecord Clone() => new()
    {
        UpperB = UpperB,
        UpperH = UpperH,
        UpperT = UpperT,
        LowerB = LowerB,
        LowerH = LowerH,
        LowerT = LowerT,
        Col70T = Col70T,
        WebT = WebT,
        TowerT = TowerT,
        PlateMidT = PlateMidT,
        PlateIncT = PlateIncT,
        PlateKickT = PlateKickT,
        StandingLoadN = StandingLoadN > 100.0 ? StandingLoadN : 3500.0,
        PlateMatRatio = PlateMatRatio,
        RatedLiveLoadKg = RatedLiveLoadKg,
        PortalTf = PortalTf,
        PortalTw = PortalTw,
        GuardrailB = GuardrailB > 0m ? GuardrailB : 30.0m,
        GuardrailT = GuardrailT,
        FlangeT = FlangeT,
        CorrosionLevel = string.IsNullOrWhiteSpace(CorrosionLevel) ? "Moderate" : CorrosionLevel,
        FatigueWorkClass = string.IsNullOrWhiteSpace(FatigueWorkClass) ? "E4" : FatigueWorkClass,
        WindPressurePa = WindPressurePa > 0.0 ? WindPressurePa : 125.0,
        TrussMaterialCode = TrussMaterialCode,
        PortalMaterialCode = PortalMaterialCode,
        GuardrailMaterialCode = GuardrailMaterialCode,
        PlateMaterialCode = PlateMaterialCode,
        MaterialPresetId = MaterialPresetId,
        Source = Source,
        UpdatedAt = UpdatedAt
    };

    public static FiveDomainStateRecord CreateBaseline() => new();
}

public sealed class PersistedFatigueDomainRow
{
    public string DomainId { get; set; } = string.Empty;
    public string DomainName { get; set; } = string.Empty;
    public int? ControllingElementId { get; set; }
    public string ControllingLocationMm { get; set; } = string.Empty;
    public double SigmaMinMpa { get; set; }
    public double SigmaMaxMpa { get; set; }
    public double DeltaSigmaMpa { get; set; }
    public double StressRatioR { get; set; }
    public double AllowableK3Mpa { get; set; }
    public double SafetyFactorK3 { get; set; }
    public double AllowableK4Mpa { get; set; }
    public double SafetyFactorK4 { get; set; }
    public string LifeTextK4 { get; set; } = string.Empty;

    public PersistedFatigueDomainRow Clone() => new()
    {
        DomainId = DomainId,
        DomainName = DomainName,
        ControllingElementId = ControllingElementId,
        ControllingLocationMm = ControllingLocationMm,
        SigmaMinMpa = SigmaMinMpa,
        SigmaMaxMpa = SigmaMaxMpa,
        DeltaSigmaMpa = DeltaSigmaMpa,
        StressRatioR = StressRatioR,
        AllowableK3Mpa = AllowableK3Mpa,
        SafetyFactorK3 = SafetyFactorK3,
        AllowableK4Mpa = AllowableK4Mpa,
        SafetyFactorK4 = SafetyFactorK4,
        LifeTextK4 = LifeTextK4
    };
}

public sealed class FiveDomainSimulationRecord
{
    public DateTimeOffset? StartedAt { get; set; }
    public DateTimeOffset? CompletedAt { get; set; }
    public DateTimeOffset? OriginalRunTimestamp { get; set; }
    public bool IsFromCache { get; set; }
    public string CacheReceiptId { get; set; } = string.Empty;
    public double? PlotLc2UsumMaxMm { get; set; }
    public double? PlotLc2SeqvMaxMpa { get; set; }
    public double? PlotFatigueSeqvMaxMpa { get; set; }
    public double? PlotLc7SeqvMaxMpa { get; set; }
    public string CaseLabel { get; set; } = string.Empty;
    public string SchemeLabel { get; set; } = string.Empty;
    public string ScenarioTag { get; set; } = string.Empty;
    public string ParamFingerprint { get; set; } = string.Empty;
    public string TemplateSha256 { get; set; } = string.Empty;
    public DateTime ExecutedAt { get; set; } = DateTime.Now;
    public long ElapsedMs { get; set; }
    public bool Succeeded { get; set; }
    public FiveDomainStateRecord Parameters { get; set; } = FiveDomainStateRecord.CreateBaseline();
    public double MassTotalKg { get; set; }
    public double DeltaMassKg { get; set; }
    public double DeltaMassPct { get; set; }
    public double MassSteelKg { get; set; }
    public double MassPlateKg { get; set; }
    public double MassPortalKg { get; set; }
    public double MassGuardrailKg { get; set; }
    public double MassVehicleKg { get; set; }
    public double Lc1StressMpa { get; set; }
    public double Lc1EtaPct { get; set; }
    public double Lc1DeflectionMm { get; set; }
    public double Lc2StressMpa { get; set; }
    public double Lc2EtaPct { get; set; }
    public double Lc2DeflectionMm { get; set; }
    public double Lc2WindSwayMm { get; set; }
    public double Lc3StressMpa { get; set; }
    public double Lc3DeflectionMm { get; set; }
    public double Lc4StressMpa { get; set; }
    public double Lc4EtaPct { get; set; }
    public double Lc4DeflectionMm { get; set; }
    public double Lc5LiveDeflectionMm { get; set; }
    public double PortalStressLc1Mpa { get; set; }
    public double PortalStressLc2Mpa { get; set; }
    public double PortalStressLc4Mpa { get; set; }
    public double Lc1G1StressMpa { get; set; }
    public double Lc1G2StressMpa { get; set; }
    public double Lc1G2CStressMpa { get; set; }
    public double Lc1G3StressMpa { get; set; }
    public double Lc1G4StressMpa { get; set; }
    public double Lc2G1StressMpa { get; set; }
    public double Lc2G2StressMpa { get; set; }
    public double Lc2G2CStressMpa { get; set; }
    public double Lc2G3StressMpa { get; set; }
    public double Lc2G4StressMpa { get; set; }
    public bool CompliancePassed { get; set; }
    public string ComplianceVerdict { get; set; } = string.Empty;
    public List<string> ComplianceNotes { get; set; } = [];
    public string CaseDirectory { get; set; } = string.Empty;
    public string DbFilePath { get; set; } = string.Empty;
    public string[] Lc2FigureHashes { get; set; } = [];
    public string ContourDisplacementRelativePath { get; set; } = string.Empty;
    public string ContourStressRelativePath { get; set; } = string.Empty;
    public string ContourFatigueRelativePath { get; set; } = string.Empty;
    public string ContourModalRelativePath { get; set; } = string.Empty;
    public string ContourModal2RelativePath { get; set; } = string.Empty;
    public string ContourModal3RelativePath { get; set; } = string.Empty;
    public string ContourShellArchRelativePath { get; set; } = string.Empty;
    public string ContourWalkwayLc7RelativePath { get; set; } = string.Empty;
    public int ShellElementCount { get; set; }
    public double ShellMassKg { get; set; }
    public double ShellAllowableMpa { get; set; }
    public double ShellLc1P35StressMpa { get; set; }
    public double ShellLc7P35StressMpa { get; set; }
    public double ShellLc7P35WrelMm { get; set; }
    public double ShellLc7P17StressMpa { get; set; }
    public double ShellLc7P17WrelMm { get; set; }
    public double ShellLc7P11StressMpa { get; set; }
    public double ShellLc7P18StressMpa { get; set; }
    public double ShellLc7P16StressMpa { get; set; }
    public bool ShellLc7Passed { get; set; } = true;
    public double OverturningKCase1 { get; set; }
    public double OverturningKCase2 { get; set; }
    public double LightRailReactionKn { get; set; }
    public double LowerChordBucklingEtaPct { get; set; }
    public double WebBucklingEtaPct { get; set; }
    public bool WholeVehicleSafetyPassed { get; set; } = true;
    public double EstimatedVehicleCostRmb { get; set; }
    public double[] ModalFrequenciesHz { get; set; } = [];
    public bool ModalDataComplete { get; set; }
    public bool ModalResonancePassed { get; set; }
    public bool ModalPrestressed { get; set; }
    public string ModalEffMassSummary { get; set; } = string.Empty;
    public string ModalResonanceSummary { get; set; } = string.Empty;
    public string FatigueWorkClass { get; set; } = "E4";
    public int FatigueEvaluatedElementCount { get; set; }
    public double FatigueMinSafetyFactorK3 { get; set; }
    public double FatigueMinSafetyFactorK4 { get; set; }
    public double FatigueMaxDeltaSigmaMpa { get; set; }
    public string FatigueControllingDomain { get; set; } = string.Empty;
    public bool FatiguePassedK3 { get; set; }
    public string FatigueVerdict { get; set; } = string.Empty;
    public List<PersistedFatigueDomainRow> FatigueDomains { get; set; } = [];
    public string AutoDiagnosisSummary { get; set; } = string.Empty;

    public FiveDomainSimulationRecord Clone() => new()
    {
        CaseLabel = CaseLabel,
        SchemeLabel = SchemeLabel,
        ScenarioTag = ScenarioTag,
        ParamFingerprint = ParamFingerprint,
        TemplateSha256 = TemplateSha256,
        ExecutedAt = ExecutedAt,
        ElapsedMs = ElapsedMs,
        Succeeded = Succeeded,
        Parameters = Parameters.Clone(),
        MassTotalKg = MassTotalKg,
        DeltaMassKg = DeltaMassKg,
        DeltaMassPct = DeltaMassPct,
        MassSteelKg = MassSteelKg,
        MassPlateKg = MassPlateKg,
        MassPortalKg = MassPortalKg,
        MassGuardrailKg = MassGuardrailKg,
        MassVehicleKg = MassVehicleKg,
        Lc1StressMpa = Lc1StressMpa,
        Lc1EtaPct = Lc1EtaPct,
        Lc1DeflectionMm = Lc1DeflectionMm,
        Lc2StressMpa = Lc2StressMpa,
        Lc2EtaPct = Lc2EtaPct,
        Lc2DeflectionMm = Lc2DeflectionMm,
        Lc2WindSwayMm = Lc2WindSwayMm,
        Lc3StressMpa = Lc3StressMpa,
        Lc3DeflectionMm = Lc3DeflectionMm,
        Lc4StressMpa = Lc4StressMpa,
        Lc4EtaPct = Lc4EtaPct,
        Lc4DeflectionMm = Lc4DeflectionMm,
        Lc5LiveDeflectionMm = Lc5LiveDeflectionMm,
        PortalStressLc1Mpa = PortalStressLc1Mpa,
        PortalStressLc2Mpa = PortalStressLc2Mpa,
        PortalStressLc4Mpa = PortalStressLc4Mpa,
        Lc1G1StressMpa = Lc1G1StressMpa,
        Lc1G2StressMpa = Lc1G2StressMpa,
        Lc1G2CStressMpa = Lc1G2CStressMpa,
        Lc1G3StressMpa = Lc1G3StressMpa,
        Lc1G4StressMpa = Lc1G4StressMpa,
        Lc2G1StressMpa = Lc2G1StressMpa,
        Lc2G2StressMpa = Lc2G2StressMpa,
        Lc2G2CStressMpa = Lc2G2CStressMpa,
        Lc2G3StressMpa = Lc2G3StressMpa,
        Lc2G4StressMpa = Lc2G4StressMpa,
        CompliancePassed = CompliancePassed,
        ComplianceVerdict = ComplianceVerdict,
        ComplianceNotes = [.. ComplianceNotes],
        CaseDirectory = CaseDirectory,
        DbFilePath = DbFilePath,
        Lc2FigureHashes = Lc2FigureHashes?.ToArray() ?? [],
        ContourDisplacementRelativePath = ContourDisplacementRelativePath,
        ContourStressRelativePath = ContourStressRelativePath,
        ContourFatigueRelativePath = ContourFatigueRelativePath,
        ContourModalRelativePath = ContourModalRelativePath,
        ContourModal2RelativePath = ContourModal2RelativePath,
        ContourModal3RelativePath = ContourModal3RelativePath,
        ContourShellArchRelativePath = ContourShellArchRelativePath,
        ContourWalkwayLc7RelativePath = ContourWalkwayLc7RelativePath,
        ShellElementCount = ShellElementCount,
        ShellMassKg = ShellMassKg,
        ShellAllowableMpa = ShellAllowableMpa,
        ShellLc1P35StressMpa = ShellLc1P35StressMpa,
        ShellLc7P35StressMpa = ShellLc7P35StressMpa,
        ShellLc7P35WrelMm = ShellLc7P35WrelMm,
        ShellLc7P17StressMpa = ShellLc7P17StressMpa,
        ShellLc7P17WrelMm = ShellLc7P17WrelMm,
        ShellLc7P11StressMpa = ShellLc7P11StressMpa,
        ShellLc7P18StressMpa = ShellLc7P18StressMpa,
        ShellLc7P16StressMpa = ShellLc7P16StressMpa,
        ShellLc7Passed = ShellLc7Passed,
        OverturningKCase1 = OverturningKCase1,
        OverturningKCase2 = OverturningKCase2,
        LightRailReactionKn = LightRailReactionKn,
        LowerChordBucklingEtaPct = LowerChordBucklingEtaPct,
        WebBucklingEtaPct = WebBucklingEtaPct,
        WholeVehicleSafetyPassed = WholeVehicleSafetyPassed,
        EstimatedVehicleCostRmb = EstimatedVehicleCostRmb,
        ModalFrequenciesHz = ModalFrequenciesHz is { Length: > 0 } ? [.. ModalFrequenciesHz] : [],
        ModalDataComplete = ModalDataComplete,
        ModalResonancePassed = ModalResonancePassed,
        ModalPrestressed = ModalPrestressed,
        ModalEffMassSummary = ModalEffMassSummary,
        ModalResonanceSummary = ModalResonanceSummary,
        FatigueWorkClass = FatigueWorkClass,
        FatigueEvaluatedElementCount = FatigueEvaluatedElementCount,
        FatigueMinSafetyFactorK3 = FatigueMinSafetyFactorK3,
        FatigueMinSafetyFactorK4 = FatigueMinSafetyFactorK4,
        FatigueMaxDeltaSigmaMpa = FatigueMaxDeltaSigmaMpa,
        FatigueControllingDomain = FatigueControllingDomain,
        FatiguePassedK3 = FatiguePassedK3,
        FatigueVerdict = FatigueVerdict,
        FatigueDomains = FatigueDomains.Select(d => d.Clone()).ToList(),
        AutoDiagnosisSummary = AutoDiagnosisSummary
    };
}

public sealed class CadCaeSyncAuditRecord
{
    public string VersionTag { get; set; } = "V0";
    public DateTime SyncedAt { get; set; } = DateTime.Now;
    public string SyncedFileName { get; set; } = string.Empty;
    public string CurrentModelFileName { get; set; } = "current_model.inp";
    public string SyncedFullPath { get; set; } = string.Empty;
    public string TemplateSha256 { get; set; } = string.Empty;
    public bool TripleCheckPassed { get; set; }
    public bool VersionTagMatched { get; set; }
    public bool NumericParityPassed { get; set; }
    public double MaxAbsDiffMm { get; set; }
    public bool AxisOrientationChecked { get; set; }
    public int VerifiedParameterCount { get; set; }
    public string CompactParameterSpec { get; set; } = string.Empty;
    public string AuditSummary { get; set; } = string.Empty;

    public CadCaeSyncAuditRecord Clone() => new()
    {
        VersionTag = VersionTag,
        SyncedAt = SyncedAt,
        SyncedFileName = SyncedFileName,
        CurrentModelFileName = CurrentModelFileName,
        SyncedFullPath = SyncedFullPath,
        TemplateSha256 = TemplateSha256,
        TripleCheckPassed = TripleCheckPassed,
        VersionTagMatched = VersionTagMatched,
        NumericParityPassed = NumericParityPassed,
        MaxAbsDiffMm = MaxAbsDiffMm,
        AxisOrientationChecked = AxisOrientationChecked,
        VerifiedParameterCount = VerifiedParameterCount,
        CompactParameterSpec = CompactParameterSpec,
        AuditSummary = AuditSummary
    };
}

public sealed class LlmOptimizationRoundRecord
{
    public int RoundNumber { get; set; }
    public string Thought { get; set; } = string.Empty;
    public FiveDomainStateRecord ProposedParameters { get; set; } = FiveDomainStateRecord.CreateBaseline();
    public bool GuardrailPassedInitially { get; set; } = true;
    public List<string> GuardrailFeedbackNotes { get; set; } = [];
    public bool SelfCorrectedByLlm { get; set; }
    public bool AnsysSucceeded { get; set; }
    public long AnsysElapsedMs { get; set; }
    public double MassTotalKg { get; set; }
    public double DeltaMassKg { get; set; }
    public double Lc1StressMpa { get; set; }
    public double Lc1DeflectionMm { get; set; }
    public double Lc2StressMpa { get; set; }
    public double Lc2DeflectionMm { get; set; }
    public double Lc2WindSwayMm { get; set; }
    public double Lc4StressMpa { get; set; }
    public double Lc5LiveDeflectionMm { get; set; }
    public bool CompliancePassed { get; set; }
    public string ContourObservation { get; set; } = string.Empty;
    public string LlmReflection { get; set; } = string.Empty;
    public bool LlmConverged { get; set; }

    public LlmOptimizationRoundRecord Clone() => new()
    {
        RoundNumber = RoundNumber,
        Thought = Thought,
        ProposedParameters = ProposedParameters.Clone(),
        GuardrailPassedInitially = GuardrailPassedInitially,
        GuardrailFeedbackNotes = [.. GuardrailFeedbackNotes],
        SelfCorrectedByLlm = SelfCorrectedByLlm,
        AnsysSucceeded = AnsysSucceeded,
        AnsysElapsedMs = AnsysElapsedMs,
        MassTotalKg = MassTotalKg,
        DeltaMassKg = DeltaMassKg,
        Lc1StressMpa = Lc1StressMpa,
        Lc1DeflectionMm = Lc1DeflectionMm,
        Lc2StressMpa = Lc2StressMpa,
        Lc2DeflectionMm = Lc2DeflectionMm,
        Lc2WindSwayMm = Lc2WindSwayMm,
        Lc4StressMpa = Lc4StressMpa,
        Lc5LiveDeflectionMm = Lc5LiveDeflectionMm,
        CompliancePassed = CompliancePassed,
        ContourObservation = ContourObservation,
        LlmReflection = LlmReflection,
        LlmConverged = LlmConverged
    };
}

public sealed class LlmOptimizationTrajectoryRecord
{
    public DateTime ExecutedAt { get; set; } = DateTime.Now;
    public string UserGoal { get; set; } = string.Empty;
    public string CorrosionLevel { get; set; } = "中腐蚀（闭口管 ≥4.0 mm）";
    public int MaxRounds { get; set; } = 3;
    public bool Converged { get; set; }
    public string FinalVerdict { get; set; } = string.Empty;
    public FiveDomainStateRecord? FinalParameters { get; set; }
    public List<LlmOptimizationRoundRecord> Rounds { get; set; } = [];

    public LlmOptimizationTrajectoryRecord Clone() => new()
    {
        ExecutedAt = ExecutedAt,
        UserGoal = UserGoal,
        CorrosionLevel = CorrosionLevel,
        MaxRounds = MaxRounds,
        Converged = Converged,
        FinalVerdict = FinalVerdict,
        FinalParameters = FinalParameters?.Clone(),
        Rounds = Rounds.Select(r => r.Clone()).ToList()
    };
}

public sealed class DesignReleaseRecord
{
    [System.Text.Json.Serialization.JsonPropertyName("engineering_release")]
    public bool EngineeringRelease => false;
    public string ReleaseTag { get; set; } = "R1";
    public string VersionTag { get; set; } = "V0";
    public DateTime ReleasedAt { get; set; } = DateTime.Now;
    public string OwnerName { get; set; } = string.Empty;
    public string CompanyName { get; set; } = string.Empty;
    public string BridgeProjectName { get; set; } = string.Empty;
    public string DocNumber { get; set; } = string.Empty;
    public string DrawingDocPrefix { get; set; } = "JC4.2";
    public string ReleaseFolderName { get; set; } = string.Empty;
    public string WordReportFileName { get; set; } = string.Empty;
    public string ApdlScriptFileName { get; set; } = string.Empty;
    public string MaterialProfileSummary { get; set; } = string.Empty;
    public string ParameterSummary { get; set; } = string.Empty;
    public double MassTotalKg { get; set; }
    public bool AllFourDimensionsVerified { get; set; }
    public string ReleaseNotes { get; set; } = string.Empty;

    // Task 4: 2D Production Drawings (AutoCAD 2024 DWG + 14-Sheet Vector PDF Binder) lifecycle tracking
    public string Cad2DStatus { get; set; } = "NotRequested"; // Exported | SkippedByUser | DegradedNoAutoCad | ExportFailed | NotRequested
    public string Cad2DStatusNote { get; set; } = string.Empty;
    public string Cad2DSubfolder { get; set; } = "2D生产图纸";
    public string Cad2DBinderPdfRelativePath { get; set; } = string.Empty;
    public string Cad2DTrussDwgRelativePath { get; set; } = string.Empty;
    public string Cad2DPortalDwgRelativePath { get; set; } = string.Empty;
    public int Cad2DSheetPdfCount { get; set; }
    public int Cad2DVehicleSelfWeightKg { get; set; }
    public DateTime? Cad2DExportedAt { get; set; }

    [JsonIgnore]
    public bool IsCad2DExported =>
        string.Equals(Cad2DStatus, "Exported", StringComparison.OrdinalIgnoreCase) &&
        Cad2DSheetPdfCount > 0 &&
        !string.IsNullOrWhiteSpace(Cad2DBinderPdfRelativePath);

    [JsonIgnore]
    public string MilestoneHeaderText => $"{VersionTag}-{ReleaseTag} · {ReleasedAt:MM-dd HH:mm}";

    [JsonIgnore]
    public string Cad2DBadgeText => Cad2DStatus switch
    {
        "Exported" when Cad2DSheetPdfCount > 0 => $"2D图纸已出 ({Cad2DSheetPdfCount}张)",
        "SkippedByUser" => "未勾选 2D (可补打)",
        "DegradedNoAutoCad" => "无CAD降级 (可补打)",
        "ExportFailed" => "2D待重试 (可补打)",
        _ => "待补打 2D 图纸"
    };

    [JsonIgnore]
    public string Supplement2DButtonText => IsCad2DExported ? "↻ 重出2D图" : "🖨️ 补打2D图纸";

    public DesignReleaseRecord Clone() => new()
    {
        ReleaseTag = ReleaseTag,
        VersionTag = VersionTag,
        ReleasedAt = ReleasedAt,
        OwnerName = OwnerName,
        CompanyName = CompanyName,
        BridgeProjectName = BridgeProjectName,
        DocNumber = DocNumber,
        DrawingDocPrefix = DrawingDocPrefix,
        ReleaseFolderName = ReleaseFolderName,
        WordReportFileName = WordReportFileName,
        ApdlScriptFileName = ApdlScriptFileName,
        MaterialProfileSummary = MaterialProfileSummary,
        ParameterSummary = ParameterSummary,
        MassTotalKg = MassTotalKg,
        AllFourDimensionsVerified = AllFourDimensionsVerified,
        ReleaseNotes = ReleaseNotes,
        Cad2DStatus = Cad2DStatus,
        Cad2DStatusNote = Cad2DStatusNote,
        Cad2DSubfolder = Cad2DSubfolder,
        Cad2DBinderPdfRelativePath = Cad2DBinderPdfRelativePath,
        Cad2DTrussDwgRelativePath = Cad2DTrussDwgRelativePath,
        Cad2DPortalDwgRelativePath = Cad2DPortalDwgRelativePath,
        Cad2DSheetPdfCount = Cad2DSheetPdfCount,
        Cad2DVehicleSelfWeightKg = Cad2DVehicleSelfWeightKg,
        Cad2DExportedAt = Cad2DExportedAt
    };
}

public sealed class CrossSectionDesignSnapshotRecord
{
    public string BridgeName { get; set; } = string.Empty;
    public double BottomWidthMm { get; set; }
    public double? WebTopWidthMm { get; set; }
    public double DeckTotalWidthMm { get; set; }
    public double GirderHeightMm { get; set; }
    public double WingRootThickMm { get; set; } = 400.0;
    public double WingTipThickMm { get; set; } = 220.0;
    public bool IsStreamlinedBox { get; set; }
    public double? NoseTipHeightMm { get; set; }
    public string RailMode { get; set; } = "fixed";
    public double? RailGaugeTargetMm { get; set; }
    public double WalkwayToSoffitMm { get; set; } = 2000.0;
    public double RatedLoadKn { get; set; } = 15.69;
    public List<string> InspectionTargets { get; set; } = ["soffit", "web", "wing_soffit"];

    public int N1 { get; set; } = 4;
    public int N2 { get; set; } = 5;
    public double ArmDeltaMm { get; set; }
    public double MinClearanceRequirementMm { get; set; } = 150.0;
    public double MaxReachRequirementMm { get; set; } = 3300.0;
    public double CarRailGaugeMm { get; set; } = 4200.0;
    public double CarTrueWidthMm { get; set; } = 18886.7;
    public double CarTrueHeightMm { get; set; } = 8644.8;
    public double CarCantileverLenMm { get; set; } = VehicleModelBaselineProfile.NominalCantileverMm;
    public double MinClearanceMm { get; set; }
    public double WorstReachMm { get; set; }
    public string WorstReachZone { get; set; } = string.Empty;
    public double TowerEdgeGapMm { get; set; }
    public double PlatformMinusDeckYMm { get; set; }
    public string AccessAdvisory { get; set; } = string.Empty;
    public bool IsGeometryFeasible { get; set; }

    public bool ApdlVerified { get; set; }
    public bool ApdlOverallPass { get; set; }
    public double ApdlMassTotKg { get; set; }
    public double ApdlLc2UyTipMm { get; set; }
    public double ApdlLimCantMm { get; set; }
    public double ApdlLc2UyMidMm { get; set; }
    public double ApdlLimMidMm { get; set; }
    public double ApdlLc2SmainMpa { get; set; }
    public double ApdlSAllowLc2Mpa { get; set; }
    public double ApdlLc5UyTipMm { get; set; }
    public double ApdlFMode1Hz { get; set; }
    public double ApdlNfK4 { get; set; }
    public double ApdlMaxEqErrPct { get; set; }
    public string ApdlWorkdir { get; set; } = string.Empty;
    public List<string> ApdlViolations { get; set; } = [];

    public bool CadRebuilt { get; set; }
    public string CadOutFolder { get; set; } = string.Empty;
    public double CadEstMassKg { get; set; }
    public string CadIsoImagePath { get; set; } = string.Empty;
    public string CadAcceptanceStatusText { get; set; } = string.Empty;
    public double? CadBRepWidthMm { get; set; }
    public double? CadBRepHeightMm { get; set; }
    public double? CadBRepGaugeMm { get; set; }
    public double? CadBRepPlatformYMm { get; set; }
    public List<string> CadModifiedPartRelPaths { get; set; } = [];
    public string Associative2DDrawingReportPath { get; set; } = string.Empty;
    public string DfmDrawingNotesSummary { get; set; } = string.Empty;

    public double? SoftMassCapKg { get; set; }
    public bool SoftMassWaivable { get; set; }
    public string ScopeStatement { get; set; } = string.Empty;
    public DateTime UpdatedAt { get; set; } = DateTime.Now;
}

public sealed class DesignProjectRecord
{
    public string Id { get; set; } = string.Empty;

    public string Name { get; set; } = "默认检查车设计项目";

    public string DesignStage { get; set; } = "Exploring";

    public string FrozenVersionTag { get; set; } = string.Empty;

    public DateTime? FrozenAt { get; set; }

    public string ReleaseOwnerName { get; set; } = string.Empty;

    public string ReleaseCompanyName { get; set; } = string.Empty;

    public string ReleaseBridgeProjectName { get; set; } = string.Empty;

    public string ReleaseDocPrefix { get; set; } = "JC-GD-NG";

    public string ReleaseDrawingDocPrefix { get; set; } = "JC4.2";

    public bool AutoExport2DDrawingsOnRelease { get; set; } = true;

    public List<DesignReleaseRecord> ReleaseHistory { get; set; } = [];

    [JsonIgnore]
    public bool IsFrozen => string.Equals(DesignStage, "Frozen", StringComparison.OrdinalIgnoreCase);

    [JsonIgnore]
    public string StageBadgeText => IsFrozen
        ? $"已归档研究版本 {(string.IsNullOrWhiteSpace(FrozenVersionTag) ? VersionTag : FrozenVersionTag)}"
        : "探索优化中";

    public DateTime CreatedAt { get; set; } = DateTime.Now;

    public DateTime UpdatedAt { get; set; } = DateTime.Now;

    public bool IsPinned { get; set; }

    public bool IsArchived { get; set; }

    public bool IsDefaultProject { get; set; }

    public string WorkspaceFolder { get; set; } = string.Empty;

    public bool IsWorkspaceMaterialized { get; set; }

    public string DesignGoalSummary { get; set; } = "以 70×70×5 mm 为母型基准，面向减重优化、提刚抗风、提载升级与复杂服役环境，开展分部位选材、三维联动改模与四维有限元校核。";

    public int CurrentVersionNumber { get; set; }

    public MemberSectionSpecRecord UpperChord { get; set; } = MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆");

    public MemberSectionSpecRecord LowerChord { get; set; } = MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆");

    public MemberSectionSpecRecord LowerTruss { get; set; } = MemberSectionSpecRecord.CreateBaseline("lower_truss", "下桁架");

    public FiveDomainStateRecord FiveDomainState { get; set; } = FiveDomainStateRecord.CreateBaseline();

    public List<FiveDomainSimulationRecord> FiveDomainSimulations { get; set; } = [];

    public List<LlmOptimizationTrajectoryRecord> LlmOptimizationTrajectories { get; set; } = [];

    public CadCaeSyncAuditRecord? LastCadCaeSync { get; set; }

    public SolidWorksMaterialSyncRecord? LastSolidWorksMaterialSync { get; set; }

    public CrossSectionDesignSnapshotRecord? CrossSectionDesign { get; set; }

    public string? LatestCadIsoImagePath { get; set; }

    public string? LastRecommendedScenarioTag { get; set; }

    public List<DesignVersionCheckpoint> VersionHistory { get; set; } = [];

    public string ActiveConversationId { get; set; } = string.Empty;

    public List<DesignConversationSummary> Conversations { get; set; } = [];

    public DesignProjectMetrics Metrics { get; set; } = new();

    [JsonIgnore]
    public string VersionTag => $"V{CurrentVersionNumber}";

    [JsonIgnore]
    public string VersionBadgeText
    {
        get
        {
            if (CurrentVersionNumber == 0 &&
                UpperChord.WidthMm == 70m && UpperChord.HeightMm == 70m && UpperChord.ThicknessMm == 5m &&
                LowerChord.WidthMm == 70m && LowerChord.HeightMm == 70m && LowerChord.ThicknessMm == 5m &&
                LowerTruss.WidthMm == 70m && LowerTruss.HeightMm == 70m && LowerTruss.ThicknessMm == 5m)
            {
                return "V0 · 母型基准 70×70×5";
            }

            return $"{VersionTag} · 上{UpperChord.SpecText} / 下{LowerChord.SpecText}";
        }
    }
}

public sealed class DesignProjectsIndexDocument
{
    public int SchemaVersion { get; set; } = 1;

    public string ActiveProjectId { get; set; } = string.Empty;

    public List<string> ProjectIds { get; set; } = [];
}
