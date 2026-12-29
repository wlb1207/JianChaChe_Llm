using System.Collections.ObjectModel;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.ViewModels;

public sealed class CrossSectionCandidateRowViewModel : ObservableObject
{
    public CrossSectionCandidateResult Candidate { get; init; } = null!;
    public string ConfigLabel => Candidate.ConfigLabel;
    public string DisplayConfigLabel => $"中跨{Candidate.N1}节·斜臂{Candidate.N2}节";
    public string RailGaugeText => $"轨距 {Candidate.RailGaugeMm / 1000.0:0.00} m";
    private VehiclePreviewGeometry? _concept;
    internal void ShowConcept(VehiclePreviewGeometry? preview)
    {
        if (ReferenceEquals(_concept, preview)) return;
        _concept = preview;
        OnPropertyChanged(nameof(ClearanceText));
        OnPropertyChanged(nameof(BadgeBgHex));
        OnPropertyChanged(nameof(BadgeFgHex));
        OnPropertyChanged(nameof(DetailNote));
        OnPropertyChanged(nameof(VerdictBadge));
    }
    public string ClearanceText => $"净距 {_concept?.Clearance.SignedMm ?? Candidate.MinClearanceMm:+0.0;-0.0;0.0} mm";
    public string ReachText => $"覆盖 {Candidate.WorstReachMm:0} mm";
    public bool IsAdaptive { get; init; }
    public string MassText => IsAdaptive ? $"覆盖 {Candidate.WorstReachMm:0} mm" : $"预估 {Candidate.EstMassKg:0} kg";
    public string VerdictBadge => _concept is not null ? (_concept.Interferes ? "概念干涉" : "概念预览") :
        Candidate.IsFeasible ? "几何通过" : Candidate.VerdictBadge;
    public string BadgeBgHex => _concept is not null ? (_concept.Interferes ? "#FFFEE2E2" : "#FFFEF3C7") :
        Candidate.IsFeasible ? "#FFDCFCE7" : "#FFFEE2E2";
    public string BadgeFgHex => _concept is not null ? (_concept.Interferes ? "#FFB91C1C" : "#FF92400E") :
        Candidate.IsFeasible ? "#FF15803D" : "#FFB91C1C";
    public string DetailNote => _concept is { } g
        ? $"{g.ArmAngleDeg:0.##}° 概念构型 · 示意{ClearanceText} · ΔH {g.DeltaHMm:+0.0;-0.0;0.0} mm"
        : Candidate.IsFeasible
        ? (IsAdaptive ? "几何初选" : $"几何参考 L'/400={Candidate.Jt1430CantDeflLimitMm:0.00} mm") +
            $" · 端塔隙 {Candidate.TowerEdgeGapMm:0} mm · 平台-桥面 {Candidate.PlatformMinusDeckYMm:+0;-0;0} mm"
        : string.Join("；", Candidate.Violations.Select(v => v.Detail));
}

public sealed partial class MainViewModel
{
    public sealed record BraceTopologyOption(string Code, string Label);
    private const double CsCanvasWidth = 392.0;
    private const double CsCanvasHeight = 204.0;

    private bool _isCrossSectionPanelExpanded;
    private bool _isCrossSectionBusy;
    private string _csPromptText = string.Empty;
    private string _csBottomWidthText = "7400";
    private string _csWebTopWidthText = "11000";
    private string _csDeckTotalWidthText = "17600";
    private string _csGirderHeightText = "3400";
    private string _csWalkwayClearanceText = "2000";
    private string _csRailGaugeText = "4200";
    private string _csRatedLoadKnText = "15";
    private string? _csRailMode = "fixed";
    private bool _csInspectSoffit = true;
    private bool _csInspectWeb = true;
    private bool _csInspectWing = true;
    private bool _csIsStreamlinedBox;
    private string _csNoseTipHeightText = string.Empty;

    private int _csSelectedN1 = 4;
    private int _csSelectedN2 = 6;
    private decimal _csChordB = 70m;
    private decimal _csChordH = 70m;
    private decimal _csChordT = 5m;
    private decimal _csWebT = 5m;
    private decimal _csCol70T = 5m;

    private string _csVerdictTitle = "就绪 · 冻结三维标定求解器 (32° 对称模板)";
    private string _csVerdictDetail = "选择公开断面预设或输入客户自然语言，即可实时求解 30 组 (N1, N2) 布置并可视化预览。";
    private string _csVerdictBgHex = "#FFF8FAFC";
    private string _csVerdictFgHex = "#FF0F172A";
    private string _csFaultLayerBadge = "待评估";
    private string _csFaultLayerBgHex = "#FFE2E8F0";
    private string _csFaultLayerFgHex = "#FF334155";
    private string _csClarificationText = string.Empty;
    private string _csApdlStatusText = "尚未运行变节数 ANSYS 18.0 实算复核";
    private string _csCadStatusText = "尚未生成并校核当前方案的三维装配";
    private string _csRepairStatusText = string.Empty;
    private const string DefaultArmAngleMode = "母型默认 32°";
    private string _csAngleMode = DefaultArmAngleMode;
    private double _csArmAngleDeg = 32.0;
    private string _csArmAngleInputText = "32";
    private string _csBraceTopology = "standard";
    private string _csOodGateStatus = "代理模型可信度门控：待控制器预筛";
    private string _csBudgetLockStatus = "预算守卫：待检 · 硬锁：保持";
    private string _csAcceptanceTier = "待验收 · 尚无 APDL/CAD 证据";
    private string _csUnifiedKnowledgeSummary = "统一知识库：尚未检索";

    private PointCollection _csBridgePolyPoints = [];
    private PointCollection _csCarOuterPoints = [];
    private Geometry _csCarTrussFillGeometry = Geometry.Empty;
    private Geometry _csCarTrussWebGeometry = Geometry.Empty;
    private Geometry _csCarGuardrailGeometry = Geometry.Empty;
    private PointCollection _csCarInnerPoints = [];
    private Geometry _csPortalGeometry = Geometry.Empty;
    private Geometry _csPortalBaseGeometry = Geometry.Empty;
    private Geometry _csRailGeometry = Geometry.Empty;
    private Geometry _csWalkwayGeometry = Geometry.Empty;
    private Geometry _csPlatformGeometry = Geometry.Empty;
    private Geometry _csEntryPlateGeometry = Geometry.Empty;
    private Geometry _csEntryCableGeometry = Geometry.Empty;
    private Geometry _csAccessGapGeometry = Geometry.Empty;
    private string _csAccessGapLabel = string.Empty;
    private double _csAccessGapLabelX;
    private double _csAccessGapLabelY;
    private bool _csHasAccessGapWarning;
    private double _csConflictX;
    private double _csConflictY;
    private bool _csHasConflictMarker;
    private string _csCanvasCaption = "2D 对称全断面实时包络图";

    private CrossSectionSolveResult? _lastCrossSectionSolve;
    private CrossSectionCandidateResult? _lastSelectedCandidate;
    private CrossSectionApdlResult? _lastCrossSectionApdl;
    private CrossSectionCadResult? _lastCrossSectionCad;
    private DesignRequirementMemory _csDecisionMemory = new();
    private readonly string _csSessionId = "session-" + Guid.NewGuid().ToString("N");
    private double? _csSoftMassCapKg;
    private bool _csSoftMassWaivable;
    private MassCapMode _csMassCapMode = MassCapMode.None;
    private string? _csMassCapScope;
    private bool _csRequiresLocalZoneCheck;
    private IReadOnlyList<string> _csHardLocks = [];
    private IReadOnlyDictionary<string, CrossSectionFieldState> _csFieldStates = new Dictionary<string, CrossSectionFieldState>();

    public ObservableCollection<CrossSectionCandidateRowViewModel> CrossSectionCandidates { get; } = [];
    public IReadOnlyList<CrossSectionPreset> CrossSectionPresets { get; } = CrossSectionEnvelopeService.GetBenchmarkPresets();

    public RelayCommand ToggleCrossSectionPanelCommand { get; private set; } = null!;
    public RelayCommand<string> LoadCrossSectionPresetCommand { get; private set; } = null!;
    public RelayCommand SolveCrossSectionCommand { get; private set; } = null!;
    public RelayCommand<CrossSectionCandidateRowViewModel> SelectCrossSectionCandidateCommand { get; private set; } = null!;
    public AsyncRelayCommand ParseCrossSectionNlCommand { get; private set; } = null!;
    public AsyncRelayCommand UpdateCrossSectionNlCommand { get; private set; } = null!;
    public AsyncRelayCommand RunCrossSectionApdlCommand { get; private set; } = null!;
    public AsyncRelayCommand RunCrossLayerRepairCommand { get; private set; } = null!;
    public AsyncRelayCommand RunCrossSectionCadRebuildCommand { get; private set; } = null!;
    public RelayCommand SyncCrossSectionToWorkbenchCommand { get; private set; } = null!;
    public RelayCommand SyncCrossSectionToChatCommand { get; private set; } = null!;
    public RelayCommand ExportCrossSectionSummaryCommand { get; private set; } = null!;
    public RelayCommand<string> StepArmAngleCommand { get; private set; } = null!;
    private string _csLastSummaryExportPath = string.Empty;
    public string CsLastSummaryExportPath { get => _csLastSummaryExportPath; private set => SetProperty(ref _csLastSummaryExportPath, value); }

    public IReadOnlyList<string> CsAngleModes { get; } = [DefaultArmAngleMode, "概念变倾角（30°–45° 连续可调）"];
    // The code list remains available for existing callers. The canvas binds to
    // the display list so persisted topology values stay unchanged.
    public IReadOnlyList<string> CsBraceTopologies { get; } = ["standard", "FRXFR", "K_BRACE", "X_BRACE"];
    public IReadOnlyList<BraceTopologyOption> CsBraceTopologyOptions { get; } =
    [
        new("standard", "标准斜腹杆 (standard)"),
        new("FRXFR", "交叉加强腹杆 (FRXFR)"),
        new("K_BRACE", "K 型撑 (K_BRACE)"),
        new("X_BRACE", "X 型撑 (X_BRACE)")
    ];
    private string CsBraceShortName => CsBraceTopologyOptions.First(x => x.Code == CsBraceTopology).Label
        .Split(" (", StringSplitOptions.None)[0].Replace(" ", string.Empty, StringComparison.Ordinal);
    private string CsConceptPreviewDetails => $"{CsArmAngleDeg:0.##}° · {CsBraceShortName}（仅静力复核）";

    public string CsConceptPreviewBadgeText => CsShowBoxEnvelope && CsFrozenLayout.CustomAngleMode
        ? $"概念预览 · {CsConceptPreviewDetails}" : string.Empty;

    public string CsAngleMode
    {
        get => _csAngleMode;
        set
        {
            if (!CsAngleModes.Contains(value, StringComparer.Ordinal)) return;
            if (!SetProperty(ref _csAngleMode, value)) return;
            if (!CsIsCustomAngleMode) CsArmAngleDeg = 32.0;
            InvalidateCrossSectionVerification("倾角模式已变化");
            OnPropertyChanged(nameof(CsIsCustomAngleMode));
            OnPropertyChanged(nameof(CsAngleSemanticText));
            UpdateUnifiedEngineeringStatus();
        }
    }

    public bool CsIsCustomAngleMode => CsAngleMode == CsAngleModes[1];

    public double CsArmAngleDeg
    {
        get => _csArmAngleDeg;
        set
        {
            if (!double.IsFinite(value)) return;
            var angle = Math.Clamp(value, 30.0, 45.0);
            if (!CsIsCustomAngleMode && angle != 32.0)
                CsAngleMode = CsAngleModes[1];
            if (SetProperty(ref _csArmAngleDeg, angle))
            {
                if (CsIsCustomAngleMode) InvalidateCrossSectionVerification("概念倾角已变化");
                OnPropertyChanged(nameof(CsAngleSemanticText));
                SyncArmAngleInputText();
            }
        }
    }

    public string CsArmAngleInputText
    {
        get => _csArmAngleInputText;
        set => SetProperty(ref _csArmAngleInputText, value);
    }

    private void SyncArmAngleInputText() =>
        CsArmAngleInputText = CsArmAngleDeg.ToString("G", CultureInfo.InvariantCulture);

    public void CommitCsArmAngleInput()
    {
        if (double.TryParse(CsArmAngleInputText, NumberStyles.Float, CultureInfo.InvariantCulture, out var angle) ||
            double.TryParse(CsArmAngleInputText, NumberStyles.Float, CultureInfo.CurrentCulture, out angle))
            CsArmAngleDeg = angle;
        // Also restore the current value for invalid, non-finite or unchanged input.
        SyncArmAngleInputText();
    }

    public string CsAngleSemanticText => CsFrozenLayout.NeedsL4 ? $"锁定倾角 32° · {CsBraceShortName} · {CsL4SupportText}"
        : !CsFrozenLayout.CustomAngleMode
        ? "标准母型倾角 32° · 支持完整仿真与 SolidWorks 原生三维重建"
        : $"概念倾角 {CsArmAngleDeg:0.##}° · 仅支持概念静力复核，暂不开放原生三维重建";

    public string CsBraceTopology
    {
        get => _csBraceTopology;
        set
        {
            if (CsBraceTopologies.Contains(value, StringComparer.Ordinal) &&
                SetProperty(ref _csBraceTopology, value))
            {
                InvalidateCrossSectionVerification("腹杆拓扑已变化");
                OnPropertyChanged(nameof(CsAngleSemanticText));
                UpdateUnifiedEngineeringStatus();
            }
        }
    }

    public string CsOodGateStatus
    {
        get => _csOodGateStatus;
        private set
        {
            if (!SetProperty(ref _csOodGateStatus, value)) return;
            OnPropertyChanged(nameof(CsOodGateBgHex));
            OnPropertyChanged(nameof(CsOodGateBorderHex));
            OnPropertyChanged(nameof(CsOodGateFgHex));
        }
    }

    public string CsBudgetLockStatus
    {
        get => _csBudgetLockStatus;
        private set
        {
            if (!SetProperty(ref _csBudgetLockStatus, value)) return;
            OnPropertyChanged(nameof(CsGuardDetails));
            OnPropertyChanged(nameof(CsBudgetLockBgHex));
            OnPropertyChanged(nameof(CsBudgetLockBorderHex));
            OnPropertyChanged(nameof(CsBudgetLockFgHex));
        }
    }

    public string CsAcceptanceTier
    {
        get => _csAcceptanceTier;
        private set
        {
            if (!SetProperty(ref _csAcceptanceTier, value)) return;
            OnPropertyChanged(nameof(CsAcceptanceTierBgHex));
            OnPropertyChanged(nameof(CsAcceptanceTierBorderHex));
            OnPropertyChanged(nameof(CsAcceptanceTierFgHex));
        }
    }

