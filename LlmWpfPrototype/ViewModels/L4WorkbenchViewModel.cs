using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using Point = System.Windows.Point;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class L4WorkbenchViewModel : ObservableObject
{
    private readonly M4FacadeBridgeService _service = new();
    private readonly Action<string> _openArtifact;
    private M4UniversalDesign? _design;
    private M4DeliveryBundle? _bundle;
    private EvolutionPanelState? _panel;
    private CancellationTokenSource? _operation;
    private string? _eventFile;
    private bool _open, _busy, _weightsChanged;
    private string _span = "31.6", _sectionName = "", _section = "标准箱梁", _web = "X_BRACE", _frame = "自动",
        _stays = "transverse_x", _materials = "{}", _obstacles = "[]", _polyline = "",
        _railSeats = "", _operating = "15", _rated = "15", _wind = "200", _park = "800", _slope = "0";
    private int _rails = 3;
    private double _safety = 30, _stiffness = 30, _clearance = 20, _cost = 15, _mass = 5;
    private string _instruction = "", _status = "输入跨度和轨数，选择标准断面或导入测绘轮廓。";
    private string _cadNote = "", _jointNote = "", _replayNote = "", _sectionNote = "", _previewPath = "";

    public L4WorkbenchViewModel() : this(null) { }

    internal L4WorkbenchViewModel(Action<string>? openArtifact, string? sampleDirectory = null)
    {
        _openArtifact = openArtifact ?? OpenLocal;
        OpenCommand = new AsyncRelayCommand(OpenAsync);
        V5DesignCommand = new AsyncRelayCommand(() => RunAsync("执行 V5 图编辑与 PI-GP 双环实算",
            ct => ExecuteV5Async(false, ct)), () => Idle);
        V5NegotiateCommand = new AsyncRelayCommand(() => RunAsync("核对规范底线与多目标偏好",
            ct => ExecuteV5Async(true, ct)), () => Idle && !string.IsNullOrWhiteSpace(V5Brief));
        CloseCommand = new RelayCommand(() => { CancelCurrent(); IsOpen = false; });
        CancelCommand = new RelayCommand(CancelCurrent);
        LoadBoxSampleCommand = new AsyncRelayCommand(() => LoadSampleAsync("sample_box_girder_32m.pdf", sampleDirectory), () => Idle);
        LoadRibSampleCommand = new AsyncRelayCommand(() => LoadSampleAsync("sample_five_rib_t_beam_28m.pdf", sampleDirectory), () => Idle);
        BrowseSectionCommand = new AsyncRelayCommand(() => ChooseFile(M4SectionAdapter.FileFilter) is { } file
            ? ImportSectionFileAsync(file) : Task.CompletedTask);
        ManualSectionCommand = new RelayCommand(StartManualEntry, () => Idle && CanEnterManually);
        ConfirmSectionCommand = new AsyncRelayCommand(() => RunAsync("复核人工确认的断面", ConfirmAndDesignAsync),
            () => CanConfirmSection);
        PreviewCommand = new AsyncRelayCommand(() => RunAsync("解析断面与障碍物", PreviewAsync));
        DesignCommand = new AsyncRelayCommand(() => RunAsync("计算候选方案和逐工况反力", DesignAsync),
            () => Idle && !NeedsConfirmation);
        SteeringCommand = new AsyncRelayCommand(() => RunAsync("核对锁定条件与候选方案", SteerAsync), () => CanSteer);
        EventsCommand = new AsyncRelayCommand(() => LoadPanelAsync(null), () => CanUseHistory);
        OpenEventsCommand = new AsyncRelayCommand(() => ChooseFile("演化事件|*.json") is { } file
            ? LoadPanelAsync(file) : Task.CompletedTask, () => CanUseHistory);
        AdjudicateNormsCommand = new AsyncRelayCommand(() => RunAsync("检索条款并仲裁规范约束", AdjudicateNormsAsync), () => Idle);
        ExportCommand = new AsyncRelayCommand(() => RunAsync("生成材料清单、三视图、计算书与回放清单", ExportAsync), () => CanExport);
        VerifyCommand = new AsyncRelayCommand(() => RunAsync("核验封存档案", VerifyAsync));
        VerifyFileCommand = new AsyncRelayCommand(() => ChooseFile("回放清单|*.json") is { } file
            ? RunAsync("核验所选档案", ct => VerifyFileAsync(file, null, ct)) : Task.CompletedTask);
        CadCommand = new AsyncRelayCommand(() => RunAsync("编译 CAD 装配清单", CadAsync), () => CanExport);
        JointCommand = new AsyncRelayCommand(() => RunAsync("提取 SHELL181 节点", JointsAsync), () => CanExport);
        BuildSwDualCommand = new RelayCommand(() => RequestLive(LiveTask.Cad), () => CanRequestLive);
        RunSubmodelCommand = new RelayCommand(() => RequestLive(LiveTask.Shell), () => CanRequestLive);
        ConfirmLiveCommand = new AsyncRelayCommand(ConfirmLiveAsync, () => CanConfirmLive);
        DismissLiveCommand = new RelayCommand(DismissLive, () => HasLiveConfirmation);
        OpenBundleCommand = new RelayCommand(() => OpenLocal(BundleFolder));
        OpenPreviewCommand = new RelayCommand(() => OpenLocal(_previewPath));
        OpenWorkCommand = new RelayCommand(() => OpenLocal(WorkRoot));
        SetProduction(null, null);
        SetAssemblies(null);
    }

    public AsyncRelayCommand OpenCommand { get; }
    public RelayCommand CloseCommand { get; }
    public RelayCommand CancelCommand { get; }
    public AsyncRelayCommand BrowseSectionCommand { get; }
    public RelayCommand ManualSectionCommand { get; }
    public AsyncRelayCommand ConfirmSectionCommand { get; }
    public RelayCommand OpenBundleCommand { get; }
    public RelayCommand OpenPreviewCommand { get; }
    public RelayCommand OpenWorkCommand { get; }
    public AsyncRelayCommand PreviewCommand { get; }
    public AsyncRelayCommand DesignCommand { get; }
    public AsyncRelayCommand SteeringCommand { get; }
    public AsyncRelayCommand EventsCommand { get; }
    public AsyncRelayCommand OpenEventsCommand { get; }
    public AsyncRelayCommand ExportCommand { get; }
    public AsyncRelayCommand VerifyCommand { get; }
    public AsyncRelayCommand VerifyFileCommand { get; }
    public AsyncRelayCommand CadCommand { get; }
    public AsyncRelayCommand JointCommand { get; }

    public bool IsOpen { get => _open; private set => SetProperty(ref _open, value); }
    public bool Busy { get => _busy; private set { SetProperty(ref _busy, value); Notify(); } }
    public bool Idle => !Busy;
    public string Status { get => _status; private set => SetProperty(ref _status, ResearchScope.NeutralText(value)); }
    public string[] SectionTypes { get; } = ["标准箱梁", "五肋T梁", "双箱阶梯底", "闭合多段线", "DXF 文件", "PDF 文件", "CSV 测点", "断面 JSON"];
    public int[] RailChoices { get; } = [2, 3, 4];
    public string[] WebChoices { get; } = ["X_BRACE", "K_BRACE", "warren", "pratt"];
    public string[] FrameChoices { get; } = ["自动", "uniform", "haunched_root", "fish_belly"];
    public string[] StayChoices { get; } = ["transverse_x", "spatial_xz", "longitudinal_z", "none"];
    public string Span { get => _span; set => Input(ref _span, value); }
    public int Rails { get => _rails; set => Input(ref _rails, value); }
    public string SectionName { get => _sectionName; set => Input(ref _sectionName, value); }
    public string Section
    {
        get => _section;
        set
        {
            if (value == _section) return;
            if (NeedsConfirmation) ClearDraft();
            Input(ref _section, value);
        }
    }
    public bool IsPolygon => Section == "闭合多段线";
    public string Polyline { get => _polyline; set => Input(ref _polyline, value); }
    public string Obstacles { get => _obstacles; set => Input(ref _obstacles, value); }
    public string RailSeats { get => _railSeats; set => Input(ref _railSeats, value); }
    public string Web { get => _web; set => Input(ref _web, value); }
    public string Frame { get => _frame; set => Input(ref _frame, value); }
    public string Stays { get => _stays; set => Input(ref _stays, value); }
    public string Materials { get => _materials; set => Input(ref _materials, value); }
    public string Rated { get => _rated; set => Input(ref _rated, value); }
    public string Operating { get => _operating; set => Input(ref _operating, value); }
    public string Wind { get => _wind; set => Input(ref _wind, value); }
    public string Park { get => _park; set => Input(ref _park, value); }
    public string Slope { get => _slope; set => Input(ref _slope, value); }
    public double Safety { get => _safety; set => Weight(ref _safety, value); }
    public double Stiffness { get => _stiffness; set => Weight(ref _stiffness, value); }
    public double Clearance { get => _clearance; set => Weight(ref _clearance, value); }
    public double Cost { get => _cost; set => Weight(ref _cost, value); }
    public double Mass { get => _mass; set => Weight(ref _mass, value); }
    public string Instruction
    {
        get => _instruction;
        set
        {
            if (!SetProperty(ref _instruction, value)) return;
            _pendingLive = LiveTask.None;
            Notify();
        }
    }

    public bool HasPreview => SectionShape != Geometry.Empty;
    public bool HasSvg => _previewPath.Length > 0;
    public string SectionNote => _sectionNote;
    public string CadNote => _cadNote;
    public string JointNote => ResearchScope.NeutralText(_jointNote);
    public string JointDescription => JointNote.Length == 0 ? "" : JointNote
        .Replace("haunched_fishbelly_root_portal", "变高度根部门架")
        .Replace("spatial_xz_portal_stay_node", "空间门架斜撑")
        .Replace("dfm_bolted_splice_flange", "分段螺栓拼接法兰") + "，未求解。";
    public string ReplayNote => _replayNote;
    public bool HasBundle => _bundle is not null;
    public bool HasDesign => _design is not null;
    public bool CanExport => _design?.Ready == true && !_weightsChanged && !_steeringRefused && NormsAllowHandoff && Idle;
    public bool CanSteer => _design is { Candidates.Length: > 0 } && Idle &&
                            (!string.IsNullOrWhiteSpace(Instruction) || _weightsChanged);
    public string BundleFolder => Path.GetDirectoryName(_bundle?.Paths?.GetValueOrDefault("manifest_json")) ?? "";
    public string BundleNote => _bundle is null ? "校核通过后可导出 BOM、三视图、计算书和回放清单。"
        : $"{_bundle.BomLines} 项 BOM　CSV / JSON　 SVG / DXF　 Word / Markdown";
    public string DesignHeadline => _design is null ? "待计算" : _steeringRefused ? "指令未采纳"
        : HasUnrecognizedClauses ? "有未采纳的指令" : _design.Ready
        ? "物理校核通过" : _design.DecisionStatus switch
        {
            "PENDING_HUMAN_AUTHORIZATION" => "需人工确认",
            "UNRECOGNIZED_CLAUSES" => "指令未识别",
            "UNSUPPORTED" => "超出编译范围",
            _ => "需调整条件"
        };
    public string ResultText
    {
        get
        {
            if (_design is null) return "将逐项核验强度、屈曲、宽频响应、反力、抗倾覆与制造分段。";
            if (_design.Selected is not { } c)
            {
                var issues = _design.CompilationFailures.Select(j => j.ValueKind == JsonValueKind.Object &&
                        j.TryGetProperty("reason", out var reason) ? reason.ToString() : j.ToString())
                    .Concat(_design.Candidates.SelectMany(x => x.Failures ?? [])).Distinct().Take(5);
                return _design.CadSupportDomain.SupportedBySwCompiler
                    ? "未选出满足全部条件的方案。" + ResearchScope.NeutralText(string.Join("，", issues))
                    : _design.CadSupportDomain.Explanation;
            }
            string Metric(string name, string format = "F2") =>
                c.Metrics?.GetValueOrDefault(name)?.ToString(format, CultureInfo.CurrentCulture) ?? "—";
            return ResearchScope.NeutralText($"{c.DesignId}　{c.ReactionGate?.States} 个工况\n" +
                $"质量 {Metric("mass_kg", "N1")} kg　应力 {Metric("max_stress_mpa", "F1")} MPa　屈曲系数 {Metric("buckling_lambda")}\n" +
                $"最小轨反力 {Metric("rail_kn")} kN（≥ 6）　单座 {Metric("seat_kn")} kN（> 0）\n" +
                $"抗倾覆　额定 {Metric("k_nom")}　超载 {Metric("k_105")}　停放 {Metric("k_park")}\n" +
                $"2% 阻尼宽频峰值 {Metric("broadband_acc_2pct")} mm/s²/N　代理 {c.SurrogateScreen?.Action ?? "—"}");
        }
    }
    public string DampingWarning => _design?.Selected?.Metrics?.GetValueOrDefault("broadband_acc_1pct") is double peak && peak > 6
        ? $"1% 阻尼峰值 {peak:F3} mm/s²/N 超过 6.0，需复核实际阻尼。" : "";
    public bool HasDampingWarning => DampingWarning.Length > 0;
    public string DiffText
    {
        get
        {
            if (_steeringRefused) return "本次未更新方案。请修改指令后重新应用。";
            if (_diffCard is not { } card) return "完成一轮计算后，可锁定部位、排除缺货规格或调整权重。";
            static string Label(string zone) => zone switch
            {
                "web_bracing" => "腹杆", "interface_lock" => "登车接口", "tower_column" => "端塔立柱",
                "inner_chord" => "内弦杆", "outer_chord" => "外弦杆", "portal_stays" => "门架斜撑", _ => zone
            };
            string Change(string zone)
            {
                if (!card.ZoneDiff.TryGetProperty(zone, out var pair)) return Label(zone);
                return $"{Label(zone)}　{pair.GetProperty("before")} → {pair.GetProperty("after")}";
            }
            var changed = card.ChangedZones.Length == 0 ? "无构件变更" : string.Join("\n", card.ChangedZones.Select(Change));
            var locks = card.PreservedLockedZones.Length == 0 ? "" : "保留" + string.Join("、", card.PreservedLockedZones.Select(Label));
            var delta = card.MetricDeltas.GetValueOrDefault("mass_kg");
            var reason = card.Conflicts.Select(x => x.TryGetProperty("message", out var msg) ? msg.GetString() : x.ToString())
                .Concat(card.RejectedCandidateReasons.Values.SelectMany(x => x))
                .Select(x => x?.StartsWith("blacklist_violation:", StringComparison.Ordinal) == true
                    ? "已排除缺货规格 " + x.Split(':')[1].Split('@')[0] : x).Distinct().Take(3);
            var scope = HasUnrecognizedClauses ? "仅按已识别条件筛选" : card.DecisionStatus;
            return ResearchScope.NeutralText($"{scope}　合规 {card.CompliantCandidateCount} / {card.EvaluatedCandidateCount}　{locks}\n" +
                $"{card.BaselineDesignId} → {card.SelectedDesignId ?? "待决策"}\n" +
                $"{changed}\n质量变化 {delta:+0.0;-0.0;0.0} kg" +
                (reason.Any() ? "\n" + string.Join("\n", reason) : ""));
        }
    }

    public string PanelStatus => ResearchScope.NeutralText(_panel?.OverallStatus ?? "等待载入");
    public string PanelColor => PanelStatus switch
    {
        "EVOLVED_IN_DOMAIN" => "#147653", "CALIBRATING" => "#966009", "ABSTAIN_OOD" => "#B3433B", _ => "#60758B"
    };
    public string PanelSource => _panel is null ? "尚未读取事件" : $"{_panel.AcceptedCount} 条事件　{ResearchScope.NeutralText(_panel.Source)}";
    public string SigmaText => _panel is { MeanSigmaBefore: { } a, MeanSigmaAfter: { } b }
        ? $"σ　{a:F4} → {b:F4}　降幅 {_panel.MeanSigmaReductionPct:F1}%" : "σ　暂无数据";
    public string MaeText => _panel is { HeldoutMaeCurve.Length: > 0 } panel
        ? MaeSummary(panel.HeldoutMaeCurve) : "留出集 MAE　暂无数据";
    private static string MaeSummary(M4TelemetryPoint[] data)
    {
        double a = data.Average(x => x.Before), b = data.Average(x => x.After);
        return $"留出集 MAE　{a:F4} → {b:F4}" + (a > 0 ? $"　降幅 {100 * (a - b) / a:F1}%" : "");
    }
    public PointCollection BeforeCurve => Curve(_panel?.HeldoutMaeCurve, false);
    public PointCollection AfterCurve => Curve(_panel?.HeldoutMaeCurve, true);
    public Geometry SectionShape { get; private set; } = Geometry.Empty;
    public Geometry ObstacleShape { get; private set; } = Geometry.Empty;
    public Geometry SeatShape { get; private set; } = Geometry.Empty;

    private static PointCollection Curve(M4TelemetryPoint[]? points, bool after)
    {
        if (points is null || points.Length == 0) return [];
        double max = Math.Max(1e-12, points.Max(p => Math.Max(p.Before, p.After)));
        return new PointCollection(points.Select((p, i) => new Point(
            5 + 490d * i / Math.Max(1, points.Length - 1), 83 - 78 * (after ? p.After : p.Before) / max)));
    }

    private static readonly string[] Notifications =
    [
        nameof(Idle), nameof(DrawingName), nameof(HasPreview), nameof(SectionNote), nameof(CadNote), nameof(JointNote), nameof(JointDescription),
        nameof(DampingWarning), nameof(HasDampingWarning),
        nameof(ReplayNote), nameof(HasBundle), nameof(BundleNote), nameof(HasDesign), nameof(CanExport),
        nameof(CanSteer), nameof(DesignHeadline), nameof(ResultText), nameof(DiffText), nameof(PanelStatus),
        nameof(PanelColor), nameof(PanelSource), nameof(SigmaText), nameof(MaeText), nameof(BeforeCurve),
        nameof(AfterCurve), nameof(SectionShape), nameof(ObstacleShape), nameof(SeatShape), nameof(IsPolygon), nameof(HasSvg),
        nameof(NeedsConfirmation), nameof(IsStandardEntry), nameof(CanEnterManually), nameof(CanConfirmSection),
        nameof(HasDraftFields), nameof(ParseMode), nameof(ObstacleCountText), nameof(ConfirmationNote), nameof(ClearanceLabel),
        nameof(SearchTimeline), nameof(SearchSummary), nameof(ShowRedesignBadge), nameof(AssemblyFiles),
        nameof(AssemblyNote), nameof(HasAssemblyPaths), nameof(InterferenceReadings),
        nameof(HasLiveConfirmation), nameof(LiveTitle), nameof(LiveDetail), nameof(LiveConfirmLabel),
        nameof(LiveRunning), nameof(CancelLabel), nameof(SubmodelNote), nameof(HasSubmodelEvidence),
        nameof(SubmodelEvidence), nameof(JointReadings), nameof(HasUnrecognizedClauses), nameof(UnrecognizedClauses),
        nameof(ShowStoreSettings), nameof(UsePersistentStore), nameof(CountNote), nameof(PersistentSamples),
        nameof(CausalSkillCards), nameof(BreakerBoundaries), nameof(NormReview), nameof(NormContract), nameof(ProductionNote),
        nameof(FactoryChecks), nameof(ManufacturingPack),
        nameof(FactoryReadings), nameof(SafetyModules), nameof(DeliveryFiles), nameof(FactoryVerdict), nameof(FactoryColor)
    ];

    private void Notify()
    {
        InvalidateChangedSpan();
        foreach (var name in Notifications) OnPropertyChanged(name);
        AdjudicateNormsCommand.RaiseCanExecuteChanged();
        V5DesignCommand.RaiseCanExecuteChanged();
        V5NegotiateCommand.RaiseCanExecuteChanged();
        RefreshDeliveryFiles();
        DesignCommand.RaiseCanExecuteChanged();
        ConfirmSectionCommand.RaiseCanExecuteChanged();
        ManualSectionCommand.RaiseCanExecuteChanged();
        SteeringCommand.RaiseCanExecuteChanged();
        CadCommand.RaiseCanExecuteChanged();
        JointCommand.RaiseCanExecuteChanged();
        ExportCommand.RaiseCanExecuteChanged();
        LoadBoxSampleCommand.RaiseCanExecuteChanged();
        LoadRibSampleCommand.RaiseCanExecuteChanged();
        EventsCommand.RaiseCanExecuteChanged();
        OpenEventsCommand.RaiseCanExecuteChanged();
        NotifyLiveCommands();
    }

    private void Input<T>(ref T field, T value, [System.Runtime.CompilerServices.CallerMemberName] string? name = null)
    {
        if (!SetProperty(ref field, value, name)) return;
        _operation?.Cancel();
        if (name is nameof(Span) or nameof(Rails) or nameof(RailSeats)) InvalidateV5();
        if (name == nameof(Obstacles)) _obstaclesEdited = true;
        if (_design is not null || HasPreview) Status = "输入已变化，请重新核验。";
        ResetDesign();
        if (!NeedsConfirmation || name is nameof(Section) or nameof(Span) or nameof(Rails) or nameof(SectionName)
                or nameof(SoffitClearance) or nameof(Polyline) or nameof(RailSeats) or nameof(Obstacles))
        {
            ClearPreview();
            RefreshDraft();
        }
        Notify();
    }

    private void Weight(ref double field, double value,
        [System.Runtime.CompilerServices.CallerMemberName] string? name = null)
    {
        if (!SetProperty(ref field, value, name)) return;
        if (V5Custom) InvalidateV5(designOnly: true);
        else V5Intent = "custom";
        if (_design is null) return;
        _weightsChanged = true;
        ResetDelivery();
        Status = "权重已调整，请应用偏好或重新计算。";
        Notify();
    }

    private void ResetDelivery()
    {
        SetProduction(null, null);
        _pendingLive = LiveTask.None;
        _cadNote = _jointNote = _replayNote = _buildNote = "";
        ResetSubmodel();
        if (_assemblies is not null) SetAssemblies(null);
    }

    private void ResetDesign()
    {
        _design = null;
        _diffCard = null;
        _steeringRefused = false;
        UnrecognizedClauses = [];
        ShowRedesignBadge = false;
        SearchTimeline = [];
        _weightsChanged = false;
        ResetDelivery();
    }

    private static string WorkRoot => AppPaths.RequireWorkPath(Path.Combine(AppPaths.UserWorkspace, "L4"));
    private static string Output(string name) => AppPaths.RequireWorkPath(Path.Combine(WorkRoot,
        $"{DateTime.Now:yyyyMMdd-HHmmss}-{name}-{Guid.NewGuid().ToString("N")[..8]}"));

    private static string? ChooseFile(string filter)
    {
        var picker = new Microsoft.Win32.OpenFileDialog { Filter = filter, CheckFileExists = true };
        return picker.ShowDialog() == true ? picker.FileName : null;
    }

    private void OpenLocal(string path)
    {
        try
        {
            if (path == WorkRoot) Directory.CreateDirectory(path);
            Process.Start(new ProcessStartInfo(AppPaths.RequireWorkPath(path)) { UseShellExecute = true });
        }
        catch (Exception e) { Status = "打开失败。" + e.Message; }
    }

    public async Task OpenAsync()
    {
        IsOpen = true;
        if (_panel is null && CanUseHistory) await LoadPanelAsync(null);
    }

    internal void RequestContour(string reason)
    {
        IsOpen = true;
        ClearDraft();
        Section = "DXF 文件";
        SectionName = "";
        Notify();
        Status = reason;
    }

    internal async Task FromCanvasAsync(M4DesignRequest request, bool compileCad, bool calculate)
    {
        IsOpen = true;
        if (Busy) return;
        if ((request.PdfPath ?? request.DxfPath) is { } file)
        {
            Span = request.SpanM.ToString("G", CultureInfo.InvariantCulture);
            Rails = request.RailCount;
            await ImportSectionFileAsync(file);
            return;
        }
        ClearDraft();
        Span = request.SpanM.ToString("G", CultureInfo.InvariantCulture);
        SectionName = request.Name;
        Rails = request.RailCount;
        Web = request.BraceTopology ?? "pratt";
        Frame = request.FramingMode ?? "自动";
        Stays = request.PortalStays ?? "transverse_x";
        Section = "闭合多段线";
        Polyline = JsonSerializer.Serialize(request.Polyline);
        RailSeats = request.RailSeatsMm is null ? "" : JsonSerializer.Serialize(request.RailSeatsMm);
        Obstacles = JsonSerializer.Serialize(request.Obstacles ?? []);
        Materials = JsonSerializer.Serialize(request.MaterialZones ?? new Dictionary<string, string>());
        Rated = request.RatedKn.ToString("G", CultureInfo.InvariantCulture);
        Operating = (request.OperatingLoadKn ?? request.RatedKn).ToString("G", CultureInfo.InvariantCulture);
        Wind = request.WindPa.ToString("G", CultureInfo.InvariantCulture);
        Park = request.ParkPa.ToString("G", CultureInfo.InvariantCulture);
        Slope = request.SlopePct.ToString("G", CultureInfo.InvariantCulture);
        if (request.RequiresConfirmation)
        {
            ApplyDraft(new M4SectionDraft
            {
                ParseMode = "画布测绘", SpanM = request.SpanM, RailCount = request.RailCount,
                RailSeatsMm = request.RailSeatsMm, SoffitClearanceMm = request.SoffitClearanceMm,
                Polyline = request.Polyline, Obstacles = request.Obstacles
            });
            Status = "画布测绘轮廓已转入 L4，请人工核对断面后再启动设计。";
            return;
        }
        await RunAsync("核验当前画布断面", async ct =>
        {
            if (calculate || compileCad)
            {
                await DesignAsync(ct);
                if (compileCad && _design?.Ready == true && NormsAllowHandoff) await CadAsync(ct);
            }
            else
            {
                await PreviewAsync(ct);
                if (!BlindIsolation)
                    _panel ??= await _service.EvolutionPanelAsync(ct: ct, persistentStorePath: PersistentStorePath);
                Status = "已读入画布轮廓、轨位和材料。请核对作业荷载、额定容量和风压。";
            }
        });
    }

    private async Task RunAsync(string status, Func<CancellationToken, Task> action, LiveTask live = LiveTask.None)
    {
        if (Busy) return;
        _pendingLive = LiveTask.None;
        _runningLive = live;
        using var cancel = new CancellationTokenSource();
        _operation = cancel;
        Busy = true;
        Status = status + "…";
        try { await action(cancel.Token); }
        catch (OperationCanceledException) { Status = LiveRunning ? "已取消接收本次真机结果。请核对工作目录。" : "已取消本次计算。"; }
        catch (Exception ex) { Status = "本次操作未完成。" + ex.Message; }
        finally { _operation = null; _runningLive = LiveTask.None; Busy = false; }
    }

    private Task LoadPanelAsync(string? path) => RunAsync("逐条校验演化记录", async ct =>
    {
        var panel = await _service.EvolutionPanelAsync(path, ct, BlindIsolation, PersistentStorePath);
        ct.ThrowIfCancellationRequested();
        if (_design is not null && (_eventFile != path ||
            _design.EvolutionPanel.EventsSha256 != panel.EventsSha256))
        {
            ResetDesign();
        }
        _eventFile = path;
        _panel = panel;
        Status = "已载入演化记录。历史状态与当前断面初筛单独显示。";
    });

    private static double Number(string text, string label)
    {
        if (double.TryParse(text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out var result)
            && double.IsFinite(result)) return result;
        throw new InvalidDataException($"请填写有效的{label}。");
    }

    private static T Read<T>(string text, string label)
    {
        try { return JsonSerializer.Deserialize<T>(text) ?? throw new JsonException(); }
        catch (JsonException) { throw new InvalidDataException($"请核对{label}的 JSON 格式。"); }
    }

    private Dictionary<string, double> Weights()
    {
        if (Safety + Stiffness + Clearance + Cost + Mass <= 0)
            throw new InvalidDataException("至少一个偏好权重须大于零。");
        return new()
        {
            ["safety_margin"] = Safety, ["stiffness_dynamic"] = Stiffness,
            ["clearance_coverage"] = Clearance, ["cost_fab"] = Cost, ["mass_lightweight"] = Mass
        };
    }

    private M4DesignRequest Request()
    {
        var span = Number(Span, "跨度");
        if (span is < 15 or > 50) throw new InvalidDataException("跨度须在 15.0 至 50.0 m 之间。");
        if (Rails is not (2 or 3 or 4)) throw new InvalidDataException("请选择 2、3 或 4 条轨道。");
        var load = Number(Operating, "作业荷载");
        var capacity = Number(Rated, "额定容量");
        if (load <= 0 || load > capacity || capacity < 15)
            throw new InvalidDataException("作业荷载须大于零且不超过额定容量。L4 额定容量下限为 15 kN。");
        return new(span, Rails)
        {
            Name = string.IsNullOrWhiteSpace(SectionName)
                ? FormattableString.Invariant($"检查车 {span:G} m") : ResearchScope.NeutralText(SectionName.Trim()),
            Section = Section is "五肋T梁" or "双箱阶梯底" ? Section : "box",
            RequiresConfirmation = NeedsConfirmation, SearchBudget = SearchBudget,
            SoffitClearanceMm = NeedsConfirmation ? RequestedClearance() : null,
            Polyline = IsPolygon || NeedsConfirmation ? Read<double[][]>(Polyline, "轮廓") : null,
            Obstacles = string.IsNullOrWhiteSpace(Obstacles) ? [] : Read<double[][][]>(Obstacles, "障碍物"),
            RailSeatsMm = string.IsNullOrWhiteSpace(RailSeats) ? null : Read<double[]>(RailSeats, "轨位"),
            MaterialZones = string.IsNullOrWhiteSpace(Materials) ? null : Read<Dictionary<string, string>>(Materials, "材料分区"),
            Weights = Weights(), SurrogateEventsPath = BlindIsolation ? null : _eventFile,
            BlindIsolation = BlindIsolation, PersistentStorePath = BlindIsolation ? null : PersistentStorePath,
            BraceTopology = Web, FramingMode = Frame == "自动" ? null : Frame, PortalStays = Stays,
            RatedKn = capacity, OperatingLoadKn = load, WindPa = Number(Wind, "工作风压"),
            ParkPa = Number(Park, "停放风压"), SlopePct = Number(Slope, "横坡")
        };
    }

    private async Task PreviewAsync(CancellationToken ct)
    {
        if (NeedsConfirmation)
        {
            await PreviewDraftAsync(ct);
            return;
        }
        var preview = await ParseAsync(Request(), ct);
        Status = $"断面校验完成，输入摘要 {preview.Envelope.GetProperty("envelope_sha256").GetString()![..12]}。";
    }

    private async Task<M4SectionPreview> ParseAsync(M4DesignRequest request, CancellationToken ct)
    {
        var preview = await _service.ParseDxfAsync(request, Output("section"), ct);
        if (_design is not null && _design.Envelope.GetProperty("envelope_sha256").GetString() !=
            preview.Envelope.GetProperty("envelope_sha256").GetString())
        {
            ResetDesign();
        }
        _previewPath = preview.Paths?.GetValueOrDefault("overlay_svg") ?? "";
        DrawSection(preview.Envelope);
        Notify();
        return preview;
    }

    private async Task DesignAsync(CancellationToken ct)
    {
        if (NeedsConfirmation) throw new InvalidDataException("请先人工确认断面参数。");
        var request = Request();
        ResetDesign();
        Notify();
        var preview = await ParseAsync(request, ct);
        await SearchAsync(request, preview, ct);
    }

    private async Task SearchAsync(M4DesignRequest request, M4SectionPreview preview, CancellationToken ct)
    {
        Status = "正在逐案核验反力、抗倾覆、全工况屈曲和宽频响应，通常需要数分钟。";
        var design = await _service.DesignUniversalAsync(request with
        {
            DxfPath = null, Polyline = null, RailSeatsMm = null, Obstacles = null, Envelope = preview.Envelope
        }, ct);
        ct.ThrowIfCancellationRequested();
        M4SectionAdapter.RequireSameEnvelope(preview.Envelope, design.Envelope);
        Accept(design);
    }

    private void Accept(M4UniversalDesign design, M4SteeringResult? steering = null)
    {
        // Reflect the actual priorities chosen by the steering compiler, including
        // changes made by language, without firing a second ranking request.
        if (design.Raw.TryGetProperty("weights", out var weights))
        {
            double Percent(string key) => 100 * weights.GetProperty(key).GetDouble();
            _safety = Percent("safety_margin");
            _stiffness = Percent("stiffness_dynamic");
            _clearance = Percent("clearance_coverage");
            _cost = Percent("cost_fab");
            _mass = Percent("mass_lightweight");
            foreach (var name in new[] { nameof(Safety), nameof(Stiffness), nameof(Clearance), nameof(Cost), nameof(Mass) })
                OnPropertyChanged(name);
        }
        _design = design;
        _panel = design.EvolutionPanel;
        _steeringRefused = false;
        _weightsChanged = false;
        ResetDelivery();
        UpdateTrace(design, steering);
        SetAssemblies(steering?.AssemblyEvidence ?? design.AssemblyEvidence);
        Status = design.Ready ? design.CadSupportDomain.Explanation : DesignHeadline + "，请查看候选诊断。";
        if (HasUnrecognizedClauses) Status = "存在未识别的指令，黄色提示中的要求未纳入本次筛选。";
        Notify();
    }

    private async Task SteerAsync(CancellationToken ct)
    {
        if (_design is not { Candidates.Length: > 0 } baseline) return;
        var response = await _service.SteerAsync(baseline, string.IsNullOrWhiteSpace(Instruction)
            ? "按新的五轴权重排序" : Instruction, _weightsChanged ? Weights() : null, ct);
        ct.ThrowIfCancellationRequested();
        if (response.Design is null)
        {
            _steeringRefused = true;
            ShowRedesignBadge = false;
            ResetDelivery();
            SetWarnings(response.HasUnrecognizedClauses, response.UnrecognizedClauses);
            Status = "未识别指令，保留上次方案。请查看黄色提示并重新输入。";
            return;
        }
        M4SectionAdapter.RequireSameEnvelope(baseline.Envelope, response.Design.Envelope);
        Accept(response.Design, response);
    }

    private async Task ExportAsync(CancellationToken ct)
    {
        if (_design is not { } design || !NormsAllowHandoff) return;
        var folder = Output("delivery");
        var adjudicated = _normRequested ? NormContract : null;
        SetProduction(null, null);
        _replayNote = "";
        Notify();
        var bundle = adjudicated is null
            ? await _service.ExportDeliveryAsync(design, folder, ct)
            : await _service.ExportDeliveryAsync(design, folder, adjudicated, ct);
        ct.ThrowIfCancellationRequested();
        if (!ReferenceEquals(_design, design) || _weightsChanged) return;
        if (bundle.DesignId != design.SelectedDesignId)
            throw new InvalidDataException("交付包与当前设计编号不一致。");
        if (bundle.NormContract is { Status: not "PASS" } decision)
        {
            // Even a legacy export can return a new domain decision. Keep the
            // blocking evidence visible without publishing any artifact paths.
            _normRequested = true;
            ShowBundleReview(decision);
            ResetDelivery();
            Status = NormReview.State + "，请在规范仲裁页核对条款。";
            return;
        }
        SetProduction(bundle, folder);
        if (_buildNote.Length == 0 && bundle.AssemblyEvidence is { } evidence) SetAssemblies(evidence);
        _replayNote = bundle.Replay is { Verified: true, NonReleaseValid: true }
            ? "文件已封存，回放核验通过。" : "文件回放核验未通过，请核对清单。";
        Status = $"已保存到 {Path.GetFileName(BundleFolder)}。{_replayNote}" +
            (FactoryChecks is null ? "" : $"出厂校核　{FactoryVerdict}。");
    }

    private Task VerifyAsync(CancellationToken ct) =>
        VerifyFileAsync(_bundle!.Paths["manifest_json"], _design!.Provenance, ct);

    private async Task VerifyFileAsync(string file, JsonElement? provenance, CancellationToken ct)
    {
        _replayNote = "";
        var check = await _service.VerifyReplayAsync(file, provenance, ct);
        _replayNote = (check.Verified ? "校验通过" : "校验失败") + $"　{check.FilesValid}/{check.FilesChecked} 个文件";
        Status = check.Verified ? "回放只验证既有证据，未触发新计算。" : string.Join("，", check.Errors.Take(2));
    }

    private async Task CadAsync(CancellationToken ct)
    {
        var result = await _service.CadManifestAsync(_design!, Output("cad"), ct);
        if (_buildNote.Length == 0 && result.AssemblyEvidence is { } evidence) SetAssemblies(evidence);
        _cadNote = $"{result.Summary.UniqueParts} 种零件，{result.Summary.Instances:N0} 个实例。";
        Status = "CAD 清单已生成。本次仅编译清单。";
    }

    private async Task JointsAsync(CancellationToken ct)
    {
        var result = await _service.SubmodelExtractAsync(_design!, Output("joints"), ct);
        _jointNote = "节点 " + string.Join("、", result.Joints.Select(j => j.GetProperty("joint_kind").GetString()));
        Status = "已提取 SHELL181 节点与切割面定义，未求解子模型。";
    }

    private void DrawSection(JsonElement envelope) => DrawSection(
        envelope.GetProperty("polyline").Deserialize<double[][]>()!,
        envelope.GetProperty("obstacles").Deserialize<double[][][]>()!,
        envelope.GetProperty("rail_seats_mm").Deserialize<double[]>()!);

    private void DrawSection(double[][] profile, double[][][] obstacles, double[] seats)
    {
        var all = profile.Concat(obstacles.SelectMany(o => o)).Concat(seats.Select(x => new[] { x, profile[0][1] })).ToArray();
        double left = all.Min(p => p[0]), right = all.Max(p => p[0]), top = all.Max(p => p[1]),
               bottom = all.Min(p => p[1]), soffit = profile.Min(p => p[1]);
        double scale = Math.Min(550 / (right - left), 122 / (top - bottom));
        Point Map(double x, double y) => new(290 + (x - (left + right) / 2) * scale, 72 - (y - (top + bottom) / 2) * scale);
        Geometry Polygon(double[][] vertices)
        {
            var g = new StreamGeometry();
            using (var ctx = g.Open())
            {
                ctx.BeginFigure(Map(vertices[0][0], vertices[0][1]), true, true);
                foreach (var p in vertices.Skip(1)) ctx.LineTo(Map(p[0], p[1]), true, false);
            }
            g.Freeze();
            return g;
        }
        SectionShape = Polygon(profile);
        var blocked = new GeometryGroup();
        foreach (var obstacle in obstacles) blocked.Children.Add(Polygon(obstacle));
        ObstacleShape = blocked;
        var marks = new GeometryGroup();
        foreach (var x in seats) marks.Children.Add(new EllipseGeometry(Map(x, soffit), 4, 4));
        SeatShape = marks;
        _sectionNote = $"{profile.Length} 个顶点　{obstacles.Length} 处障碍　轨位 {string.Join(" / ", seats.Select(x => $"{x:0.##}"))} mm";
    }
}