    public string CsOodGateBgHex => StatusBadgeColors(CsOodGateStatus).Background;
    public string CsOodGateBorderHex => StatusBadgeColors(CsOodGateStatus).Border;
    public string CsOodGateFgHex => StatusBadgeColors(CsOodGateStatus).Foreground;
    public string CsBudgetLockBgHex => StatusBadgeColors(CsBudgetLockStatus).Background;
    public string CsBudgetLockBorderHex => StatusBadgeColors(CsBudgetLockStatus).Border;
    public string CsBudgetLockFgHex => StatusBadgeColors(CsBudgetLockStatus).Foreground;
    public string CsAcceptanceTierBgHex => StatusBadgeColors(CsAcceptanceTier).Background;
    public string CsAcceptanceTierBorderHex => StatusBadgeColors(CsAcceptanceTier).Border;
    public string CsAcceptanceTierFgHex => StatusBadgeColors(CsAcceptanceTier).Foreground;

    private static (string Background, string Border, string Foreground) StatusBadgeColors(string status)
    {
        if (status.Contains("OOD_REJECT", StringComparison.OrdinalIgnoreCase) ||
            status.Contains(Wave3BClosedLoopGovernance.BudgetExhausted, StringComparison.OrdinalIgnoreCase) ||
            status.Contains("HARD_LOCK_VIOLATION", StringComparison.OrdinalIgnoreCase) ||
            status.Contains("直算", StringComparison.Ordinal) ||
            status.Contains("拒判", StringComparison.Ordinal) ||
            status.Contains("超限", StringComparison.Ordinal) ||
            status.Contains("耗尽", StringComparison.Ordinal))
            return ("#FFFEF2F2", "#FFFCA5A5", "#FF991B1B");

        if (status.Contains("BORDERLINE", StringComparison.OrdinalIgnoreCase) ||
            status.Contains(Wave3BClosedLoopGovernance.ApdlConceptVerifiedPendingCad, StringComparison.OrdinalIgnoreCase) ||
            status.Contains("警告", StringComparison.Ordinal) ||
            status.StartsWith("APDL_CONCEPT", StringComparison.Ordinal) ||
            status.Contains("待 CAD", StringComparison.Ordinal) ||
            status.Contains("占用中", StringComparison.Ordinal) ||
            status.Contains("边界", StringComparison.Ordinal))
            return ("#FFFFFBEB", "#FFFCD34D", "#FF92400E");

        if (status.Contains(CleanPiGpGateService.InDomainHighConfidence, StringComparison.OrdinalIgnoreCase) ||
            status.Contains(Wave3BClosedLoopGovernance.CadReadbackMappedAnsysVerified, StringComparison.OrdinalIgnoreCase) ||
            status.StartsWith("预算守卫：可用", StringComparison.Ordinal) ||
            status.StartsWith("域内高置信", StringComparison.Ordinal) ||
            status is "正常" or "可用" or "高置信" or "已验证")
            return ("#FFECFDF5", "#FF86EFAC", "#FF166534");

        return ("#FFF1F5F9", "#FFCBD5E1", "#FF334155");
    }

    public string CsUnifiedKnowledgeSummary { get => _csUnifiedKnowledgeSummary; private set => SetProperty(ref _csUnifiedKnowledgeSummary, value); }

    public bool IsCrossSectionPanelExpanded
    {
        get => _isCrossSectionPanelExpanded;
        set
        {
            if (SetProperty(ref _isCrossSectionPanelExpanded, value) && value)
            {
                if (IsMaterialConfigPanelExpanded) IsMaterialConfigPanelExpanded = false;
                if (IsReleasePanelExpanded) IsReleasePanelExpanded = false;
                if (IsParameterWorkbenchExpanded) IsParameterWorkbenchExpanded = false;
                if (IsSideChatPanelExpanded) IsSideChatPanelExpanded = false;
                if (IsDatabaseCenterPanelExpanded) IsDatabaseCenterPanelExpanded = false;
                if (_lastCrossSectionSolve is null && !IsCrossSectionBusy && !CsNeedsProfile)
                {
                    SolveCrossSectionCore();
                }
            }
        }
    }

    public string CrossSectionShortBadge => _lastCrossSectionSolve?.Status switch
    {
        CrossSectionSolveStatus.CandidatesFound => $"跨断面选型 · ({_csSelectedN1},{_csSelectedN2})",
        CrossSectionSolveStatus.InfeasibleInTemplate => "跨断面选型 · 越界无解",
        CrossSectionSolveStatus.InputIncomplete => "跨断面选型 · 待补缺项",
        _ => "跨断面智能选型"
    };

    public bool IsCrossSectionBusy
    {
        get => _isCrossSectionBusy;
        set
        {
            if (!SetProperty(ref _isCrossSectionBusy, value)) return;
            OnPropertyChanged(nameof(IsCrossSectionIdle));
            OnPropertyChanged(nameof(CsApdlStatusDisplay));
            OnPropertyChanged(nameof(CsBusyStatusText));
            UpdateCrossSectionBudgetStatus();
        }
    }

    public bool IsCrossSectionIdle => !_isCrossSectionBusy;
    public bool CsCanRunCrossLayerRepair => CsCanUseNativeTemplate || CsCanCompileL4;
    public bool CsCanRunCadRebuild => CsCanUseNativeTemplate || CsCanCompileL4;
    public bool CsCanRunSectionAnalysis => !CsEstimatedReference && (!CsRoutesToL4 || CsCanCompileL4);
    public string CsStep3ActionHint => CsEstimatedReference ? "请在对话中补齐上方暂估项的实测值，再进行仿真与三维重建。"
        : CsFrozenLayout.CustomAngleMode || CsRoutesToL4 ? CsL4SupportText
        : "当前为 32° 标准母型。完成 APDL 复核后可继续跨层分析和三维副本重建。";
    public string CsBusyStatusText => IsCrossSectionBusy
        ? (CsApdlStatusText.StartsWith("正在", StringComparison.Ordinal) ? CsApdlStatusText :
            CsCadStatusText.StartsWith("正在", StringComparison.Ordinal) ? CsCadStatusText :
            CsRepairStatusText.StartsWith("正在", StringComparison.Ordinal) ? CsRepairStatusText : "正在处理当前断面方案…")
        : string.Empty;

    public string CsPromptText { get => _csPromptText; set => SetProperty(ref _csPromptText, value); }
    public string CsBottomWidthText { get => _csBottomWidthText; set => SetProperty(ref _csBottomWidthText, value); }
    public string CsWebTopWidthText { get => _csWebTopWidthText; set => SetProperty(ref _csWebTopWidthText, value); }
    public string CsDeckTotalWidthText { get => _csDeckTotalWidthText; set => SetProperty(ref _csDeckTotalWidthText, value); }
    public string CsGirderHeightText { get => _csGirderHeightText; set => SetProperty(ref _csGirderHeightText, value); }
    public string CsWalkwayClearanceText { get => _csWalkwayClearanceText; set => SetProperty(ref _csWalkwayClearanceText, value); }
    public string CsRailGaugeText { get => _csRailGaugeText; set => SetProperty(ref _csRailGaugeText, value); }
    public string CsRatedLoadKnText { get => _csRatedLoadKnText; set => SetProperty(ref _csRatedLoadKnText, value); }

    public bool CsInspectSoffit { get => _csInspectSoffit; set => SetProperty(ref _csInspectSoffit, value); }
    public bool CsInspectWeb { get => _csInspectWeb; set => SetProperty(ref _csInspectWeb, value); }
    public bool CsInspectWing { get => _csInspectWing; set => SetProperty(ref _csInspectWing, value); }

    public bool CsIsFixedRail { get => _csRailMode == "fixed"; set { if (value) SetRailMode("fixed"); } }
    public bool CsIsFreeRail { get => _csRailMode == "free"; set { if (value) SetRailMode("free"); } }

    private void SetRailMode(string? mode)
    {
        _csRailMode = mode;
        OnPropertyChanged(nameof(CsIsFixedRail));
        OnPropertyChanged(nameof(CsIsFreeRail));
    }

    public bool CsIsStreamlinedBox
    {
        get => _csIsStreamlinedBox;
        set => SetProperty(ref _csIsStreamlinedBox, value);
    }

    public string CsNoseTipHeightText
    {
        get => _csNoseTipHeightText;
        set => SetProperty(ref _csNoseTipHeightText, value);
    }

    public MassCapMode CsMassCapMode => _csMassCapMode;
    public string? CsMassCapScope => _csMassCapScope;
    public bool CsRequiresLocalZoneCheck => _csRequiresLocalZoneCheck;
    public IReadOnlyList<string> CsHardLocks => _csHardLocks;
    public IReadOnlyDictionary<string, CrossSectionFieldState> CsFieldStates => _csFieldStates;
    public bool CsHasFieldStateSummary => !string.IsNullOrWhiteSpace(CsFieldStateSummary);

    private static string FieldLabel(string key) => key switch
    {
        "rail_gauge" or "rail_gauge_mm" => "轨距", "inspection_coverage" or "inspection_targets" => "检修范围",
        "n1" => "中跨节数", "n2" => "斜臂节数", "layout" => "总体布置", "plate_material" => "板材",
        "plate_thickness" => "板厚", "chord_section" => "弦杆截面", "hard_mass_cap" => "质量上限",
        "rated_load_kn" => "额定载荷", "walkway_to_soffit_mm" => "踏板净高", "nose_tip_height_mm" => "风嘴高",
        "rail_mode" => "轨道模式", "deck_total_width_mm" => "桥面总宽", "girder_height_mm" => "梁高",
        "bottom_width_mm" => "底板宽", "web_top_width_mm" => "腹板顶宽", "mass_cap_kg" => "质量上限",
        _ => key
    };

    public string CsFieldStateSummary
    {
        get
        {
            var parts = new List<string>();
            if (_csHardLocks.Count > 0) parts.Add($"锁定 {string.Join("、", _csHardLocks.Select(FieldLabel))}");
            if (_csSoftMassCapKg.HasValue)
            {
                var modeLabel = _csMassCapMode switch
                {
                    MassCapMode.Hard => "硬封顶",
                    MassCapMode.SoftWaivable => "软目标可让步",
                    MassCapMode.PendingClarification => "待澄清口径/许可",
                    _ => "参考"
                };
                parts.Add($"质量上限 {_csSoftMassCapKg.Value:0} kg（{modeLabel}）");
            }
            var pending = _csFieldStates.Where(kv => kv.Value == CrossSectionFieldState.PendingClarification).Select(kv => kv.Key).ToList();
            if (pending.Count > 0) parts.Add($"待补 {string.Join("、", pending.Select(FieldLabel))}");
            if (_csFieldStates.Values.Contains(CrossSectionFieldState.EstimatedReference))
                parts.Add("常规箱梁暂估参考，实算前核对图纸");
            if (_csRequiresLocalZoneCheck) parts.Add("需核局部踩踏(P16)");
            return string.Join(" · ", parts);
        }
    }

    private void NotifyCrossSectionProvenanceChanged()
    {
        OnPropertyChanged(nameof(CsMassCapMode));
        OnPropertyChanged(nameof(CsMassCapScope));
        OnPropertyChanged(nameof(CsRequiresLocalZoneCheck));
        OnPropertyChanged(nameof(CsHardLocks));
        OnPropertyChanged(nameof(CsFieldStates));
        OnPropertyChanged(nameof(CsFieldStateSummary));
        SelectCrossSectionCandidateCommand?.RaiseCanExecuteChanged();
        OnPropertyChanged(nameof(CsHasFieldStateSummary));
    }

    public int CsSelectedN1
    {
        get => _csSelectedN1;
        set { if (SetProperty(ref _csSelectedN1, Math.Clamp(value, 2, 7))) OnPropertyChanged(nameof(CrossSectionShortBadge)); }
    }

    public int CsSelectedN2
    {
        get => _csSelectedN2;
        set { if (SetProperty(ref _csSelectedN2, Math.Clamp(value, 3, 7))) OnPropertyChanged(nameof(CrossSectionShortBadge)); }
    }

    public decimal CsChordB { get => _csChordB; set { if (SetProperty(ref _csChordB, value)) OnPropertyChanged(nameof(CsSectionSpecLine)); } }
    private bool _suppressCsChordRefresh;

    public decimal CsChordH
    {
        get => _csChordH;
        set
        {
            if (SetProperty(ref _csChordH, value))
            {
                OnPropertyChanged(nameof(CsSectionSpecLine));
                if (!_suppressCsChordRefresh && _lastCrossSectionSolve is not null && _lastSelectedCandidate is not null)
                {
                    var inp = BuildBridgeInputFromFields();
                    if (inp.BottomWidthMm.HasValue && inp.DeckTotalWidthMm.HasValue && inp.GirderHeightMm.HasValue && inp.WalkwayToSoffitMm.HasValue)
                    {
                        var refreshed = CrossSectionEnvelopeService.Solve(inp, (double)_csChordH);
                        if (refreshed.EvaluatedTotal == 0)
                        {
                            SolveCrossSectionCore();
                            return;
                        }
                        _lastCrossSectionSolve = refreshed;
                        _lastCrossSectionApdl = null;
                        _lastCrossSectionCad = null;
                        CsApdlStatusText = "弦高已变化，须重新复核力学结果";
                        CsCadStatusText = "弦高已变化，须重新核验装配";
                        var updated = CrossSectionEnvelopeService.EvaluateSingleCandidate(inp, CsSelectedN1, CsSelectedN2, (double)_csChordH);
                        _lastSelectedCandidate = updated;
                        CrossSectionCandidates.Clear();
                        var options = refreshed.Candidates.Count > 0 ? refreshed.Candidates : refreshed.NearestMisses;
                        foreach (var item in options.Take(8))
                            CrossSectionCandidates.Add(new CrossSectionCandidateRowViewModel { Candidate = item });
                        CsVerdictTitle = $"弦高 {CsChordH:0.#} mm · 当前 ({CsSelectedN1},{CsSelectedN2}) · {refreshed.FeasibleCount}/{refreshed.EvaluatedTotal} 组通过预筛";
                        CsVerdictBgHex = updated.IsFeasible ? "#FFDCFCE7" : "#FFFEE2E2";
                        CsVerdictFgHex = updated.IsFeasible ? "#FF166534" : "#FF991B1B";
                        if (updated.IsFeasible)
                        {
                            CsVerdictDetail = $"轨距 {updated.RailGaugeMm / 1000.0:0.00}m · 最小防撞净距 +{updated.MinClearanceMm:0.0}mm · 最远覆盖 {updated.WorstReachMm:0.0}mm · 预估 {updated.EstMassKg:0}kg · 悬臂挠度限值 L'/400={updated.Jt1430CantDeflLimitMm:0.00}mm"
                                + (string.IsNullOrWhiteSpace(updated.AccessAdvisory) ? string.Empty : $" {updated.AccessAdvisory}。");
                        }
                        else
                        {
                            CsVerdictDetail = $"当前组合 {updated.ConfigLabel} 未通过预筛。" +
                                string.Join("；", updated.Violations.Select(v => v.Detail));
                        }
                        UpdateFaultLayerBadge();
                        RefreshCrossSectionCanvas(_lastCrossSectionSolve.BridgeHalfPolygon, updated);
                        SyncCrossSectionSnapshotToActiveProject();
                    }
                }
            }
        }
    }
    public decimal CsChordT { get => _csChordT; set { if (SetProperty(ref _csChordT, value)) OnPropertyChanged(nameof(CsSectionSpecLine)); } }
    public decimal CsWebT { get => _csWebT; set { if (SetProperty(ref _csWebT, value)) OnPropertyChanged(nameof(CsSectionSpecLine)); } }
    public decimal CsCol70T { get => _csCol70T; set { if (SetProperty(ref _csCol70T, value)) OnPropertyChanged(nameof(CsSectionSpecLine)); } }

    public string CsSectionSpecLine => CsNeedsProfile ? CsProfileSelection : _lastSelectedCandidate is null
        ? "当前没有候选方案"
        : $"{(_lastSelectedCandidate.IsFeasible ? "当前方案" : "待修正组合")}：中跨{CsSelectedN1}节·斜臂{CsSelectedN2}节 · 主弦 {CsChordB:0}×{CsChordH:0}×{CsChordT:0} · 腹杆 {CsWebT:0}mm · 端柱 {CsCol70T:0}mm";

    public string CsVerdictTitle { get => _csVerdictTitle; set => SetProperty(ref _csVerdictTitle, value); }
    public string CsVerdictDetail
    {
        get => _csVerdictDetail;
        set
        {
            if (!SetProperty(ref _csVerdictDetail, value)) return;
            OnPropertyChanged(nameof(CsShowClarification));
            OnPropertyChanged(nameof(CsHasAdaptiveText));
        }
    }
    public string CsVerdictBgHex { get => _csVerdictBgHex; set => SetProperty(ref _csVerdictBgHex, value); }
    public string CsVerdictFgHex { get => _csVerdictFgHex; set => SetProperty(ref _csVerdictFgHex, value); }
    // Overlay the concept status without losing a mother-specific "登临待核" or "仅供分析".
    private bool ShowsConceptGeometry => CsShowBoxEnvelope && CsPreviewGeometry is { IsSchematic: true };
    public string CsFaultLayerBadge
    {
        get => !ShowsConceptGeometry ? _csFaultLayerBadge : CsFrozenLayout.NeedsL4
            ? (CsPreviewGeometry!.Interferes ? "示意干涉 · 请核对净距" : "腹杆预览 · L4 独立校核")
            : CsPreviewGeometry!.Interferes
            ? "概念倾角干涉 · 请调小倾角或增节数" : "概念构型预览 · 仅静力复核";
        set => SetProperty(ref _csFaultLayerBadge, value);
    }
    public string CsFaultLayerBgHex
    {
        get => !ShowsConceptGeometry ? _csFaultLayerBgHex : CsPreviewGeometry!.Interferes ? "#FFFEE2E2" : "#FFFEF3C7";
        set => SetProperty(ref _csFaultLayerBgHex, value);
    }
    public string CsFaultLayerFgHex
    {
        get => !ShowsConceptGeometry ? _csFaultLayerFgHex : CsPreviewGeometry!.Interferes ? "#FFB91C1C" : "#FF92400E";
        set => SetProperty(ref _csFaultLayerFgHex, value);
    }
    public string CsClarificationText
    {
        get => _csClarificationText;
        set
        {
            if (!SetProperty(ref _csClarificationText, value)) return;
            OnPropertyChanged(nameof(CsHasClarification));
            OnPropertyChanged(nameof(CsShowClarification));
        }
    }
    public bool CsShowClarification => CsHasClarification && CsClarificationText != CsVerdictDetail;
    public bool CsHasClarification => !string.IsNullOrWhiteSpace(_csClarificationText);
    public string CsApdlStatusText { get => _csApdlStatusText; set { if (SetProperty(ref _csApdlStatusText, value)) OnPropertyChanged(nameof(CsBusyStatusText)); } }
    public string CsCadStatusText { get => _csCadStatusText; set { if (SetProperty(ref _csCadStatusText, value)) OnPropertyChanged(nameof(CsBusyStatusText)); } }
    public string CsRepairStatusText { get => _csRepairStatusText; set { if (SetProperty(ref _csRepairStatusText, value)) { OnPropertyChanged(nameof(CsHasRepairStatus)); OnPropertyChanged(nameof(CsBusyStatusText)); } } }
    public bool CsHasRepairStatus => !string.IsNullOrWhiteSpace(_csRepairStatusText);

    public PointCollection CsBridgePolyPoints
    {
        get => _csBridgePolyPoints;
        set { if (SetProperty(ref _csBridgePolyPoints, value)) OnPropertyChanged(nameof(CsHasBridgePreview)); }
    }
    public bool CsHasBridgePreview => CsBridgePolyPoints is { Count: >= 3 };
    public PointCollection CsCarOuterPoints { get => _csCarOuterPoints; set => SetProperty(ref _csCarOuterPoints, value); }
    public Geometry CsCarTrussFillGeometry { get => _csCarTrussFillGeometry; set => SetProperty(ref _csCarTrussFillGeometry, value); }
    public Geometry CsCarTrussWebGeometry { get => _csCarTrussWebGeometry; set => SetProperty(ref _csCarTrussWebGeometry, value); }
    public Geometry CsCarGuardrailGeometry { get => _csCarGuardrailGeometry; set => SetProperty(ref _csCarGuardrailGeometry, value); }
    public PointCollection CsCarInnerPoints { get => _csCarInnerPoints; set => SetProperty(ref _csCarInnerPoints, value); }
    public Geometry CsPortalGeometry { get => _csPortalGeometry; set => SetProperty(ref _csPortalGeometry, value); }
    public Geometry CsPortalBaseGeometry { get => _csPortalBaseGeometry; set => SetProperty(ref _csPortalBaseGeometry, value); }
    public Geometry CsRailGeometry { get => _csRailGeometry; set => SetProperty(ref _csRailGeometry, value); }
    public Geometry CsWalkwayGeometry { get => _csWalkwayGeometry; set => SetProperty(ref _csWalkwayGeometry, value); }
    public Geometry CsPlatformGeometry { get => _csPlatformGeometry; set => SetProperty(ref _csPlatformGeometry, value); }
    public Geometry CsEntryPlateGeometry { get => _csEntryPlateGeometry; set => SetProperty(ref _csEntryPlateGeometry, value); }
    public Geometry CsEntryCableGeometry { get => _csEntryCableGeometry; set => SetProperty(ref _csEntryCableGeometry, value); }
    public Geometry CsAccessGapGeometry { get => _csAccessGapGeometry; set => SetProperty(ref _csAccessGapGeometry, value); }
    public string CsAccessGapLabel { get => _csAccessGapLabel; set => SetProperty(ref _csAccessGapLabel, value); }
    public double CsAccessGapLabelX { get => _csAccessGapLabelX; set => SetProperty(ref _csAccessGapLabelX, value); }
    public double CsAccessGapLabelY { get => _csAccessGapLabelY; set => SetProperty(ref _csAccessGapLabelY, value); }
    public bool CsHasAccessGapWarning { get => _csHasAccessGapWarning; set => SetProperty(ref _csHasAccessGapWarning, value); }
    public double CsConflictX { get => _csConflictX; set => SetProperty(ref _csConflictX, value); }
    public double CsConflictY { get => _csConflictY; set => SetProperty(ref _csConflictY, value); }
    public bool CsHasConflictMarker { get => _csHasConflictMarker; set => SetProperty(ref _csHasConflictMarker, value); }
    public string CsCanvasCaption { get => _csCanvasCaption; set => SetProperty(ref _csCanvasCaption, value); }

    private void InitializeCrossSectionCommands()
    {
        OpenSectionL4Command = new AsyncRelayCommand(() => OpenL4FromCanvasAsync());
        L4.PropertyChanged += (_, args) => { if (args.PropertyName == nameof(L4.Busy)) NotifySupport(); };
        InitializeAdaptiveLayout();
        ToggleCrossSectionPanelCommand = new RelayCommand(() =>
        {
            if (IsCrossSectionPanelExpanded && IsCanvasDefinition) CloseDesignCanvas();
            else ShowDesignStep(1);
        });

        LoadCrossSectionPresetCommand = new RelayCommand<string>(key =>
        {
            var preset = CrossSectionPresets.FirstOrDefault(p => string.Equals(p.Key, key, StringComparison.OrdinalIgnoreCase));
            if (preset is null) return;
            ClearAdaptiveVerdict();
            ResetSectionDialogue();
            CsPromptText = _csLastParsedText = preset.SamplePrompt;
            _csDecisionMemory = new DesignRequirementMemory();
            _csDecisionMemory.Merge(ActiveProject?.Id, CsPromptText, [], CsSelectedN1, CsSelectedN2,
                ActiveProject?.FiveDomainState?.EffectivePlateMaterialCode);
            _csSoftMassCapKg = null;
            _csSoftMassWaivable = false;
            _csMassCapMode = MassCapMode.None;
            _csMassCapScope = null;
            _csRequiresLocalZoneCheck = false;
            _csLockedSpec = null;
            _csHardLocks = preset.Input.RailMode == "fixed" ? ["rail_gauge", "inspection_coverage"] : ["inspection_coverage"];
            _csFieldStates = new Dictionary<string, CrossSectionFieldState>
            {
                ["preset"] = CrossSectionFieldState.DefaultPreset
            };
            ApplyBridgeInputToFields(preset.Input);
            NotifyCrossSectionProvenanceChanged();
            _suppressCsChordRefresh = true;
            try
            {
                CsChordB = 70m; CsChordH = 70m; CsChordT = 5m; CsWebT = 5m; CsCol70T = 5m;
            }
            finally
            {
                _suppressCsChordRefresh = false;
            }
            _lastCrossSectionApdl = null;
            _lastCrossSectionCad = null;
            CsApdlStatusText = "已切换预设断面 · 点击下方按钮可实时运行 ANSYS 18.0 变节数实算";
            CsRepairStatusText = string.Empty;
            SolveCrossSectionCore();
        });

        SolveCrossSectionCommand = new RelayCommand(() =>
        {
            if (IsCrossSectionBusy) return;
            ClearAdaptiveVerdict();
            SolveCrossSectionCore();
        });

        SelectCrossSectionCandidateCommand = new RelayCommand<CrossSectionCandidateRowViewModel>(row =>
        {
            if (row?.Candidate is null) return;
            if (CsSelectedN1 != row.Candidate.N1 || CsSelectedN2 != row.Candidate.N2)
                InvalidateCrossSectionVerification("已切换构型");
            if (!IsCrossSectionBusy && CsAdaptiveState.Length > 0 &&
                (CsSelectedN1 != row.Candidate.N1 || CsSelectedN2 != row.Candidate.N2))
            {
                ClearAdaptiveVerdict();
                _lastCrossSectionApdl = null;
                _lastCrossSectionCad = null;
                CsApdlStatusText = "已切换候选，待重新计算。";
                CsCadStatusText = "已切换候选，待重建。";
                CsVerdictTitle = "手动选择 " + row.ConfigLabel;
                CsVerdictDetail = $"{row.ClearanceText} · {row.ReachText}。{row.Candidate.AccessAdvisory}";
            }
            _lastSelectedCandidate = row.Candidate;
            CsSelectedN1 = row.Candidate.N1;
            CsSelectedN2 = row.Candidate.N2;
            OnPropertyChanged(nameof(CsSectionSpecLine));
            if (_lastCrossSectionSolve is not null)
            {
                RefreshCrossSectionCanvas(_lastCrossSectionSolve.BridgeHalfPolygon, row.Candidate);
            }
        }, row => row is not null &&
            (_csDecisionMemory.LockedN1 is not int fixedMid || fixedMid == row.Candidate.N1) &&
            (_csDecisionMemory.LockedN2 is not int fixedArm || fixedArm == row.Candidate.N2));

        ParseCrossSectionNlCommand = new AsyncRelayCommand(() => ParseCrossSectionNlAsync(false));
        UpdateCrossSectionNlCommand = new AsyncRelayCommand(() => ParseCrossSectionNlAsync(true));
        RunCrossSectionApdlCommand = new AsyncRelayCommand(RunCrossSectionApdlAsync);
        RunCrossLayerRepairCommand = new AsyncRelayCommand(RunCrossLayerRepairAsync);
        RunCrossSectionCadRebuildCommand = new AsyncRelayCommand(RunCrossSectionCadRebuildAsync);
        SyncCrossSectionToWorkbenchCommand = new RelayCommand(SyncCrossSectionToWorkbench);
        SyncCrossSectionToChatCommand = new RelayCommand(SyncCrossSectionSummaryToChat);
        ExportCrossSectionSummaryCommand = new RelayCommand(ExportCrossSectionSummary);
        StepArmAngleCommand = new RelayCommand<string>(token =>
        {
            if (!double.TryParse(token, NumberStyles.Float, CultureInfo.InvariantCulture, out var step)) return;
            CsArmAngleDeg += step;
        });

        // Pre-populate Test-1A prompt without blocking startup
        CsPromptText = _csLastParsedText = CrossSectionPresets[1].SamplePrompt;
        UpdateUnifiedEngineeringStatus();
    }

    private void InvalidateCrossSectionVerification(string reason)
    {
        _lastCrossSectionApdl = null;
        _lastCrossSectionCad = null;
        CsApdlStatusText = $"参数已变化（{reason}），须重新复核";
        CsCadStatusText = "当前方案尚未完成 CAD 读回";
        CsOodGateStatus = "代理模型可信度门控：待控制器预筛";
        ApplyCleanGateReadback(null);
        if (!IsCrossSectionBusy && IsDesignCanvasOpen && DesignCanvasStep is 2 or 3)
            _ = QueueSectionScreeningAsync();
        CsAcceptanceTier = "待验收 · 尚无 APDL/CAD 证据";
    }

    private void UpdateUnifiedEngineeringStatus()
    {
        var query = new UnifiedEngineeringKnowledgeService().Query(CurrentSectionQuery(), topK: 1);
        var counts = string.Join(" / ", UnifiedEngineeringKnowledgeService.StoreIds.Select(id =>
            $"{id}={query.StoreCounts.GetValueOrDefault(id)}"));
        CsUnifiedKnowledgeSummary = $"统一知识库命中：{counts}";
        ShowKnowledgeHits(query);
        CsOodGateStatus = _csCleanGate?.StatusText ?? "代理模型可信度门控：待控制器预筛，未替代 ANSYS";
        if (_lastCrossSectionApdl?.Succeeded == true)
            CsOodGateStatus += " · APDL 实算已完成，门控状态仍需独立记录";
        UpdateCrossSectionBudgetStatus();
        CsAcceptanceTier = _lastCrossSectionApdl is { Succeeded: true, OverallPass: false }
            ? "初筛未通过 · 待确认超限与缺项"
            : CsFrozenLayout.CustomAngleMode && _lastCrossSectionApdl?.Succeeded == true
            ? "APDL_CONCEPT · 仅静力包络，未做 CAD 回读"
            : _lastCrossSectionCad?.Succeeded == true && _lastCrossSectionApdl?.OverallPass == true
            ? Wave3BClosedLoopGovernance.CadReadbackMappedAnsysVerified
            : _lastCrossSectionApdl?.Succeeded == true
                ? Wave3BClosedLoopGovernance.ApdlConceptVerifiedPendingCad
                : "待验收 · 尚无 APDL/CAD 证据";
    }

    private const int SectionEvaluationBudget = 7;
    private void UpdateCrossSectionBudgetStatus() =>
        CsBudgetLockStatus = $"预算守卫：{(IsCrossSectionBusy ? "占用中" : "可用")} · 每轮最多 {SectionEvaluationBudget} 次评估 · 硬锁：{(_csHardLocks.Count == 0 ? "保持默认" : string.Join("、", _csHardLocks.Select(FieldLabel)))}";

    private void SyncCrossSectionSummaryToChat()
    {
        var summary = $"断面闭环摘要\n" +
            $"倾角模式：{CsAngleSemanticText}\n" +
            $"腹杆拓扑：{CsBraceTopology}\n" +
            $"OOD：{CsOodGateStatus}\n" +
            $"预算/硬锁：{CsBudgetLockStatus}\n" +
            $"验收层级：{CsAcceptanceDisplay}\n" +
            $"{CsUnifiedKnowledgeSummary}";
        AddAssistantMessageForTask(null, summary, roleDisplay: "智能设计助手", isLocalKnowledge: true,
            sourceBadgeText: "⚙️ 统一工程知识库", sourceKind: "LocalEngine");
        PersistActiveConversationSnapshot();
    }

    private void AppendCrossSectionActionConclusion(string action, string status)
    {
        if (!HasCurrentSectionConversation || ChatMessages.Count == 0 || string.IsNullOrWhiteSpace(status)) return;
        AddAssistantMessage($"**{action}**\n{SectionStatusForDisplay(status)}", sourceBadgeText: "断面闭环状态", sourceKind: "LocalEngine");
        PersistActiveConversationSnapshot();
    }

    private void ExportCrossSectionSummary()
    {
        var fileName = $"cross_section_summary_{DateTime.Now:yyyyMMdd_HHmmss}.md";
        var path = Path.Combine(AppPaths.ReportsDirectory, fileName);
        Directory.CreateDirectory(AppPaths.ReportsDirectory);
        var selected = CsHasProfilePreview && _profileSolution!["selected"] is { } profile
            ? $"中跨{profile["n1"]}节·斜臂{profile["n2"]}节"
            : $"中跨{CsSelectedN1}节·斜臂{CsSelectedN2}节";
        // Preserve the technical scope in the exported record independently of the canvas wording.
        var evidence = !CsNeedsProfile && CsFrozenLayout.CustomAngleMode
            ? "APDL_CONCEPT · 概念净距仅供初筛，未进入 cad_verified_domain。"
            : CsEvidenceScope.Replace("\n", " ", StringComparison.Ordinal);
        var sb = new StringBuilder();
        sb.AppendLine("# 当前桥梁断面方案摘要");
        sb.AppendLine();
        sb.AppendLine($"- 导出时间：{DateTime.Now:yyyy-MM-dd HH:mm:ss}");
        sb.AppendLine($"- 桥梁类型：{CsBridgeKind}");
        sb.AppendLine($"- 断面条件：桥面总宽 {CsDeckTotalWidthText} mm，底板宽 {CsBottomWidthText} mm，梁高 {CsGirderHeightText} mm，既有轨距 {CsRailGaugeText} mm，踏板净高 {CsWalkwayClearanceText} mm，额定载重 {CsRatedLoadKnText} kN");
        sb.AppendLine($"- 推荐构型：{selected}");
        sb.AppendLine($"- 主弦规格：{CsChordB:0.#}×{CsChordH:0.#}×{CsChordT:0.#} mm");
        sb.AppendLine($"- 腹杆拓扑：{CsBraceTopologyOptions.First(x => x.Code == CsBraceTopology).Label}");
        sb.AppendLine($"- 倾角：{CsArmAngleDeg:0.##}°");
        sb.AppendLine($"- 材料：{ActiveProjectMaterialSummary}");
        sb.AppendLine();
        sb.AppendLine("## 知识库命中");
        foreach (var row in CsKnowledgeRows.Where(x => x.Hits > 0))
            sb.AppendLine($"- {row.Label} · {row.Title} · 命中 {row.Hits} 条");
        if (!CsKnowledgeRows.Any(x => x.Hits > 0)) sb.AppendLine("- 本轮未记录命中条文，需在交付前补充核对。");
        sb.AppendLine();
        sb.AppendLine("## APDL / CAD 状态");
        sb.AppendLine($"- APDL：{CsApdlStatusText}");
        sb.AppendLine($"- CAD：{CsCadStatusText}");
        sb.AppendLine($"- 适用边界：{evidence}");
        sb.AppendLine();
        sb.AppendLine("## 工程边界声明");
        sb.AppendLine("- engineering_release: false");
        sb.AppendLine("- whole_vehicle_verified: false");
        sb.AppendLine("- 本摘要用于当前断面条件、构型和证据边界的沟通记录，不代表整车工程放行、原生 CAD 验收或全车验证。");
        File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
        CsLastSummaryExportPath = path;
        StatusMessage = $"已导出当前方案摘要：{fileName}（位于 reports 目录）";
        AppendLog($"[CrossSection] 已导出当前方案摘要：{path}");
        if (HasCurrentSectionConversation && ChatMessages.Count > 0)
        {
            AddAssistantMessage($"已导出当前断面方案摘要：`{fileName}`。摘要保留了断面条件、构型、知识命中和边界声明。");
            PersistActiveConversationSnapshot();
        }
    }

    private void ApplyBridgeInputToFields(BridgeCrossSectionInput inp)
    {
        CsBottomWidthText = inp.BottomWidthMm?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
        CsWebTopWidthText = inp.WebTopWidthMm?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
        CsDeckTotalWidthText = inp.DeckTotalWidthMm?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
        CsGirderHeightText = inp.GirderHeightMm?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
        CsWalkwayClearanceText = inp.WalkwayToSoffitMm?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
        CsMinGapText = inp.MinClearanceMm > 0 ? inp.MinClearanceMm.ToString("R", CultureInfo.InvariantCulture) : "";
        CsMaxReachText = inp.MaxReachMm > 0 ? inp.MaxReachMm.ToString("R", CultureInfo.InvariantCulture) : "";
        CsRailGaugeText = inp.RailGaugeMm?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
        CsRatedLoadKnText = inp.RatedLoadKn?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
        SetRailMode(inp.RailMode);
        CsInspectSoffit = inp.InspectionTargets?.Contains("soffit") == true;
        CsInspectWeb = inp.InspectionTargets?.Contains("web") == true;
        CsInspectWing = inp.InspectionTargets?.Contains("wing_soffit") == true;
        CsIsStreamlinedBox = inp.IsStreamlinedBox;
        CsWingRootText = inp.IsStreamlinedBox ? "" : inp.WingRootThickMm.ToString("R", CultureInfo.InvariantCulture);
        CsWingTipText = inp.IsStreamlinedBox ? "" : inp.WingTipThickMm.ToString("R", CultureInfo.InvariantCulture);
        CsNoseTipHeightText = inp.NoseTipHeightMm?.ToString("R", CultureInfo.InvariantCulture) ?? string.Empty;
    }

    private BridgeCrossSectionInput BuildBridgeInputFromFields()
    {
        static double? ParseOpt(string s) => double.TryParse(s?.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) && double.IsFinite(v) ? v : null;
        var gh = ParseOpt(CsGirderHeightText);
        var targets = new List<string>();
        if (CsInspectSoffit) targets.Add("soffit");
        if (CsInspectWeb) targets.Add("web");
        if (CsInspectWing) targets.Add("wing_soffit");
        return new BridgeCrossSectionInput(
            "WPF_CrossSection",
            BottomWidthMm: ParseOpt(CsBottomWidthText),
            WebTopWidthMm: CsIsStreamlinedBox ? null : ParseOpt(CsWebTopWidthText),
            DeckTotalWidthMm: ParseOpt(CsDeckTotalWidthText),
            GirderHeightMm: gh,
            WingRootThickMm: ReadDimension(CsWingRootText) ?? ((gh ?? 0) >= 3200 ? 450.0 : 400.0),
            WingTipThickMm: ReadDimension(CsWingTipText) ?? ((gh ?? 0) >= 3200 ? 250.0 : 220.0),
            IsStreamlinedBox: CsIsStreamlinedBox,
            NoseTipHeightMm: CsIsStreamlinedBox ? ParseOpt(CsNoseTipHeightText) : null,
            RailMode: _csRailMode,
            RailGaugeMm: CsIsFixedRail ? ParseOpt(CsRailGaugeText) : null,
            WalkwayToSoffitMm: ParseOpt(CsWalkwayClearanceText),
            RatedLoadKn: ParseOpt(CsRatedLoadKnText),
            InspectionTargets: targets,
            MinClearanceMm: ReadDimension(CsMinGapText) ?? 0,
            MaxReachMm: ReadDimension(CsMaxReachText) ?? 0);
    }

    public void SolveCrossSectionCore()
    {
        if (CsNeedsProfile)
        {
            ClearProfileCandidates();
            return;
        }
        var inp = BuildBridgeInputFromFields();
        var res = CrossSectionEnvelopeService.Solve(inp, (double)CsChordH);
        _lastCrossSectionApdl = null;
        CsApdlStatusText = "当前需求尚未进行力学复核";
        _lastCrossSectionCad = null;
        CsCadStatusText = "当前需求尚未生成 CAD";
        _lastCrossSectionSolve = res;
        CrossSectionCandidates.Clear();

        switch (res.Status)
        {
            case CrossSectionSolveStatus.InputIncomplete:
                CsVerdictTitle = $"INPUT_INCOMPLETE · 缺失 {res.MissingFields.Count} 项关键输入";
                CsVerdictDetail = res.ScopeStatement;
                CsVerdictBgHex = "#FFFEF9C3";
                CsVerdictFgHex = "#FF854D0E";
                CsClarificationText = "需要追问补充：\n• " + string.Join("\n• ", res.MissingFields.Select(m => m.Prompt));
                _lastSelectedCandidate = null;
                RefreshCrossSectionCanvas([], null);
                break;

            case CrossSectionSolveStatus.InfeasibleInTemplate:
                CsVerdictTitle = res.EvaluatedTotal > 0
                    ? $"INFEASIBLE_IN_TEMPLATE · 当前弦高 {CsChordH:0.#} mm · 0/{res.EvaluatedTotal} 组通过预筛"
                    : "INFEASIBLE_IN_TEMPLATE · 输入条件与模板约束冲突";
                CsVerdictDetail = res.GlobalViolations.Count > 0
                    ? string.Join("；", res.GlobalViolations.Select(v => $"[{v.Standard}] {v.Detail}"))
                    : res.ScopeStatement;
                CsVerdictBgHex = "#FFFEE2E2";
                CsVerdictFgHex = "#FF991B1B";
                CsClarificationText = string.Empty;
                foreach (var m in res.NearestMisses)
                    CrossSectionCandidates.Add(new CrossSectionCandidateRowViewModel { Candidate = m });
                _lastSelectedCandidate = res.NearestMisses.FirstOrDefault();
                if (_lastSelectedCandidate is not null)
                {
                    CsVerdictDetail = $"最接近的组合 {_lastSelectedCandidate.ConfigLabel} 仍未通过。" +
                        string.Join("；", _lastSelectedCandidate.Violations.Select(v => v.Detail));
                    CsSelectedN1 = _lastSelectedCandidate.N1;
                    CsSelectedN2 = _lastSelectedCandidate.N2;
                }
                RefreshCrossSectionCanvas(res.BridgeHalfPolygon, _lastSelectedCandidate);
                break;

            case CrossSectionSolveStatus.CandidatesFound:
                var best = res.Recommended!;
                CsVerdictTitle = $"CANDIDATES_FOUND · 弦高 {CsChordH:0.#} mm · 推荐 ({best.N1}, {best.N2})（{res.FeasibleCount}/{res.EvaluatedTotal} 组通过预筛）";
                CsVerdictDetail = $"轨距 {best.RailGaugeMm / 1000.0:0.00}m · 最小防撞净距 +{best.MinClearanceMm:0.0}mm · 最远覆盖 {best.WorstReachMm:0.0}mm · 预估 {best.EstMassKg:0}kg · 悬臂挠度限值 L'/400={best.Jt1430CantDeflLimitMm:0.00}mm";
                if (res.Candidates.Count > 1 && res.Candidates[1].EstMassKg > best.EstMassKg)
                {
                    var alternative = res.Candidates[1];
                    CsVerdictDetail += $"。与可行组合 {alternative.ConfigLabel} 相比，预计轻 {alternative.EstMassKg - best.EstMassKg:0.#} kg。";
                }
                if (!string.IsNullOrWhiteSpace(best.AccessAdvisory))
                {
                    CsVerdictDetail += $" {best.AccessAdvisory}。";
                }
                CsVerdictBgHex = "#FFDCFCE7";
                CsVerdictFgHex = "#FF166534";
                CsClarificationText = string.Empty;
                foreach (var c in res.Candidates.Take(8))
                    CrossSectionCandidates.Add(new CrossSectionCandidateRowViewModel { Candidate = c });
                _lastSelectedCandidate = best;
                CsSelectedN1 = best.N1;
                CsSelectedN2 = best.N2;
                RefreshCrossSectionCanvas(res.BridgeHalfPolygon, best);
                break;
        }

        if (res.EvaluatedTotal > 0 && !_csHardLocks.Contains("chord_section"))
        {
            // Show layouts missed by the current height without changing user inputs.
            var extra = CrossSectionEnvelopeService.FindAdditionalLayouts(inp, res, [70, 80, 85, 100])
                .Where(c => (!(_csHardLocks.Contains("layout") || _csHardLocks.Contains("n1")) || c.N1 == CsSelectedN1)
                         && (!(_csHardLocks.Contains("layout") || _csHardLocks.Contains("n2")) || c.N2 == CsSelectedN2))
                .ToList();
            if (extra.Count > 0)
                CsVerdictDetail += $" 另有 {extra.Count} 种布置可调整弦高再核，例如 ({extra[0].N1},{extra[0].N2}) 配 {extra[0].Height:0.#} mm。";
        }
        if (MissingSectionDimensions() is string missing)
        {
            CsClarificationText = (CsHasClarification ? CsClarificationText + "\n" : "") + missing;
            CsVerdictDetail += " 仅作预览。" + (CsIsStreamlinedBox ? "风嘴高度暂按梁高的 80%。" :
                $"翼缘根、端厚暂取 {inp.WingRootThickMm:G}/{inp.WingTipThickMm:G} mm。") + missing;
            CsVerdictBgHex = "#FFFEF9C3";
            CsVerdictFgHex = "#FF854D0E";
        }
        UpdateFaultLayerBadge();
        if (MissingSectionDimensions() is not null)
        {
            CsFaultLayerBadge = "缺少尺寸 · 仅预览";
            CsFaultLayerBgHex = "#FFFEF3C7";
            CsFaultLayerFgHex = "#FF92400E";
        }
        OnPropertyChanged(nameof(CrossSectionShortBadge));
        OnPropertyChanged(nameof(CsSectionSpecLine));
        UpdateUnifiedEngineeringStatus();
    }

    private string PortalReferenceNotice() =>
        CsSelectedN1 == 4 && CsSelectedN2 == 5 && CsChordB == 80m && CsChordH == 100m &&
        CsChordT == 6m && CsWebT == 6m && CsCol70T == 6m &&
        (_csRailMode == "free" || BuildBridgeInputFromFields().RailGaugeMm == 4200)
            ? " 同规格 4200 mm 参考副本中，固定门架 7 号型钢与 34 号方管有 4 对干涉。请复核本次装配。"
            : string.Empty;

    private void UpdateFaultLayerBadge()
    {
        if (_lastCrossSectionSolve is null) return;
        var layer = CrossSectionEnvelopeService.AttributeFaultLayer(
            _lastCrossSectionSolve, _lastSelectedCandidate, _lastCrossSectionApdl?.OverallPass);
        (CsFaultLayerBadge, CsFaultLayerBgHex, CsFaultLayerFgHex) = layer switch
        {
            CrossLayerFaultTarget.RequirementLayer => ("约束来源：需求与判据", "#FFFEF3C7", "#FF92400E"),
            CrossLayerFaultTarget.LayoutLayer => ("约束来源：总体布置 (N1/N2)", "#FFFEE2E2", "#FFB91C1C"),
            CrossLayerFaultTarget.MemberSectionLayer => ("约束来源：构件截面", "#FFDBEAFE", "#FF1D4ED8"),
            _ => _lastCrossSectionApdl?.OverallPass == true
                ? ("几何与力学初筛通过 · 逐区踩踏待核", "#FFDCFCE7", "#FF15803D")
                : ("二维几何初筛通过 · 待 APDL 复核", "#FFE0F2FE", "#FF0369A1")
        };
    }

    private void RefreshCrossSectionCanvas(IReadOnlyList<Point2D> bridgeHalf, CrossSectionCandidateResult? cand)
    {
        VehiclePreviewGeometry BuildPreview(CrossSectionCandidateResult candidate)
        {
            var delta = CrossSectionEnvelopeService.FixedInnerDeltaMm(candidate.N1, "fixed", candidate.RailGaugeMm);
            var basis = CrossSectionEnvelopeService.BuildCarHalfGeometry(candidate.N1, candidate.N2, (double)CsChordH, delta);
            return VehiclePreviewGeometryBuilder.Build(basis, bridgeHalf, CsArmAngleDeg, CsIsCustomAngleMode, CsBraceTopology, candidate);
        }

        var preview = cand is not null && bridgeHalf.Count > 0 ? BuildPreview(cand) : null;
        CsPreviewGeometry = preview;
        foreach (var row in CrossSectionCandidates)
            row.ShowConcept(preview?.IsSchematic != true ? null : ReferenceEquals(row.Candidate, cand) ? preview : BuildPreview(row.Candidate));
        NotifyVehiclePreview();
        if (bridgeHalf.Count == 0)
        {
            CsBridgePolyPoints = [];
            CsCarOuterPoints = [];
            CsCarTrussFillGeometry = Geometry.Empty;
            CsCarTrussWebGeometry = Geometry.Empty;
            CsCarGuardrailGeometry = Geometry.Empty;
            CsCarInnerPoints = [];
            CsPortalGeometry = Geometry.Empty;
            CsPortalBaseGeometry = Geometry.Empty;
            CsRailGeometry = Geometry.Empty;
            CsWalkwayGeometry = Geometry.Empty;
            CsPlatformGeometry = Geometry.Empty;
            CsEntryPlateGeometry = Geometry.Empty;
            CsEntryCableGeometry = Geometry.Empty;
            CsAccessGapGeometry = Geometry.Empty;
            CsAccessGapLabel = string.Empty;
            CsHasAccessGapWarning = false;
            CsHasConflictMarker = false;
            CsCanvasCaption = "暂无断面预览";
            return;
        }

        var fullBridge = preview?.FullBridge ?? VehiclePreviewGeometryBuilder.MirrorFull(bridgeHalf);
        var fullCarOuter = preview?.FullOuter ?? [];
        var fullCarInner = preview?.FullInner ?? [];

        // Compute uniform isotropic bounding box (keeps true 32-deg aspect ratio)
        var allPts = fullBridge.Concat(fullCarOuter).Concat(fullCarInner).ToList();
        var maxAbsS = Math.Max(9000.0, allPts.Max(p => Math.Abs(p.S)) + 300.0);
        var minY = Math.Min(-850.0, allPts.Min(p => p.Y) - 180.0);
        var maxY = Math.Max(8300.0, allPts.Max(p => p.Y) + 320.0);

        const double pad = 10.0;
        var scaleX = (CsCanvasWidth - 2.0 * pad) / (2.0 * maxAbsS);
        var scaleY = (CsCanvasHeight - 2.0 * pad) / Math.Max(1000.0, maxY - minY);
        var scale = Math.Min(scaleX, scaleY);
        var cx = CsCanvasWidth * 0.5;
        var cy = CsCanvasHeight - pad + minY * scale;

        System.Windows.Point Map(Point2D p) => new(cx + p.S * scale, cy - p.Y * scale);
        System.Windows.Point MapSY(double s, double y) => new(cx + s * scale, cy - y * scale);
        static StreamGeometry BuildGeometry(Action<StreamGeometryContext> draw)
        {
            var sg = new StreamGeometry();
            using (var ctx = sg.Open()) draw(ctx);
            sg.Freeze();
            return sg;
        }

        CsBridgePolyPoints = new PointCollection(fullBridge.Select(Map));
        CsCarOuterPoints = new PointCollection(fullCarOuter.Select(Map));
        CsCarInnerPoints = new PointCollection(fullCarInner.Select(Map));

        if (preview is not null)
        {
            var geom = preview.Car;
            var inner = geom.InnerSteelPolyline;
            var towInS = inner[4].S;
            var towOutS = geom.OuterSteelPolyline[4].S;
            var platY = geom.FixedPlatformYMm;
            var towYHi = inner[5].Y;
            var trussOutline = preview.TrussOutline;
            CsCarTrussFillGeometry = BuildGeometry(ctx =>
            {
                ctx.BeginFigure(Map(trussOutline[0]), isFilled: true, isClosed: true);
                for (var i = 1; i < trussOutline.Count; i++) ctx.LineTo(Map(trussOutline[i]), true, false);
            });

            // 2. Truss web members (midspan bays + exact N2 inclined-arm bays + lower tower bracings)
            CsCarTrussWebGeometry = BuildGeometry(ctx =>
            {
                foreach (var member in preview.EnvelopeMembers)
                {
                    ctx.BeginFigure(Map(member.A), false, false);
                    ctx.LineTo(Map(member.B), true, false);
                }
            });

            // 3. Upper end-tower safety guardrail (1351 mm above 16# fixed platform, distinct thin frame)
            CsCarGuardrailGeometry = BuildGeometry(ctx =>
            {
                void Seg(double s1, double y1, double s2, double y2)
                {
                    ctx.BeginFigure(MapSY(s1, y1), false, false);
                    ctx.LineTo(MapSY(s2, y2), true, false);
                }
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    var sIn = sign * towInS;
                    var sOut = sign * towOutS;
                    Seg(sIn, platY, sIn, towYHi);
                    Seg(sOut, platY, sOut, towYHi);
                    Seg(sIn, towYHi, sOut, towYHi);
                    Seg(sIn, platY + (towYHi - platY) * 0.5, sOut, platY + (towYHi - platY) * 0.5);
                }
            });

            // 4. Complete internal walkway path: midspan walkway + parallel arm stairs + end-tower vertical ladder
            CsWalkwayGeometry = BuildGeometry(ctx =>
            {
                void Seg(Point2D a, Point2D b) { ctx.BeginFigure(Map(a), false, false); ctx.LineTo(Map(b), true, false); }
                var walkEnd = geom.StandingSegments[0].B.S;
                Seg(new(-walkEnd, 0.0), new(walkEnd, 0.0));
                var (stA, stB) = geom.StandingSegments[1];
                var (ladA, ladB) = geom.StandingSegments[3];
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    Seg(new(sign * stA.S, stA.Y), new(sign * stB.S, stB.Y));
                    Seg(new(sign * ladA.S, ladA.Y), new(sign * ladB.S, ladB.Y));
                }
            });

            // 5. True rectangular H150 portal frame (-683..1408) + H150 base cradle (-683..-533) + trolley & 28b rail hanger
            var soffitY = bridgeHalf[0].Y;
            var railTopY = soffitY - CrossSectionEnvelopeService.OemRailHangerOffsetMm;
            var railBotY = railTopY - CrossSectionEnvelopeService.OemRail28bHeightMm;
            var pw = CrossSectionEnvelopeService.PortalHalfWidthSMm; // 400 mm -> 800 mm transverse width (Stage 1 B06)
            var baseTopY = geom.PortalBaseYMm + 150.0;               // H150x150 bottom crossbeam cradling truss bottom (-518)
            var rs = geom.RailSMm;

            CsPortalBaseGeometry = BuildGeometry(ctx =>
            {
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    var x0 = sign * rs;
                    ctx.BeginFigure(MapSY(x0 - pw, geom.PortalBaseYMm), isFilled: true, isClosed: true);
                    ctx.LineTo(MapSY(x0 + pw, geom.PortalBaseYMm), true, false);
                    ctx.LineTo(MapSY(x0 + pw, baseTopY), true, false);
                    ctx.LineTo(MapSY(x0 - pw, baseTopY), true, false);
                }
            });

            CsPortalGeometry = BuildGeometry(ctx =>
            {
                void Seg(double s1, double y1, double s2, double y2)
                {
                    ctx.BeginFigure(MapSY(s1, y1), false, false);
                    ctx.LineTo(MapSY(s2, y2), true, false);
                }
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    var x0 = sign * rs;
                    // Rectangular H150 upright portal frame up to suspension lug top (no pointy triangle)
                    ctx.BeginFigure(MapSY(x0 - pw, baseTopY), isFilled: true, isClosed: true);
                    ctx.LineTo(MapSY(x0 + pw, baseTopY), true, false);
                    ctx.LineTo(MapSY(x0 + pw, geom.PortalLugTopYMm), true, false);
                    ctx.LineTo(MapSY(x0 - pw, geom.PortalLugTopYMm), true, false);

                    // Wheel trolley / clevis connector between lug pin (1343) and 28b rail lower flange
                    var trolleyTopY = Math.Max(railBotY, geom.PortalHoleYMm + 40.0);
                    Seg(x0 - 110.0, geom.PortalHoleYMm, x0 - 110.0, trolleyTopY);
                    Seg(x0 + 110.0, geom.PortalHoleYMm, x0 + 110.0, trolleyTopY);
                    Seg(x0 - 170.0, geom.PortalHoleYMm, x0 + 170.0, geom.PortalHoleYMm);

                    // Bridge soffit hanger bracket suspending 28b rail 180 mm clear below soffit
                    Seg(x0, railTopY, x0, soffitY);
                    Seg(x0 - 140.0, soffitY, x0 + 140.0, soffitY);
                }
            });

            // 6. Distinct red 28b I-beam rail cross-section (280 mm tall, 180 mm below soffit)
            var railHalfFlange = Math.Max(155.0, 3.6 / scale);
            var railHalfWeb = Math.Max(50.0, 1.1 / scale);
            var railFlangeT = Math.Max(52.0, 1.3 / scale);
            CsRailGeometry = BuildGeometry(ctx =>
            {
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    var x0 = sign * rs;
                    Point2D[] iBeam =
                    [
                        new(x0 - railHalfFlange, railTopY),
                        new(x0 + railHalfFlange, railTopY),
                        new(x0 + railHalfFlange, railTopY - railFlangeT),
                        new(x0 + railHalfWeb,    railTopY - railFlangeT),
                        new(x0 + railHalfWeb,    railBotY + railFlangeT),
                        new(x0 + railHalfFlange, railBotY + railFlangeT),
                        new(x0 + railHalfFlange, railBotY),
                        new(x0 - railHalfFlange, railBotY),
                        new(x0 - railHalfFlange, railBotY + railFlangeT),
                        new(x0 - railHalfWeb,    railBotY + railFlangeT),
                        new(x0 - railHalfWeb,    railTopY - railFlangeT),
                        new(x0 - railHalfFlange, railTopY - railFlangeT)
                    ];
                    ctx.BeginFigure(Map(iBeam[0]), isFilled: true, isClosed: true);
                    for (var i = 1; i < iBeam.Length; i++) ctx.LineTo(Map(iBeam[i]), true, false);
                }
            });

            // 7. 16# fixed platform deck + 1.30 m inward folding entry plate + diagonal stay cable (matches OEM S01)
            CsPlatformGeometry = BuildGeometry(ctx =>
            {
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    ctx.BeginFigure(MapSY(sign * towInS, platY), false, false);
                    ctx.LineTo(MapSY(sign * towOutS, platY), true, false);
                }
            });
            CsEntryPlateGeometry = BuildGeometry(ctx =>
            {
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    ctx.BeginFigure(MapSY(sign * geom.EntryPlateInwardTipSMm, platY), false, false);
                    ctx.LineTo(MapSY(sign * towInS, platY), true, false);
                }
            });
            CsEntryCableGeometry = BuildGeometry(ctx =>
            {
                foreach (var sign in new[] { -1.0, 1.0 })
                {
                    ctx.BeginFigure(MapSY(sign * towInS, towYHi), false, false);
                    ctx.LineTo(MapSY(sign * geom.EntryPlateInwardTipSMm, platY), true, false);
                }
            });

            // 8. Explicit elevation-gap indicator when fixed platform differs from bridge deck by > 1000 mm
            var deckTopY = preview.DeckTopY;
            var deckOuterS = bridgeHalf.Max(p => p.S);
            var deltaY = preview.DeltaHMm;
            if (preview.IsCustomAngleMode || Math.Abs(deltaY) > CrossSectionEnvelopeService.AccessElevationAdvisoryMm)
            {
                var dimS = Math.Min(deckOuterS - 180.0, geom.EntryPlateInwardTipSMm + 220.0);
                CsAccessGapGeometry = BuildGeometry(ctx =>
                {
                    void Seg(double s1, double y1, double s2, double y2)
                    {
                        ctx.BeginFigure(MapSY(s1, y1), false, false);
                        ctx.LineTo(MapSY(s2, y2), true, false);
                    }
                    Seg(dimS, deckTopY, dimS, platY);
                    Seg(dimS - 180.0, deckTopY, dimS + 180.0, deckTopY);
                    Seg(dimS - 180.0, platY, dimS + 180.0, platY);
                });
                var midPt = MapSY(dimS - 260.0, 0.5 * (deckTopY + platY));
                CsAccessGapLabel = $"ΔH {deltaY / 1000.0:+0.00;-0.00;0.00}m";
                CsAccessGapLabelX = Math.Clamp(midPt.X - 66.0, 6.0, CsCanvasWidth - 82.0);
                CsAccessGapLabelY = Math.Clamp(midPt.Y - 8.0, 4.0, CsCanvasHeight - 18.0);
                CsHasAccessGapWarning = true;
            }
            else
            {
                CsAccessGapGeometry = Geometry.Empty;
                CsAccessGapLabel = string.Empty;
                CsHasAccessGapWarning = false;
            }
        }
        else
        {
            CsCarTrussFillGeometry = Geometry.Empty;
            CsCarTrussWebGeometry = Geometry.Empty;
            CsCarGuardrailGeometry = Geometry.Empty;
            CsPortalGeometry = Geometry.Empty;
            CsPortalBaseGeometry = Geometry.Empty;
            CsRailGeometry = Geometry.Empty;
            CsWalkwayGeometry = Geometry.Empty;
            CsPlatformGeometry = Geometry.Empty;
            CsEntryPlateGeometry = Geometry.Empty;
            CsEntryCableGeometry = Geometry.Empty;
            CsAccessGapGeometry = Geometry.Empty;
            CsAccessGapLabel = string.Empty;
            CsHasAccessGapWarning = false;
        }

        var conflictPt = preview is { IsCustomAngleMode: true }
            ? preview.Interferes ? preview.Clearance.CarPoint : null
            : cand?.Violations.FirstOrDefault(v => v.ConflictPointMm is not null)?.ConflictPointMm;
        var configLabel = cand is null ? string.Empty : $"中跨{cand.N1}节·斜臂{cand.N2}节";
        if (conflictPt is not null)
        {
            var mp = Map(conflictPt);
            CsConflictX = mp.X - 5.0;
            CsConflictY = mp.Y - 5.0;
            CsHasConflictMarker = true;
            CsCanvasCaption = preview is { Interferes: true }
                ? $"全宽 {preview.Car.TrueWidthMm / 1000:0.00} m · 红点为最大干涉 {Math.Abs(preview.Clearance.SignedMm):0.0} mm · 请调小倾角或增节数"
                : $"预览 {configLabel} · 红点为最险冲突 ({conflictPt.S / 1000.0:0.0}m, {conflictPt.Y / 1000.0:0.0}m)";
        }
        else
        {
            CsHasConflictMarker = false;
            CsCanvasCaption = preview is not null
                ? $"全宽 {preview.Car.TrueWidthMm / 1000:0.00} m · {(preview.IsSchematic ? "示意" : "")}净距 {preview.Clearance.SignedMm:+0.0;-0.0;0.0} mm · 平台-桥面 {preview.DeltaHMm:+0;-0;0} mm" : cand is not null
                ? $"预览 {configLabel} · 全宽 {cand.TrueWidthMm / 1000.0:0.00}m · 净距 +{cand.MinClearanceMm:0}mm · 平台-桥面 {cand.PlatformMinusDeckYMm:+0;-0;0}mm"
                : "2D 对称全断面实时包络图";
        }
    }

    private async Task ParseCrossSectionNlAsync(bool updateCurrent, ActiveConversationTask? chat = null)
    {
        if (IsCrossSectionBusy || string.IsNullOrWhiteSpace(CsPromptText)) return;
        IsCrossSectionBusy = true;
        try
        {
            CsRepairStatusText = "正在核对桥梁尺寸、载重与检修条件…";
            var taskText = CsPromptText;
            var taskProject = ActiveProject;
            if (updateCurrent && _csDecisionMemory.LastText is not null && _csDecisionMemory.Project != taskProject?.Id)
            {
                CsRepairStatusText = "已切换项目，请先在新项目中重新解析初始需求。";
                return;
            }
            var outcome = await CrossSectionClosedLoopBridgeService.ParseNaturalLanguageAsync(
                _llmService, taskText, chat?.Cancellation.Token ?? default,
                current: updateCurrent ? BuildBridgeInputFromFields() : null);
            if (chat is not null && (!IsTaskActiveOnUi(chat) || chat.Cancellation.IsCancellationRequested)) return;
            if (!ReferenceEquals(taskProject, ActiveProject) || taskText != CsPromptText)
            {
                CsRepairStatusText = "项目或原文已变化，请重新解析。";
                return;
            }
            ClearAdaptiveVerdict();
            _csLastParsedText = taskText;
            if (!updateCurrent) _csDecisionMemory = new DesignRequirementMemory();
            else _csDecisionMemory.UseCurrentThresholds(ReadDimension(CsMinGapText) ?? 0, ReadDimension(CsMaxReachText) ?? 0);
            if (!updateCurrent || outcome.SoftMassCapKg.HasValue || outcome.MassCapMode != MassCapMode.None)
            {
                _csSoftMassCapKg = outcome.SoftMassCapKg;
                _csSoftMassWaivable = outcome.SoftMassWaivable;
                _csMassCapMode = outcome.MassCapMode;
                _csMassCapScope = outcome.MassCapScope;
            }
            if (!updateCurrent || outcome.RequiresLocalZoneCheck)
                _csRequiresLocalZoneCheck = outcome.RequiresLocalZoneCheck;
            var parsedLocks = outcome.DesignLocks ?? outcome.HardLocks;
            if (System.Text.RegularExpressions.Regex.IsMatch(taskText, @"(?:^|[，。；\s])(?:先)?(?:不设限重|取消限重|取消质量上限)(?:$|[，。；\s])"))
            {
                _csSoftMassCapKg = null;
                _csSoftMassWaivable = false;
                _csMassCapMode = MassCapMode.None;
                _csMassCapScope = null;
            }
            else if (_csSoftMassCapKg.HasValue && System.Text.RegularExpressions.Regex.IsMatch(taskText,
                     @"计算结构质量|只算计算结构|悬挂结构质量") &&
                     !System.Text.RegularExpressions.Regex.IsMatch(taskText, @"还是|没说|不清楚|待定|整车|整机"))
            {
                _csMassCapScope = "suspended_model";
            }
            _csHardLocks = _csDecisionMemory.Merge(taskProject?.Id, taskText,
                (updateCurrent ? _csHardLocks.Concat(parsedLocks) : parsedLocks)
                    .Where(k => (k != "hard_mass_cap" || _csMassCapMode == MassCapMode.Hard) &&
                                (k != "rail_gauge" || outcome.ParsedInput.RailMode != "free")),
                CsSelectedN1, CsSelectedN2, taskProject?.FiveDomainState?.EffectivePlateMaterialCode);
            _lastCrossSectionApdl = null;
            _lastCrossSectionCad = null;
            CsApdlStatusText = "需求已更新，待按当前条件重新核验。";
            CsCadStatusText = "当前条件的装配状态待复核。";
            MergeSectionFieldStates(outcome, taskText, updateCurrent);
            if (chat is not null)
                outcome = PrepareSectionTurn(outcome, taskText, updateCurrent);
            // Audit the original text for explicit units. Never silently adopt predicted flange dimensions.
            var flange = CrossSectionClosedLoopBridgeService.ReadWingThickness(taskText);
            var prevRoot = updateCurrent && CsUsesWings ? CsWingRootText : "";
            var prevTip = updateCurrent && CsUsesWings ? CsWingTipText : "";
            ApplyBridgeInputToFields(outcome.ParsedInput with {
                MinClearanceMm = _csDecisionMemory.Clearance,
                MaxReachMm = _csDecisionMemory.Reach
            });
            if (CsUsesWings)
            {
                CsWingRootText = flange.Root?.ToString("R", CultureInfo.InvariantCulture) ?? prevRoot;
                CsWingTipText = flange.Tip?.ToString("R", CultureInfo.InvariantCulture) ?? prevTip;
            }
            _csLockedSpec = _csHardLocks.Contains("chord_section")
                ? (updateCurrent ? _csLockedSpec : null) ?? SectionLockKey() : null;
            NotifyCrossSectionProvenanceChanged();
            SolveCrossSectionCore();
            SelectLockedSectionCandidate();

            var srcTag = outcome.UsedLiveLlm ? "实机大模型" : "离线确定性规则回退";
            var locks = outcome.HardLocks.Count > 0 ? string.Join(", ", outcome.HardLocks) : "无";
            var prefs = outcome.SoftPreferences.Count > 0 ? string.Join(", ", outcome.SoftPreferences) : "无";
            CsRepairStatusText = chat is null
                ? $"[{srcTag}] 硬约束=[{locks}] · 软偏好=[{prefs}] · {outcome.Note}"
                : (outcome.UsedLiveLlm ? "大模型提取" : "本地解析") + " · " +
                    (CsNeedsProfile || CsMissingFieldKeys.Count > 0 ? CsReviewHint :
                    $"初筛 {_lastCrossSectionSolve?.EvaluatedTotal} 组，{_lastCrossSectionSolve?.FeasibleCount} 组满足几何条件。");
            if (outcome.ClarificationQuestions.Count > 0 && !CsHasClarification)
            {
                CsClarificationText = "追问建议：\n• " + string.Join("\n• ", outcome.ClarificationQuestions);
            }
            if (chat is not null)
            {
                ApplySectionLayoutIntent(taskText);
                await ReplyToSectionTurnAsync(chat, taskText, outcome);
            }
            AppendLog($"跨断面需求解析完成 ({srcTag})：状态={_lastCrossSectionSolve?.Status}", source: "CrossSection");
        }
        finally
        {
            IsCrossSectionBusy = false;
        }
    }

    private void SelectLockedSectionCandidate()
    {
        if (!_csDecisionMemory.LockedN1.HasValue && !_csDecisionMemory.LockedN2.HasValue) return;
        var locked = _lastCrossSectionSolve?.Candidates.FirstOrDefault(row => row.IsFeasible &&
            (!_csDecisionMemory.LockedN1.HasValue || row.N1 == _csDecisionMemory.LockedN1) &&
            (!_csDecisionMemory.LockedN2.HasValue || row.N2 == _csDecisionMemory.LockedN2));
        if (locked is not null) SelectSectionPair(locked.N1, locked.N2);
    }

    private bool TryGetCurrentFeasibleDesign(out BridgeCrossSectionInput input)
    {
        input = BuildBridgeInputFromFields();
        if (CsEstimatedReference)
        {
            CsClarificationText = CsEstimatedWarning;
            return false;
        }
        if (DesignScopeIssue(false) is string blocked)
        {
            CsClarificationText = blocked;
            return false;
        }
        var result = CrossSectionEnvelopeService.Solve(input, (double)CsChordH);
        if (result.Candidates.FirstOrDefault(c => c.IsFeasible && c.N1 == CsSelectedN1 && c.N2 == CsSelectedN2) is { } exact)
        {
            _lastSelectedCandidate = exact;
            _lastCrossSectionSolve = result;
            return true;
        }

        SolveCrossSectionCore();
        return false;
    }

    public CrossSectionLayout CsFrozenLayout => new(
        CsIsCustomAngleMode ? CsArmAngleDeg : CrossSectionLayout.MeasuredAngle, CsBraceTopology, CsIsCustomAngleMode);

    private string FreezeCurrentDesign(BridgeCrossSectionInput input) =>
        CrossSectionClosedLoopBridgeService.FreezeDesign(input, CsSelectedN1, CsSelectedN2,
            CsChordB, CsChordH, CsChordT, CsWebT, CsCol70T, SectionMaterials(), CsFrozenLayout);

    private async Task RunCrossSectionApdlAsync()
    {
        if (IsCrossSectionBusy) return;
        if (CsRoutesToL4 && !CsFrozenLayout.CustomAngleMode)
        {
            await OpenL4FromCanvasAsync(calculate: true);
            return;
        }
        var owner = CurrentConversationTaskKey;
        bool diagnosed = false;
        IsCrossSectionBusy = true;
        try
        {
            if (!TryGetCurrentFeasibleDesign(out var input))
            {
                CsApdlStatusText = CsHasClarification ? CsClarificationText : "请先选择当前条件下通过几何校核的方案。";
                return;
            }
            var layout = CsFrozenLayout;
            var snapshot = JsonSerializer.Serialize(AdaptiveRequest());
            var frozenRequest = CurrentGateRequest();
            var project = ActiveProject;
            var liveKn = input.RatedLoadKn!.Value;
            CsApdlStatusText = $"正在启动 ANSYS 18.0 实算 ({CsSelectedN1},{CsSelectedN2}) {CsChordB:0}×{CsChordH:0}×{CsChordT:0} @ {liveKn:0.##} kN ...";
            var res = SectionApdlRunner is { } evaluator ? await evaluator(frozenRequest) :
                await CrossSectionClosedLoopBridgeService.RunParametricApdlAsync(
                CsSelectedN1, CsSelectedN2,
                CsChordB, CsChordH, CsChordT,
                CsChordB, CsChordH, CsChordT,
                CsWebT, CsCol70T, liveKn, runModal: true,
                onProgress: msg => CsApdlStatusText = msg, designFile: FreezeCurrentDesign(input),
                footprint: _csRequiresLocalZoneCheck, layout: layout);
            if (layout != CsFrozenLayout || !ReferenceEquals(project, ActiveProject) ||
                snapshot != JsonSerializer.Serialize(AdaptiveRequest()) || DesignScopeIssue(false) is not null ||
                !frozenRequest.AsSpan().SequenceEqual(CurrentGateRequest()))
            {
                CsApdlStatusText = "计算过程中输入已变化，结果只保存在原任务中。";
                return;
            }
            _lastCrossSectionApdl = res;
            if (!res.Succeeded)
            {
                CsApdlStatusText = $"ANSYS 实算失败：{res.ErrorMessage}";
            }
            else if (layout.CustomAngleMode)
            {
                CsApdlStatusText = $"APDL_CONCEPT · 静力包络已计算，{layout.ArmAngleDeg:0.###}° / {layout.BraceTopology}。" +
                    $"LC2 应力 {res.Lc2SmainMpa:0.0} MPa，LC5 悬臂 {res.Lc5UyTipMm:0.0} mm。模态、疲劳和独立踩踏未核，不作整车验收。";
            }
            else
            {
                var verdict = res.OverallPass ? (_csRequiresLocalZoneCheck ? "初筛与三处局部研究工况通过" : "初筛通过，逐区踩踏待核") : "初筛未通过（请查看超限项及缺项）";
                CsApdlStatusText =
                    $"[ANSYS 18.0 {verdict}] {res.AnsysErrors}Err/{res.AnsysWarnings}Warn · 平衡误差 {res.MaxEqErrPct:0.000}% | " +
                    $"悬挂结构质量 {res.MassTotKg:0.0} kg | LC2 响应 {res.Lc2UyTipMm:0.00} mm | LC5 悬臂 {res.Lc5UyTipMm:0.00}/{res.LimCantMm:0.00} mm | " +
                    $"主应力 {res.Lc2SmainMpa:0.0}/{res.SAllowLc2Mpa:0.0} MPa | F1={res.FMode1Hz:0.00}Hz · nf_K4={res.NfK4:0.00}";
            }
            UpdateFaultLayerBadge();
            UpdateUnifiedEngineeringStatus();
            SyncCrossSectionSnapshotToActiveProject();
            AppendLog($"跨断面 APDL 复核：({CsSelectedN1},{CsSelectedN2}) -> {CsApdlStatusText}", source: "CrossSection");
            if (res.Succeeded && !res.OverallPass && (!layout.CustomAngleMode || res.Violations.Count > 0))
            {
                await DiagnoseSectionAsync(res, SectionSnapshot());
                diagnosed = true;
            }
        }
        finally
        {
            IsCrossSectionBusy = false;
            if (!diagnosed && owner == CurrentConversationTaskKey) AppendCrossSectionActionConclusion("ANSYS 复核结论", CsApdlStatusText);
        }
    }

    private async Task RunCrossLayerRepairAsync()
    {
        if (IsCrossSectionBusy) return;
        if (CsRoutesToL4 && !CsFrozenLayout.CustomAngleMode)
        {
            await OpenL4FromCanvasAsync();
            return;
        }
        if (CsEstimatedReference)
        {
            CsRepairStatusText = CsEstimatedWarning;
            PostSectionMessage(CsEstimatedWarning);
            return;
        }
        if (CsFrozenLayout.CustomAngleMode)
        {
            CsRepairStatusText = "概念静力方案仅支持受控静力包络。母型联合修正会改变当前拓扑或倾角，已停止。";
            AppendCrossSectionActionConclusion("跨层归因与修正结论", CsRepairStatusText);
            return;
        }
        if (DesignScopeIssue(true) is string issue)
        {
            CsRepairStatusText = issue;
            AppendCrossSectionActionConclusion("跨层归因与修正结论", issue);
            return;
        }
        if (_lastCrossSectionSolve is null) SolveCrossSectionCore();
        if (_lastSelectedCandidate is null)
        {
            CsRepairStatusText = "当前缺少基准候选方案，请先完善输入或点击「执行断面选型」。";
            AppendCrossSectionActionConclusion("跨层归因与修正结论", CsRepairStatusText);
            return;
        }
        var owner = CurrentConversationTaskKey;
        bool proposalPosted = false;
        _pendingRelaxation = _pendingConcept = null;
        _diagnosticAction = null;
        IsCrossSectionBusy = true;
        try
        {
            CsRepairStatusText = "正在分析断面约束与结构参数调整方案…";
            var bridge = BuildBridgeInputFromFields();
            if (_csDecisionMemory.LastText is not null &&
                (_csDecisionMemory.Project != ActiveProject?.Id || _csDecisionMemory.LastText != CsPromptText))
            {
                CsRepairStatusText = "项目或需求原文已改变，请在主对话中补充或重新说明需求。";
                return;
            }
            if (_csDecisionMemory.PendingPortal || _csDecisionMemory.ConfirmLanding)
            {
                CsClarificationText = _csDecisionMemory.PendingPortal
                    ? "请明确固定侧最小安装余量及单位。"
                    : "实际登临须另核驻车落点、开度与支承记录。仅凭断面不能确认。";
                CsRepairStatusText = CsClarificationText;
                return;
            }
            if (_csDecisionMemory.LockedN1 is int m1 && m1 != CsSelectedN1 ||
                _csDecisionMemory.LockedN2 is int m2 && m2 != CsSelectedN2 ||
                _csDecisionMemory.OriginalPlateRequired && string.IsNullOrWhiteSpace(_csDecisionMemory.InitialPlate))
            {
                CsRepairStatusText = "当前基准与已锁定的节数或最初板材不符，请恢复原基准或明确更新锁定条件。";
                return;
            }
            if (_llmService.IsLiveLlmAvailable || SectionSearchRunner is not null)
            {
                var searchProject = ActiveProject;
                var snapshot = SectionSnapshot();
                using var design = JsonDocument.Parse(CurrentGateRequest());
                var lighten = _repairGoalText.Contains("最轻") || _repairGoalText.Contains("减重");
                var reason = _lastCrossSectionApdl is { Succeeded: true } failure
                    ? "\n最近同构型实算 " + JsonSerializer.Serialize(SectionDesignAdvisorService.Observations(failure)) : "";
                var massModeName = _csMassCapMode switch
                {
                    MassCapMode.Hard => "hard",
                    MassCapMode.SoftWaivable => "soft_waivable",
                    MassCapMode.PendingClarification => "pending",
                    _ => "none"
                };
                var searchRequest = new { design = design.RootElement.Clone(),
                          customer_text = CsPromptText + "\n" + _repairGoalText + reason,
                          goal = lighten ? "lighten" : "repair", evaluation_budget = SectionEvaluationBudget,
                          require_cad_copy = _csAdaptiveSelection && CsAdaptiveState == "MODEL_CANDIDATE",
                          mass_cap = _csSoftMassCapKg, mass_waivable = _csSoftMassWaivable,
                          mass_cap_mode = massModeName, mass_cap_scope = _csMassCapScope,
                          hard_locks = _csHardLocks, require_local_check = true,
                          memory_scope = string.IsNullOrWhiteSpace(searchProject?.Id) ? _csSessionId : "project-" + searchProject.Id,
                          allowed_plate_materials = _csDecisionMemory.PermittedPlates,
                          locked_original_plate = _csDecisionMemory.OriginalPlateRequired ? _csDecisionMemory.InitialPlate : null,
                          fixed_min_mm = _csDecisionMemory.PortalMinimum, objective = _csDecisionMemory.Objective,
                          landing_required = _csDecisionMemory.ConfirmLanding };
                using var search = SectionSearchRunner is { } runner ? await runner(searchRequest) :
                    await CrossSectionSharedController.RunAsync("search", searchRequest, _llmService, msg =>
                    {
                        if (owner == CurrentConversationTaskKey) CsRepairStatusText = msg;
                    });
                if (!ReferenceEquals(searchProject, ActiveProject) || snapshot != SectionSnapshot())
                {
                    CsRepairStatusText = "项目、输入或锁定条件已经改变，未采用本轮结果。";
                    return;
                }
                var root = search.RootElement;
                int recalled = root.TryGetProperty("design_memory", out var memory) &&
                    memory.TryGetProperty("restored", out var restored) ? restored.GetInt32() : 0;
                AppendLog($"重审历史候选 {recalled} 个，决策 {Note(root, "model_calls")} 次，候选评价 {Note(root, "candidate_evaluations")} 次。", source: "CrossSection");
                var outcomeState = Note(root, "outcome_state");
                var trace = SectionTraceText(root);
                if (trace.Length > 0) AppendLog(trace, source: "CrossSection");
                proposalPosted = PublishSectionTrace(root, outcomeState);
                if (proposalPosted) return;
                if (string.Equals(outcomeState, "CLARIFICATION_REQUIRED", StringComparison.Ordinal))
                {
                    var q = root.TryGetProperty("clarification_prompt", out var qp) ? qp.GetString() : "质量口径或约束权限待确认，请先澄清。";
                    CsClarificationText = "控制器要求澄清：\n• " + q;
                    CsRepairStatusText = "联合搜索已暂停，需确认以下条件。" + q;
                    return;
                }
                if (outcomeState != "ACCEPTED_VERIFIED" || !root.TryGetProperty("best", out var best) ||
                    best.ValueKind != System.Text.Json.JsonValueKind.Object ||
                    best.GetProperty("candidate_id").GetInt32() != root.GetProperty("accepted_candidate_id").GetInt32())
                {
                    CsRepairStatusText = outcomeState switch
                    {
                        "EXHAUSTED_FINITE_CATALOGUE" => "当前锁定条件下已测完允许的组合，未找到合格方案。",
                        "NO_GEOMETRY_WITHIN_LOCKS" or "GEOMETRY_INFEASIBLE_WITHIN_SCOPE" => "当前断面与锁定条件下没有可用布置。",
                        "MAPPING_REVIEW_REQUIRED" => "候选模型的几何或支承映射待复核，已暂停实算。",
                        "MECHANICS_FAILED" => "已验算候选未通过指定力学判据。",
                        "BUDGET_EXHAUSTED" => "预算已用完，仍有候选待核。",
                        "VERIFIED_PENDING_REVIEW" => "本次约定检查通过，待工程复核。",
                        "INPUT_INCOMPLETE" => "请先补全或核对设计输入。",
                        "EVIDENCE_INCOMPLETE" => "实算证据不全，已暂停采用。",
                        "FOUND_FEASIBLE_NOT_ACCEPTED" => "存在合格候选，但模型未完成接收。保留原方案。",
                        _ => "搜索已停止，未确认可用方案。详见本轮决策记录。"
                    };
                    return;
                }
                var contract = root.GetProperty("frozen_design");
                var content = await ReadFrozenSelectionAsync(contract);
                using var selected = JsonDocument.Parse(content);
                var values = selected.RootElement;
                if (!ReferenceEquals(searchProject, ActiveProject) || snapshot != SectionSnapshot() ||
                    !MatchesSelection(values, best) || Note(root, "accepted_by_model") != Note(best, "spec_id"))
                    throw new InvalidDataException("候选、当前断面或硬锁与待复核构型不匹配。");
                var selectedN1 = values.GetProperty("n1").GetInt32();
                var selectedN2 = values.GetProperty("n2").GetInt32();
                var chord = values.GetProperty("chord_mm").EnumerateArray().Select(x => x.GetDecimal()).ToArray();
                var web = values.GetProperty("web_mm").GetDecimal();
                var col = values.GetProperty("col70_mm").GetDecimal();
                if (SectionSearchRunner is not null && SectionApdlRunner is null)
                    throw new InvalidDataException("离线控制器不得触发真实复核。");
                var verified = SectionApdlRunner is { } check ? await check(content) :
                    await CrossSectionClosedLoopBridgeService.RunParametricApdlAsync(
                    selectedN1, selectedN2, chord[0], chord[1], chord[2], chord[0], chord[1], chord[2],
                    web, col, bridge.RatedLoadKn!.Value, runModal: true,
                    designFile: contract.GetProperty("design_json_path").GetString(), footprint: true);
                if (!verified.Succeeded || !verified.OverallPass || verified.N1 != selectedN1 || verified.N2 != selectedN2)
                    throw new System.IO.IOException("当前方案的实测截面复核未通过：" + verified.ErrorMessage);
                var finalGeometry = CrossSectionEnvelopeService.EvaluateSingleCandidate(bridge, selectedN1, selectedN2, (double)chord[1]);
                if (!finalGeometry.IsFeasible || !double.IsFinite(verified.MassTotKg) || verified.MassTotKg <= 0 ||
                    _csMassCapMode == MassCapMode.Hard && _csSoftMassCapKg is double limit && verified.MassTotKg > limit ||
                    Math.Abs(verified.MassTotKg - best.GetProperty("mass_kg").GetDouble()) > 0.01)
                    throw new System.IO.IOException("最终几何或质量与控制器要求不符，保留原方案。");
                if (!ReferenceEquals(searchProject, ActiveProject) || snapshot != SectionSnapshot())
                    throw new System.IO.IOException("搜索中途项目或输入已变更，不采用旧评价。");
                if (selected.RootElement.TryGetProperty("material_profile", out var profile))
                {
                    var state = SectionMaterials();
                    if (!string.Equals(state.EffectivePlateMaterialCode, profile.GetProperty("plate").GetString(), StringComparison.OrdinalIgnoreCase))
                    {
                        var code = profile.GetProperty("plate").GetString();
                        if (!VehicleMaterialCatalogService.TryGetMaterial(code, out var card) || card is null ||
                            !card.AllowedZones.Contains("WalkwayPlate") ||
                            _csHardLocks.Contains("plate_material", StringComparer.OrdinalIgnoreCase) &&
                            !(_csDecisionMemory.OriginalPlateRequired && string.Equals(_csDecisionMemory.InitialPlate, code, StringComparison.OrdinalIgnoreCase)))
                            throw new System.IO.IOException("板材与当前材料目录或锁定条件不符，不采用新方案。");
                        state.PlateMaterialCode = card.Code;
                        state.PlateMatRatio = card.DensityRatioVsSteel;
                    }
                    var sizes = profile.GetProperty("plate_mm");
                    state.PlateMidT = sizes[0].GetDecimal();
                    state.PlateIncT = sizes[1].GetDecimal();
                    state.PlateKickT = sizes[2].GetDecimal();
                    state.CrossSectionPlatformT = profile.TryGetProperty("p16_mm", out var pt) ? pt.GetDecimal() : null;
                    _sectionPlateDraft = (state.EffectivePlateMaterialCode, state.PlateMatRatio, state.CrossSectionPlatformT);
                    _sectionPlateOverride = (state.PlateMidT, state.PlateIncT, state.EffectivePlateKickT);
                    SelectedPlateMaterialCode = state.EffectivePlateMaterialCode;
                    OnPropertyChanged(nameof(CsWalkwayThickness));
                }
                ApplyCleanGateReadback(null);
                ForgetSectionActions();
                _lastCrossSectionCad = null;
                _csRequiresLocalZoneCheck = true;
                CsCadStatusText = "联合搜索结果尚未完成三维装配核验";
                CsSelectedN1 = selectedN1;
                CsSelectedN2 = selectedN2;
                CsChordB = chord[0]; CsChordH = chord[1]; CsChordT = chord[2];
                CsWebT = web; CsCol70T = col;
                _lastCrossSectionApdl = verified;
                CsApdlStatusText = $"[实测截面复核通过] LC5 悬臂静挠度 {verified.Lc5UyTipMm:0.000}/{verified.LimCantMm:0.000} mm，" +
                    $"质量 {verified.MassTotKg:0.0} kg，0Err/{verified.AnsysWarnings}Warn";
                _lastSelectedCandidate = CrossSectionEnvelopeService.EvaluateSingleCandidate(bridge, CsSelectedN1, CsSelectedN2, (double)CsChordH);
                if (_lastCrossSectionSolve is not null)
                    RefreshCrossSectionCanvas(_lastCrossSectionSolve.BridgeHalfPolygon, _lastSelectedCandidate);
                CsRepairStatusText = $"[大模型反馈搜索] {root.GetProperty("candidate_evaluations").GetInt32()} 个候选，" +
                    $"其中重审历史 {recalled} 个。按当前目标通过初筛的方案 ({CsSelectedN1},{CsSelectedN2}) {best.GetProperty("spec_id").GetString()}，" +
                    $"悬挂结构质量 {best.GetProperty("mass_kg").GetDouble():0.0} kg，板组 {best.GetProperty("plate_id").GetString()}，" +
                    (new[] { "P11", "P16", "P18" }.All(zone =>
                        best.TryGetProperty("local_checks", out var checks) &&
                        checks.ValueKind == System.Text.Json.JsonValueKind.Object &&
                        checks.TryGetProperty(zone, out var check) &&
                        check.ValueKind == System.Text.Json.JsonValueKind.Object &&
                        check.TryGetProperty("evidence_valid", out var valid) && valid.ValueKind == System.Text.Json.JsonValueKind.True &&
                        check.TryGetProperty("pass", out var pass) && pass.ValueKind == System.Text.Json.JsonValueKind.True)
                     ? "三处局部研究工况已通过，" : "局部踩踏待复核，") +
                    "门架及装配待核。" + _lastSelectedCandidate.AccessAdvisory + PortalReferenceNotice();
                UpdateFaultLayerBadge();
                SyncCrossSectionSnapshotToActiveProject();
                AppendLog(CsRepairStatusText, source: "CrossSection");
                _ = QueueSectionScreeningAsync();
                return;
            }
            var sug = await CrossSectionClosedLoopBridgeService.ProposeCrossLayerRepairAsync(
                _llmService, CsPromptText, bridge, _lastSelectedCandidate, _lastCrossSectionApdl,
                CsChordB, CsChordH, CsChordT, CsWebT, CsCol70T);
            var blocked = _csDecisionMemory.LockedN1 is int mid && mid != sug.N1 ||
                _csDecisionMemory.LockedN2 is int arm && arm != sug.N2 ||
                _csHardLocks.Contains("chord_section") &&
                    (sug.ChordB, sug.ChordH, sug.ChordT, sug.WebT, sug.Col70T) != (CsChordB, CsChordH, CsChordT, CsWebT, CsCol70T);
            CsRepairStatusText = blocked
                ? "离线预览的修改方向与节数或截面硬锁冲突，已拦截。未启动实算或更改约束。"
                : $"[离线预览，未采用] ({sug.N1},{sug.N2}) {sug.ChordB:0}×{sug.ChordH:0}×{sug.ChordT:0}。" +
                  "未执行联合搜索与三处踩踏复核。" + sug.Reasoning;
            AppendLog(CsRepairStatusText, source: "CrossSection");
        }
        catch (Exception ex) when (ex is IOException or JsonException or InvalidOperationException or KeyNotFoundException
            or InvalidDataException or ArgumentException or TimeoutException or FormatException)
        {
            CsRepairStatusText = "联合搜索未取得有效的校核记录。未采用新方案，请核对输入与本轮记录。";
            AppendLog($"跨层修正未完成（{ex.GetType().Name}）", source: "CrossSection");
        }
        finally
        {
            IsCrossSectionBusy = false;
            if (!proposalPosted && owner == CurrentConversationTaskKey) AppendCrossSectionActionConclusion("跨层归因与修正结论", CsRepairStatusText);
        }
    }

    private async Task RunCrossSectionCadRebuildAsync()
    {
        if (IsCrossSectionBusy) return;
        if (CsRoutesToL4 && !CsFrozenLayout.CustomAngleMode)
        {
            await OpenL4FromCanvasAsync(compileCad: true);
            return;
        }
        if (CsFrozenLayout.CustomAngleMode)
        {
            CsCadStatusText = CrossSectionLayout.CadBlock;
            AppendCrossSectionActionConclusion("三维副本重建结论", CsCadStatusText);
            return;
        }
        IsCrossSectionBusy = true;
        try
        {
            if (!TryGetCurrentFeasibleDesign(out var input))
            {
                CsCadStatusText = CsHasClarification ? CsClarificationText : "请先选择当前条件下通过几何校核的方案。";
                return;
            }
            if (CsAdaptiveState == "ANALYSIS_ONLY")
            {
                CsCadStatusText = "当前仅供仿真，未启动母型生成器。" + CsVerdictDetail;
                return;
            }
            var project = ActiveProject;
            var layout = CsFrozenLayout;
            var snapshot = JsonSerializer.Serialize(AdaptiveRequest());
            var frozenRequest = CurrentGateRequest();
            CsCadStatusText = $"正在启动 SolidWorks 2018 沙箱重建 ({CsSelectedN1},{CsSelectedN2}) ...";
            var res = await CrossSectionClosedLoopBridgeService.RunSolidWorksRebuildAsync(
                CsSelectedN1, CsSelectedN2, CsChordB, CsChordH, CsChordT, CsWebT, CsCol70T,
                onProgress: msg => CsCadStatusText = msg, designFile: FreezeCurrentDesign(input));
            if (layout != CsFrozenLayout || !ReferenceEquals(project, ActiveProject) ||
                snapshot != JsonSerializer.Serialize(AdaptiveRequest()) || DesignScopeIssue(false) is not null ||
                !frozenRequest.AsSpan().SequenceEqual(CurrentGateRequest()))
            {
                CsCadStatusText = "建模过程中输入已变化，保留原任务副本，未关联到当前方案。";
                return;
            }
            _lastCrossSectionCad = res;
            CsCadStatusText = res.Succeeded
                ? $"[SW 2018 完成] {res.AcceptanceStatusText} | 特征错误 {res.RedErrors}，警告 {res.YellowWarnings} | 整装全钢估算 {res.EstMassKg:0.0} kg（与有限元质量口径不同） | 工作副本：{res.OutFolder}"
                : $"SolidWorks：{res.ErrorMessage}";
            if (res.BRepWidthMm is double bw && res.BRepHeightMm is double bh && res.BRepGaugeMm is double bg)
            {
                CsCadStatusText += $"\n只读重开实测 · 外宽 {bw:0.0} mm · 总高 {bh:0.0} mm · 吊板组中心距 {bg:0.00} mm";
                if (!string.IsNullOrWhiteSpace(res.StaticClearanceText))
                    CsCadStatusText += "\n" + res.StaticClearanceText;
                if (!res.Succeeded) CsCadStatusText += $"\n工作副本 {res.OutFolder}";
            }
            if (res.Succeeded)
            {
                UpdateUnifiedEngineeringStatus();
                CsCadStatusText += PortalReferenceNotice();
                SyncCrossSectionSnapshotToActiveProject();
            }
            AppendLog(CsCadStatusText, source: "CrossSection");
        }
        finally
        {
            IsCrossSectionBusy = false;
            AppendCrossSectionActionConclusion("三维副本重建结论", CsCadStatusText);
        }
    }

    private void SyncCrossSectionToWorkbench()
    {
        if (!CsCanUseNativeTemplate)
        {
            CsRepairStatusText = CsReportScope;
            return;
        }
        if (!TryGetCurrentFeasibleDesign(out _)) return;
        // Open workbench first because its setter resets drafts from the active project
        IsParameterWorkbenchExpanded = true;
        _suppressParameterWorkbenchCalc = true;
        try
        {
            IsUpperRectangularMode = CsChordB != CsChordH;
            DraftUpperOuterMm = CsChordB;
            DraftUpperHeightMm = CsChordH;
            DraftUpperWallMm = CsChordT;
            IsLowerRectangularMode = CsChordB != CsChordH;
            DraftLowerOuterMm = CsChordB;
            DraftLowerHeightMm = CsChordH;
            DraftLowerWallMm = CsChordT;
            DraftWebWallMm = CsWebT;
            DraftCol70WallMm = CsCol70T;
            if (double.TryParse(CsRatedLoadKnText, NumberStyles.Float, CultureInfo.InvariantCulture, out var lk))
            {
                DraftRatedLiveLoadKg = Math.Round(lk * 1000.0 / 9.80665, 0);
            }
        }
        finally
        {
            _suppressParameterWorkbenchCalc = false;
        }
        NotifyParameterWorkbenchChanged();
        SyncCrossSectionSnapshotToActiveProject();
        AppendLog($"已将跨断面方案 ({CsSelectedN1},{CsSelectedN2}) {CsChordB:0}×{CsChordH:0}×{CsChordT:0} / 腹杆{CsWebT:0}mm 同步至参数微调与计算书工作台。", source: "CrossSection");
    }

    private void SyncCrossSectionSnapshotToActiveProject()
    {
        // Legacy project reports use a symmetric, measured CAD template. Never
        // attach a concept envelope or imported contour to that native record.
        if (!CsCanUseNativeTemplate || ActiveProject is not { } proj) return;
        var inp = BuildBridgeInputFromFields();
        if (!inp.BottomWidthMm.HasValue || !inp.DeckTotalWidthMm.HasValue || !inp.GirderHeightMm.HasValue || !inp.WalkwayToSoffitMm.HasValue)
            return;
        var cand = _lastSelectedCandidate ?? CrossSectionEnvelopeService.EvaluateSingleCandidate(inp, CsSelectedN1, CsSelectedN2, (double)CsChordH);
        var snap = new LlmWpfPrototype.Models.CrossSectionDesignSnapshotRecord
        {
            BridgeName = string.IsNullOrWhiteSpace(inp.Name) ? "自定义桥梁断面" : inp.Name,
            BottomWidthMm = inp.BottomWidthMm.Value,
            WebTopWidthMm = inp.WebTopWidthMm,
            DeckTotalWidthMm = inp.DeckTotalWidthMm.Value,
            GirderHeightMm = inp.GirderHeightMm.Value,
            WingRootThickMm = inp.WingRootThickMm,
            WingTipThickMm = inp.WingTipThickMm,
            IsStreamlinedBox = inp.IsStreamlinedBox,
            NoseTipHeightMm = inp.NoseTipHeightMm,
            RailMode = inp.RailMode ?? "fixed",
            RailGaugeTargetMm = inp.RailGaugeMm,
            WalkwayToSoffitMm = inp.WalkwayToSoffitMm.Value,
            RatedLoadKn = inp.RatedLoadKn ?? 15.69,
            InspectionTargets = inp.InspectionTargets?.ToList() ?? ["soffit", "web", "wing_soffit"],
            N1 = cand.N1,
            N2 = cand.N2,
            CarRailGaugeMm = cand.RailGaugeMm,
            CarTrueWidthMm = cand.TrueWidthMm,
            CarTrueHeightMm = _adaptiveHeightEstimateMm ?? cand.TrueHeightMm,
            CarCantileverLenMm = _adaptiveApdlCantileverMm ?? cand.CantileverLenMm,
            MinClearanceMm = cand.MinClearanceMm,
            WorstReachMm = cand.WorstReachMm,
            WorstReachZone = cand.WorstReachZone,
            TowerEdgeGapMm = cand.TowerEdgeGapMm,
            PlatformMinusDeckYMm = cand.PlatformMinusDeckYMm,
            AccessAdvisory = cand.AccessAdvisory,
            IsGeometryFeasible = cand.IsFeasible,
            SoftMassCapKg = _csSoftMassCapKg,
            SoftMassWaivable = _csSoftMassWaivable,
            ScopeStatement = CrossSectionEnvelopeService.ResearchScopeStatementV2,
            UpdatedAt = DateTime.Now
        };
        if (_lastCrossSectionApdl is { Succeeded: true } apdl && apdl.N1 == cand.N1 && apdl.N2 == cand.N2)
        {
            snap.ApdlVerified = true;
            snap.ApdlOverallPass = apdl.OverallPass;
            snap.ApdlMassTotKg = apdl.MassTotKg;
            snap.ApdlLc2UyTipMm = apdl.Lc2UyTipMm;
            snap.ApdlLimCantMm = apdl.LimCantMm;
            snap.ApdlLc2UyMidMm = apdl.Lc2UyMidMm;
            snap.ApdlLimMidMm = apdl.LimMidMm;
            snap.ApdlLc2SmainMpa = apdl.Lc2SmainMpa;
            snap.ApdlSAllowLc2Mpa = apdl.SAllowLc2Mpa;
            snap.ApdlLc5UyTipMm = apdl.Lc5UyTipMm;
            snap.ApdlFMode1Hz = apdl.FMode1Hz;
            snap.ApdlNfK4 = apdl.NfK4;
            snap.ApdlMaxEqErrPct = apdl.MaxEqErrPct;
            snap.ApdlWorkdir = apdl.Workdir;
            snap.ApdlViolations = apdl.Violations.ToList();
        }
        if (_lastCrossSectionCad is { Succeeded: true } cad && cad.N1 == cand.N1 && cad.N2 == cand.N2)
        {
            snap.CadRebuilt = true;
            snap.CadOutFolder = cad.OutFolder;
            snap.CadEstMassKg = cad.EstMassKg;
            snap.CadIsoImagePath = cad.IsoBmpPath;
            snap.CadAcceptanceStatusText = cad.AcceptanceStatusText;
            snap.CadBRepWidthMm = cad.BRepWidthMm;
            snap.CadBRepHeightMm = cad.BRepHeightMm;
            snap.CadBRepGaugeMm = cad.BRepGaugeMm;
            snap.CadBRepPlatformYMm = cad.BRepPlatformYMm;
            snap.CadModifiedPartRelPaths = cad.ModifiedPartNames?.ToList() ?? [];
            if (!string.IsNullOrWhiteSpace(cad.IsoBmpPath) && System.IO.File.Exists(cad.IsoBmpPath))
            {
                proj.LatestCadIsoImagePath = cad.IsoBmpPath;
            }
        }
        var dfmPkg = DfmManufacturingRuleService.Evaluate(new DfmManufacturingInput(
            cand.N1, cand.N2, (double)CsChordB, (double)CsChordH, (double)CsChordT, (double)CsWebT, (double)CsCol70T,
            ModifiedPartRelPaths: snap.CadModifiedPartRelPaths,
            BRepActualWidthMm: snap.CadBRepWidthMm,
            BRepActualHeightMm: snap.CadBRepHeightMm,
            BRepActualGaugeMm: snap.CadBRepGaugeMm,
            BRepPlatformYMm: snap.CadBRepPlatformYMm));
        snap.DfmDrawingNotesSummary = dfmPkg.ToDrawingNoteBlockText();
        proj.CrossSectionDesign = snap;
        RefreshWorkbenchScopeNotices();
        _projectStore.SaveProject(proj);
    }
}
