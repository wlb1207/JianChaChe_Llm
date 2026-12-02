using System.Diagnostics;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Presentation;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;

namespace LlmWpfPrototype.ViewModels;

public sealed record WelcomeMemberBrief(
    string RoleTitle,
    string SpecText,
    string StatusBadgeText,
    bool HasWarning,
    string Line1,
    string Line2,
    string StatusBadgeTooltip = "");

public sealed record WelcomeRedlineBadge(
    string Text,
    string Tooltip);

public sealed record WelcomeVehicleKpiItem(
    string Label,
    string Value,
    string SubText,
    string Tooltip,
    string AccentHex);

public sealed record WelcomeVehicleZoneBrief(
    string ZoneKey,
    string ShortTitle,
    string MaterialCode,
    string SpecSummary,
    string Tooltip,
    string AccentHex,
    string SoftBgHex,
    string BorderHex);

public sealed record WelcomeScenarioCardItem(
    string Tag,
    string TagBackgroundHex,
    string TagForegroundHex,
    string Title,
    string Description,
    string Prompt,
    string ActionCue);

public sealed record WelcomeDashboardSnapshot(
    string ProjectName,
    string VersionTag,
    string ModelCodeBadge,
    string VehicleSubtitle,
    string FollowUpNote,
    bool HasFollowUpNote,
    string KbStatusText,
    bool IsKbReady,
    string SolidWorksStatusText,
    bool IsSolidWorksOpened,
    string ApdlStatusText,
    bool IsApdlReady,
    WelcomeMemberBrief UpperChord,
    WelcomeMemberBrief LowerChord,
    IReadOnlyList<string> RedlineItems,
    IReadOnlyList<WelcomeScenarioCardItem> ScenarioCards,
    bool IsApdlRunning = false,
    string KbStatusTooltip = "",
    string SolidWorksStatusTooltip = "",
    string ApdlStatusTooltip = "",
    string KnowledgeFigureGalleryButtonText = "规范图库",
    IReadOnlyList<WelcomeRedlineBadge>? RedlineBadges = null,
    IReadOnlyList<WelcomeVehicleKpiItem>? VehicleKpis = null,
    WelcomeVehicleZoneBrief? TrussZone = null,
    WelcomeVehicleZoneBrief? PortalZone = null,
    WelcomeVehicleZoneBrief? GuardrailZone = null,
    WelcomeVehicleZoneBrief? PlateZone = null,
    bool IsAluminumHeroVisual = false);

public sealed partial class MainViewModel
{
    private WelcomeDashboardSnapshot? _welcomeDashboard;
    private bool _isChatBriefingExpanded;
    private RelayCommand? _toggleChatBriefingCommand;
    private RelayCommand? _previewVehicleLinkageDiagramCommand;
    private RelayCommand? _previewVehicleDeflectionDiagramCommand;
    private RelayCommand? _openKnowledgeFigureGalleryCommand;

    public bool ShowWelcomeDashboard =>
        HasActiveProject &&
        !HasPendingCadConfirmation &&
        ChatMessages.Count <= 1 &&
        ChatMessages.All(m => !m.IsUser);

    public bool ShowChatMessageStream =>
        HasActiveProject && !ShowWelcomeDashboard;

    public bool ShowCompactChatContextBar => ShowChatMessageStream;

    public bool IsChatBriefingExpanded
    {
        get => _isChatBriefingExpanded;
        set
        {
            if (SetProperty(ref _isChatBriefingExpanded, value))
            {
                OnPropertyChanged(nameof(ShowExpandedInlineBriefing));
                OnPropertyChanged(nameof(BriefingToggleButtonText));
            }
        }
    }

    public bool ShowExpandedInlineBriefing => ShowChatMessageStream && IsChatBriefingExpanded;

    public string BriefingToggleButtonText => IsChatBriefingExpanded ? "收起设计简报 ▴" : "展开设计简报 ▾";

    public RelayCommand ToggleChatBriefingCommand => _toggleChatBriefingCommand ??= new RelayCommand(() =>
    {
        if (!IsChatBriefingExpanded)
        {
            _welcomeDashboard = BuildWelcomeDashboardSnapshot();
            OnPropertyChanged(nameof(WelcomeDashboard));
        }

        IsChatBriefingExpanded = !IsChatBriefingExpanded;
    });

    public RelayCommand PreviewVehicleLinkageDiagramCommand => _previewVehicleLinkageDiagramCommand ??= new RelayCommand(() =>
    {
        RagFormattedText.OpenLocalKnowledgeFigurePreview(
            "本车 JC-GD-NG 主桁架弦杆截面与横向红管补偿联动断面图",
            "JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png");
    });

    public RelayCommand PreviewVehicleDeflectionDiagramCommand => _previewVehicleDeflectionDiagramCommand ??= new RelayCommand(() =>
    {
        RagFormattedText.OpenLocalKnowledgeFigurePreview(
            "本车 JC-GD-NG 总体构型、悬臂静挠度与静动载试验总图",
            "JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png");
    });

    public RelayCommand OpenKnowledgeFigureGalleryCommand => _openKnowledgeFigureGalleryCommand ??= new RelayCommand(() =>
    {
        var figures = LocalKnowledgeSearchService.CreateForApplication().DiscoverAllEmbeddedFigures();
        if (figures.Count > 0)
        {
            RagFormattedText.OpenKnowledgeFigureGalleryWindow(figures);
        }
    });

    public string CompactChatContextText
    {
        get
        {
            var dash = WelcomeDashboard;
            var chordSummary = string.Equals(dash.UpperChord.SpecText, dash.LowerChord.SpecText, StringComparison.Ordinal)
                ? $"上/下弦 {dash.UpperChord.SpecText}"
                : $"上 {dash.UpperChord.SpecText} / 下 {dash.LowerChord.SpecText}";
            return $"{dash.ModelCodeBadge}（{dash.ProjectName} · {dash.VersionTag}） · {chordSummary}";
        }
    }

    public string CompactChatContextTooltip
    {
        get
        {
            var dash = WelcomeDashboard;
            return $"{dash.ModelCodeBadge}（{dash.ProjectName} · {dash.VersionTag}） · 上弦杆 {dash.UpperChord.SpecText} / 下弦杆 {dash.LowerChord.SpecText} · {dash.KbStatusText}";
        }
    }

    public WelcomeDashboardSnapshot WelcomeDashboard =>
        _welcomeDashboard ??= BuildWelcomeDashboardSnapshot();

    private void AddWelcomeAnchorMessage(string text)
    {
        ChatMessages.Add(new ChatMessage
        {
            IsUser = false,
            RoleDisplay = "系统",
            Text = text,
            IsSystemWelcomeAnchor = true
        });
    }

    private void RefreshWelcomeDashboard()
    {
        _welcomeDashboard = BuildWelcomeDashboardSnapshot();
        OnPropertyChanged(nameof(WelcomeDashboard));
        OnPropertyChanged(nameof(CompactChatContextText));
        OnPropertyChanged(nameof(CompactChatContextTooltip));
        OnPropertyChanged(nameof(ShowWelcomeDashboard));
        OnPropertyChanged(nameof(ShowChatMessageStream));
        OnPropertyChanged(nameof(ShowCompactChatContextBar));
        OnPropertyChanged(nameof(ShowExpandedInlineBriefing));
        OnPropertyChanged(nameof(ShowWelcomeQuickPrompts));
    }

    private void NotifyWelcomeVisibilityChanged()
    {
        var showDashboard = ShowWelcomeDashboard;
        if (showDashboard)
        {
            _welcomeDashboard = BuildWelcomeDashboardSnapshot();
            OnPropertyChanged(nameof(WelcomeDashboard));
        }

        OnPropertyChanged(nameof(CompactChatContextText));
        OnPropertyChanged(nameof(CompactChatContextTooltip));
        OnPropertyChanged(nameof(ShowWelcomeDashboard));
        OnPropertyChanged(nameof(ShowChatMessageStream));
        OnPropertyChanged(nameof(ShowCompactChatContextBar));
        OnPropertyChanged(nameof(ShowExpandedInlineBriefing));
        OnPropertyChanged(nameof(ShowWelcomeQuickPrompts));
    }

    private WelcomeDashboardSnapshot BuildWelcomeDashboardSnapshot()
    {
        var profile = DesignBoundaryProfileLoader.Load();
        var v = profile.Vehicle;
        var g3811 = profile.GbT3811;
        var g50017 = profile.Gb50017;
        var jtt = profile.JtT1430;

        var active = ActiveProject;
        var projectName = active?.Name ?? "当前设计项目";
        var versionTag = active?.VersionTag ?? "V0";
        var upper = active?.UpperChord ?? MemberSectionSpecRecord.CreateBaseline("upper_chord", "上弦杆");
        var lower = active?.LowerChord ?? MemberSectionSpecRecord.CreateBaseline("lower_chord", "下弦杆");
        var fiveState = active?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var activeTrussMat = VehicleMaterialCatalogService.GetMaterial(fiveState.TrussMaterialCode, v.MaterialGrade);
        var activePortalMat = VehicleMaterialCatalogService.GetMaterial(fiveState.PortalMaterialCode, v.MaterialGrade);
        var activeGuardMat = VehicleMaterialCatalogService.GetMaterial(fiveState.GuardrailMaterialCode, activeTrussMat.Code);
        var activePlateMat = VehicleMaterialCatalogService.GetMaterial(fiveState.EffectivePlateMaterialCode, v.MaterialGrade);
        var activeMatVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            activeTrussMat.Code, activePortalMat.Code, activeGuardMat.Code, activePlateMat.Code);

        var upperEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
            upper.WidthMm, upper.HeightMm, upper.ThicknessMm, DesignBoundaryMemberRole.UpperChord, upper, profile, activeTrussMat);
        var lowerEval = DesignBoundaryEvaluationService.EvaluateMemberSection(
            lower.WidthMm, lower.HeightMm, lower.ThicknessMm, DesignBoundaryMemberRole.LowerChord, lower, profile, activeTrussMat);

        var upperBrief = BuildMemberBrief(
            "上弦杆 · 斜桁架受拉主弦",
            upper,
            upperEval,
            isUpper: true,
            profile);
        var lowerBrief = BuildMemberBrief(
            "下弦杆 · 斜桁架受压主弦",
            lower,
            lowerEval,
            isUpper: false,
            profile);

        var swDiag = _solidWorksService.GetSessionDiagnostics();
        var isModelOpened = swDiag.IsWorkingModelReady;
        var swStatusText = swDiag.State switch
        {
            SolidWorksSessionState.ConnectedWorkingAssembly => "SolidWorks 已打开",
            SolidWorksSessionState.ConnectedDifferentDocument when swDiag.HasOpenWorkingAssemblyInSession => "SolidWorks 已打开",
            SolidWorksSessionState.ConnectedDifferentDocument => "SolidWorks 已打开其他模型",
            SolidWorksSessionState.ProcessRunningComUnavailable => "SolidWorks 已运行 · COM 待重连",
            SolidWorksSessionState.ConnectedNoActiveDocument => "SolidWorks 已打开 · 未加载模型",
            _ => "SolidWorks 未打开"
        };
        var swStatusTooltip = swDiag.State switch
        {
            SolidWorksSessionState.ConnectedWorkingAssembly => $"已连接当前项目工作总装配：{swDiag.ActiveDocumentName}",
            SolidWorksSessionState.ConnectedDifferentDocument when swDiag.HasOpenWorkingAssemblyInSession => "本项目工作总装配已在 SolidWorks 后台打开，执行改模时会自动切回。",
            SolidWorksSessionState.ConnectedDifferentDocument => $"SolidWorks 当前打开的是其他目录模型（{swDiag.ActiveDocumentName}），发送“打开当前模型”即可切换至本项目副本。",
            SolidWorksSessionState.ProcessRunningComUnavailable => swDiag.DetailMessage,
            SolidWorksSessionState.ConnectedNoActiveDocument => "SolidWorks 进程已启动，尚未打开本项目工作总装配；发送“打开当前模型”即可加载。",
            _ => "SolidWorks 当前未启动（工作区已配置就绪，发送“打开当前模型”即可自动启动并打开本项目副本）。"
        };

        var isApdlConfigured = IsConfiguredAnsysLauncherAvailable();
        var isApdlRunning = IsAnsysApdlProcessRunning();
        var apdlStatusText = isApdlRunning
            ? "ANSYS APDL 运行中"
            : isApdlConfigured
                ? "ANSYS APDL 未打开"
                : "ANSYS APDL 未配置";
        var apdlStatusTooltip = isApdlRunning
            ? "检测到本机 ANSYS / APDL 进程正在运行。"
            : isApdlConfigured
                ? "本机已配置 ANSYS APDL 启动器与批处理求解器，当前未启动；发送“打开 APDL”即可打开。"
                : "尚未在配置中找到可用的 ANSYS APDL 启动器路径。";

        var kbSearchService = LocalKnowledgeSearchService.CreateForApplication();
        var kbSummary = kbSearchService.BuildKnowledgeBaseCatalogSummary();
        var isKbReady = !kbSummary.StartsWith("未检测到", StringComparison.Ordinal);
        var kbBadgeText = FormatCompactKbBadge(kbSummary, isKbReady);

        var isAlTruss = activeTrussMat.IsAluminum;
        var cantDivisor = isAlTruss ? 250m : jtt.SteelCantileverDeflectionDivisor;
        var cantileverLimit = Math.Round((decimal)activeMatVal.CantileverLiveDeflectionLimitMm, 1, MidpointRounding.AwayFromZero);
        var allowableComboA = (decimal)activeTrussMat.ConservativeComboAMpa;
        var epsKRaw = (decimal)Math.Sqrt((double)(g50017.EpsilonKReferenceFyMpa / Math.Max(1m, (decimal)activeTrussMat.YieldStrengthMpa)));
        var axialRatioLimit = Math.Round(g50017.AxialCompressionLocalStabilityFactor * epsKRaw, 1, MidpointRounding.AwayFromZero);

        var redlineBadges = new WelcomeRedlineBadge[]
        {
            new(
                Text: $"悬臂静挠度 ≤ {cantileverLimit:0.#} mm（JT/T 1430）",
                Tooltip: $"依据《桥梁检测车》{jtt.StandardCode} 表 3：两侧悬臂长 L' = {v.CantileverLengthMm:0} mm，{(isAlTruss ? "铝合金主结构按 L'/250" : "钢结构按 L'/400")} 控制满载静挠度限值 ≤ {cantileverLimit:0.#} mm。"),
            new(
                Text: isAlTruss
                    ? $"{activeTrussMat.Code} 焊态许用 ≤ {allowableComboA:0.#} MPa（GB 50429）"
                    : $"{activeTrussMat.Code} 许用应力 ≤ {allowableComboA:0.#} MPa（GB/T 3811）",
                Tooltip: isAlTruss
                    ? $"依据《铝合金结构设计规范》GB 50429—2007：主桁架选用 {activeTrussMat.Code}，考虑焊接热影响区（HAZ）折减后，基本工作组合（组合 A）保守许用应力 ≤ {allowableComboA:0.#} MPa。"
                    : $"依据《起重机设计规范》{g3811.StandardCode} 表 22（组合 A）：主桁架选用 {activeTrussMat.Code}（屈服强度 {activeTrussMat.YieldStrengthMpa:0.#} MPa），保守许用应力 ≤ {allowableComboA:0.#} MPa。"),
            new(
                Text: isAlTruss
                    ? $"铝型材最小壁厚 ≥ {activeTrussMat.MinWallModerateMm:0.#} mm（GB 50429）"
                    : $"闭口管最小壁厚 ≥ {activeTrussMat.MinWallModerateMm:0.#} mm（GB/T 3811）",
                Tooltip: isAlTruss
                    ? $"依据铝合金焊接结构构造要求（GB 50429）：主要受力闭口铝型材最小壁厚不得小于 {activeTrussMat.MinWallModerateMm:0.#} mm，以防焊穿与局部压屈。"
                    : $"依据《起重机设计规范》{g3811.StandardCode} 表 34：中等腐蚀服役条件下，闭口方矩管主要受力构件最小壁厚不得小于 {activeTrussMat.MinWallModerateMm:0.#} mm。"),
            new(
                Text: $"截面宽厚比 ≤ {axialRatioLimit:0.#}（GB 50017）",
                Tooltip: $"依据《钢结构设计标准》{g50017.StandardCode} 第 7.3.1 条：受压箱形/方矩管板件局部稳定限值 b₀/t ≤ 40εk = {axialRatioLimit:0.#}（当前主桁架屈服强度 fy = {activeTrussMat.YieldStrengthMpa:0.#} MPa）。")
        };

        var redlines = redlineBadges.Select(b => b.Text).ToArray();

        var isUniformMaterial =
            string.Equals(activeTrussMat.Code, activePortalMat.Code, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(activeTrussMat.Code, activeGuardMat.Code, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(activeTrussMat.Code, activePlateMat.Code, StringComparison.OrdinalIgnoreCase);

        var subtitleMaterialTag =
            string.Equals(activeTrussMat.Code, activePortalMat.Code, StringComparison.OrdinalIgnoreCase) &&
            string.Equals(activeTrussMat.Code, activePlateMat.Code, StringComparison.OrdinalIgnoreCase)
                ? activeTrussMat.Code
                : $"{activeTrussMat.Code}架 / {activePortalMat.Code}门 / {activePlateMat.Code}板";

        var kpiMaterialValue = isUniformMaterial
            ? (string.Equals(activeTrussMat.Code, "Q355B", StringComparison.OrdinalIgnoreCase) ? "全钢 Q355B" : $"全车 {activeTrussMat.Code}")
            : $"{activeTrussMat.Code} + {activePortalMat.Code}";
        var kpiMaterialSub = isUniformMaterial
            ? (activeTrussMat.IsAluminum ? "全铝轻量化方案" : "四部位统一牌号")
            : $"架{activeTrussMat.Code} · 门{activePortalMat.Code} · 板{activePlateMat.Code}";

        // 结构主体重 KPI：优先展示与当前用材匹配的 SolidWorks 3D 实体实测结构重，其次 ANSYS 实算，最后按 SW 实测四部位密度折算估算（明确不含驱动电机与锂电池）
        string kpiMassValue;
        string kpiMassSub;
        string kpiMassTooltip;
        var swSync = active?.LastSolidWorksMaterialSync;
        var latestSim = active?.FiveDomainSimulations.LastOrDefault();
        if (swSync is not null && swSync.AssemblyMassKg > 0 && swSync.MatchesState(fiveState))
        {
            kpiMassValue = $"{swSync.AssemblyMassKg:0.0} kg";
            kpiMassSub = "SW 实体实测 · 不含机电";
            var zoneLines = swSync.ZoneBreakdown.Count > 0
                ? "\n" + string.Join("\n", swSync.ZoneBreakdown.Select(z => $"• {z.ZoneDisplayName}（{z.MaterialCode}）：{z.TotalMassKg:0.0} kg（{z.InstanceCount} 实例）"))
                : string.Empty;
            kpiMassTooltip =
                $"SolidWorks 三维总装实测结构主体重：{swSync.AssemblyMassKg:0.0} kg，质心 {swSync.CenterOfMassText}（已同步 {swSync.UpdatedPartCount}/{swSync.TotalUniqueParts} 件 / {swSync.TotalActiveInstances} 实例）。{zoneLines}\n" +
                $"口径说明：该质量为三维金属结构主体净重，不含 4 套电动驱动机构、手摇锁紧与锂电池电气系统（原图 JC4.2.0 铝桁架方案含机电整机标称自重 4500 kg）。";
        }
        else if (latestSim is not null && (latestSim.MassVehicleKg > 0 || latestSim.MassTotalKg > 0) &&
                 string.Equals(latestSim.Parameters.TrussMaterialCode, fiveState.TrussMaterialCode, StringComparison.OrdinalIgnoreCase) &&
                 string.Equals(latestSim.Parameters.PortalMaterialCode, fiveState.PortalMaterialCode, StringComparison.OrdinalIgnoreCase) &&
                 string.Equals(latestSim.Parameters.EffectivePlateMaterialCode, fiveState.EffectivePlateMaterialCode, StringComparison.OrdinalIgnoreCase))
        {
            var simMass = latestSim.MassVehicleKg > 0 ? latestSim.MassVehicleKg : latestSim.MassTotalKg;
            kpiMassValue = $"{simMass:0.0} kg";
            kpiMassSub = latestSim.MassVehicleKg > 0 ? "ANSYS 骨架实算 · 不含机电" : "ANSYS 主结构实算";
            kpiMassTooltip =
                $"最近一次 ANSYS 同材质有限元实算结构重：{simMass:0.0} kg（悬挂主结构 {latestSim.MassTotalKg:0.0} kg，较母型变化 {latestSim.DeltaMassKg:+0.0;-0.0;0.0} kg）。\n" +
                $"口径说明：不含驱动电机、锂电池及电气系统；在「分部位调材」面板同步 SolidWorks 材质后将自动更新为实体总装实测值。";
        }
        else
        {
            // 以母型全钢 Q355B SolidWorks 2018 实测四部位质量基准（总装结构主体 6534.6 kg = 桁架 4353.8 + 门架 739.6 + 护栏 321.0 + 走道板 1117.0 + 五金 3.2）按密度折算估算
            var estTruss = 4353.8 * activeTrussMat.DensityRatioVsSteel;
            var estPortal = 739.6 * activePortalMat.DensityRatioVsSteel;
            var estGuard = 321.0 * activeGuardMat.DensityRatioVsSteel;
            var estPlate = 1117.0 * activePlateMat.DensityRatioVsSteel;
            var estTotal = estTruss + estPortal + estGuard + estPlate + 3.2;
            kpiMassValue = $"约 {estTotal:0} kg";
            kpiMassSub = "三维结构 · 不含机电";
            kpiMassTooltip =
                $"基于本机 SolidWorks 2018 三维总装实测基准（113 件 / 714 实例，全钢 Q355B 实测 6534.6 kg；铝架+钢门架实测 2739.6 kg）按当前四部位密度折算：约 {estTotal:0.0} kg：\n" +
                $"• 主承重桁架与端塔（{activeTrussMat.Code}）：约 {estTruss:0.0} kg\n" +
                $"• 顶部轨道门架（{activePortalMat.Code}）：约 {estPortal:0.0} kg\n" +
                $"• 安全防护栏杆（{activeGuardMat.Code}）：约 {estGuard:0.0} kg\n" +
                $"• 走道踩踏花纹板（{activePlateMat.Code}）：约 {estPlate:0.0} kg\n" +
                $"口径说明：此数值为金属结构主体净重（不含驱动机构、锁紧与锂电池电气系统；原图 JC4.2.0 铝车含机电整机标称自重 4500 kg）。点击「分部位调材 → 同步材质并重算总重」可实测最新三维总重。";
        }

        var midLoadKg = Math.Round(fiveState.RatedLiveLoadKg * 0.5, 0, MidpointRounding.AwayFromZero);
        var endLoadKg = Math.Round(fiveState.RatedLiveLoadKg * 0.25, 0, MidpointRounding.AwayFromZero);

        var vehicleKpis = new WelcomeVehicleKpiItem[]
        {
            new(
                Label: "总体尺度",
                Value: $"{v.TotalSpanMm / 1000m:0.00} m",
                SubText: $"两侧 {v.CantileverLengthMm / 1000m:0.00} m 悬臂",
                Tooltip: $"依据总图 JC4.2.0：U 型 32° 斜桁架总跨 {v.TotalSpanMm / 1000m:0.00} m、总高 {v.TotalHeightMm / 1000m:0.00} m，门架轨距 {v.GantryRailCenterSpacingMm / 1000m:0.00} m，两侧对称悬臂各 {v.CantileverLengthMm / 1000m:0.00} m；作业通道净宽 {upperEval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm；当前主桁架上弦 {upper.SpecText} mm / 下弦 {lower.SpecText} mm。",
                AccentHex: "#FF0284C7"),
            new(
                Label: "额定载重",
                Value: $"{fiveState.RatedLiveLoadKg:0} kg",
                SubText: $"中 {midLoadKg:0} + 两端各 {endLoadKg:0} kg",
                Tooltip: $"依据原厂总图 JC4.2.0 技术参数表：最大工作活载 ≤ {fiveState.RatedLiveLoadKg:0} kg（分散布置：中部水平段 ≤ {midLoadKg:0} kg，左右悬臂端各 ≤ {endLoadKg:0} kg；高于 JT/T 1430 最低 15 kN 要求）。\n复核覆盖 1.0× 满载、6 级抗风、1.25× 动载（{fiveState.RatedLiveLoadKg * 1.25:0} kg）及 1.5× 静载（{fiveState.RatedLiveLoadKg * 1.5:0} kg）。",
                AccentHex: "#FF059669"),
            new(
                Label: "当前用材",
                Value: kpiMaterialValue,
                SubText: kpiMaterialSub,
                Tooltip:
                    $"四部位实时材料配置：\n" +
                    $"• 主承重桁架与端塔：{activeTrussMat.Code}（{activeTrussMat.StandardRef}）\n" +
                    $"• 顶部轨道门架：{activePortalMat.Code}（{activePortalMat.StandardRef}）\n" +
                    $"• 安全防护栏杆：{activeGuardMat.Code}（{activeGuardMat.StandardRef}）\n" +
                    $"• 走道踩踏花纹板：{activePlateMat.Code}（{activePlateMat.StandardRef}）\n" +
                    $"可在下方一键切换推荐方案，或点击左侧三维示意图进入精细选材。",
                AccentHex: "#FF6366F1"),
            new(
                Label: "结构主体重",
                Value: kpiMassValue,
                SubText: kpiMassSub,
                Tooltip: kpiMassTooltip,
                AccentHex: "#FFD97706")
        };

        var trussZone = new WelcomeVehicleZoneBrief(
            ZoneKey: "Truss",
            ShortTitle: "主桁架与端塔",
            MaterialCode: activeTrussMat.Code,
            SpecSummary: $"上 {upper.SpecText} · 下 {lower.SpecText}",
            Tooltip:
                $"【① 主承重桁架与端塔】\n" +
                $"• 当前材料：{activeTrussMat.Code}（{activeTrussMat.DisplayName}，{activeTrussMat.StandardRef}）\n" +
                $"• 主弦截面：上弦杆 {upper.SpecText} mm（{upperBrief.StatusBadgeText}） · 下弦杆 {lower.SpecText} mm（{lowerBrief.StatusBadgeText}）\n" +
                $"• 配套构件：端柱壁厚 {fiveState.Col70T:0.#} mm · 腹杆壁厚 {fiveState.WebT:0.#} mm · 端塔/爬梯壁厚 {fiveState.TowerT:0.#} mm\n" +
                $"• 通道联动：横向补偿红管 {upperEval.Mechanics.LinkedUpperRedTubeLengthMm:0.#} mm · 净宽 {upperEval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm\n" +
                $"点击可打开右侧「分部位用材配置」面板调整材质或同步 SolidWorks 总重。",
            AccentHex: "#FF0284C7",
            SoftBgHex: "#FFF0F9FF",
            BorderHex: "#FF7DD3FC");

        var portalZone = new WelcomeVehicleZoneBrief(
            ZoneKey: "Portal",
            ShortTitle: "顶部轨道门架",
            MaterialCode: activePortalMat.Code,
            SpecSummary: $"H150 翼缘 {fiveState.PortalTf:0.#} / 腹板 {fiveState.PortalTw:0.#} mm",
            Tooltip:
                $"【② 顶部轨道门架（走行机构）】\n" +
                $"• 当前材料：{activePortalMat.Code}（{activePortalMat.DisplayName}，{activePortalMat.StandardRef}）\n" +
                $"• 门架主梁：H150 型钢（翼缘 {fiveState.PortalTf:0.#} mm / 腹板 {fiveState.PortalTw:0.#} mm），对接法兰厚 {fiveState.FlangeT:0.#} mm\n" +
                $"• 受力特征：悬挂于桥底固定轨道，直接承受整车轮轨接触集中载荷与防脱轨力矩，建议保持钢材体系。\n" +
                $"点击可打开右侧「分部位用材配置」面板调整材质。",
            AccentHex: "#FFB45309",
            SoftBgHex: "#FFFFFBEB",
            BorderHex: "#FFFCD34D");

        var guardrailZone = new WelcomeVehicleZoneBrief(
            ZoneKey: "Guardrail",
            ShortTitle: "安全防护栏杆",
            MaterialCode: activeGuardMat.Code,
            SpecSummary: $"护栏壁厚 {fiveState.GuardrailT:0.#} mm",
            Tooltip:
                $"【③ 安全防护栏杆】\n" +
                $"• 当前材料：{activeGuardMat.Code}（{activeGuardMat.DisplayName}，{activeGuardMat.StandardRef}）\n" +
                $"• 管壁参数：护栏管壁厚 {fiveState.GuardrailT:0.#} mm（按 GB/T 3811 防护栏杆水平静载校核）\n" +
                $"• 受力特征：辅助安全围护构件，非主承重件，适合在减重或耐蚀方案中协同优化。\n" +
                $"点击可打开右侧「分部位用材配置」面板调整材质。",
            AccentHex: "#FF047857",
            SoftBgHex: "#FFECFDF5",
            BorderHex: "#FF6EE7B7");

        var plateZone = new WelcomeVehicleZoneBrief(
            ZoneKey: "Plate",
            ShortTitle: "走道花纹板",
            MaterialCode: activePlateMat.Code,
            SpecSummary: $"中跨 {fiveState.PlateMidT:0.#} / 斜段 {fiveState.PlateIncT:0.#} mm",
            Tooltip:
                $"【④ 走道踩踏花纹板】\n" +
                $"• 当前材料：{activePlateMat.Code}（{activePlateMat.DisplayName}，{activePlateMat.StandardRef}）\n" +
                $"• 板厚参数：中跨走道板 {fiveState.PlateMidT:0.#} mm · 斜段走道板 {fiveState.PlateIncT:0.#} mm\n" +
                $"• 受力特征：作业人员及设备承重面，更换铝合金花纹板可在不影响主桁架焊接体系下直接显著减重。\n" +
                $"点击可打开右侧「分部位用材配置」面板调整材质。",
            AccentHex: "#FF4F46E5",
            SoftBgHex: "#FFEEF2FF",
            BorderHex: "#FFA5B4FC");

        var hasFollowUpNote = active is not null && (active.CurrentVersionNumber > 0 || active.Conversations.Count > 1);
        var followUpNote = string.Empty;
        if (active is not null && active.CurrentVersionNumber > 0)
        {
            var latestSummary = active.VersionHistory.LastOrDefault()?.Summary;
            followUpNote = string.IsNullOrWhiteSpace(latestSummary)
                ? $"当前项目已迭代至 {versionTag}（上弦杆 {upper.SpecText} mm · 下弦杆 {lower.SpecText} mm），可继续优化截面或进入仿真复核。"
                : $"当前项目已迭代至 {versionTag}（最近记录：{latestSummary}），已自动继承最新三维截面与规范边界状态。";
        }
        else if (active is not null && active.Conversations.Count > 1)
        {
            followUpNote = $"已在项目【{projectName}】下开启新跟进对话，当前模型与项目记忆已自动衔接。";
        }

        var scenarioCards = BuildScenarioCards(active, upper, lower, isModelOpened, isApdlConfigured, isApdlRunning);

        var figureCount = LocalKnowledgeSearchService.CreateForApplication().DiscoverAllEmbeddedFigures().Count;
        var galleryBtnText = figureCount > 0 ? $"规范图库 ({figureCount})" : "规范图库";

        return new WelcomeDashboardSnapshot(
            ProjectName: projectName,
            VersionTag: versionTag,
            ModelCodeBadge: v.VehicleName,
            VehicleSubtitle: $"行业标准分类（{jtt.StandardCode}）：{v.StandardModelCode}（{v.StandardModelDescription}） · 总跨 {v.TotalSpanMm / 1000m:0.00} m · 两侧 {v.CantileverLengthMm / 1000m:0.00} m 大悬臂 · {subtitleMaterialTag}",
            FollowUpNote: followUpNote,
            HasFollowUpNote: hasFollowUpNote,
            KbStatusText: kbBadgeText,
            IsKbReady: isKbReady,
            SolidWorksStatusText: swStatusText,
            IsSolidWorksOpened: isModelOpened,
            ApdlStatusText: apdlStatusText,
            IsApdlReady: isApdlConfigured,
            UpperChord: upperBrief,
            LowerChord: lowerBrief,
            RedlineItems: redlines,
            ScenarioCards: scenarioCards,
            IsApdlRunning: isApdlRunning,
            KbStatusTooltip: kbSummary,
            SolidWorksStatusTooltip: swStatusTooltip,
            ApdlStatusTooltip: apdlStatusTooltip,
            KnowledgeFigureGalleryButtonText: galleryBtnText,
            RedlineBadges: redlineBadges,
            VehicleKpis: vehicleKpis,
            TrussZone: trussZone,
            PortalZone: portalZone,
            GuardrailZone: guardrailZone,
            PlateZone: plateZone,
            IsAluminumHeroVisual: isAlTruss);
    }

    private static bool IsAnsysApdlProcessRunning()
    {
        try
        {
            foreach (var proc in Process.GetProcesses())
            {
                try
                {
                    if (Services.Simulation.AnsysInstallationDetector.IsAnsysProcessName(proc.ProcessName))
                    {
                        return true;
                    }
                }
                finally
                {
                    proc.Dispose();
                }
            }
        }
        catch
        {
        }

        return false;
    }

    private static WelcomeMemberBrief BuildMemberBrief(
        string roleTitle,
        MemberSectionSpecRecord spec,
        DesignBoundaryEvaluationResult eval,
        bool isUpper,
        DesignBoundaryProfile profile)
    {
        var g3811 = profile.GbT3811;
        var g50017 = profile.Gb50017;
        var jtt = profile.JtT1430;

        var badge = !eval.Mechanics.IsGeometryValid
            ? "几何异常"
            : eval.HasBoundaryWarning
                ? "壁厚 / 宽厚比有风险"
                : "壁厚 / 宽厚比合格";

        var badgeTooltip = !eval.Mechanics.IsGeometryValid
            ? "当前截面几何参数无效，请核对壁厚与外廓尺寸。"
            : $"壁厚核对（{g3811.StandardCode} 表34 中等腐蚀 ≥ {g3811.ClosedSectionMinWallModerateMm:0.#} mm）：{eval.CorrosionWallSummary}\n"
              + $"宽厚比与节点核对（{g50017.StandardCode} 表3.5.1 / 7.3.1 / 13.1.2）：{eval.WidthThicknessSummary}";

        var line1 = isUpper
            ? $"横向联动红管 {eval.Mechanics.LinkedUpperRedTubeLengthMm:0.#} mm · 水平通道净宽 {eval.Mechanics.EffectiveHorizontalWalkwayWidthMm:0.#} mm（{jtt.StandardCode} 表2）"
            : $"大悬臂受压控制 · 容许长细比 λ ≤ {g3811.ChordCompressionMaxSlenderness}（{g3811.StandardCode} 表28）";

        var line2 = isUpper
            ? $"净宽厚比 b₀/t = {eval.NetFlatWidthThicknessRatio:0.#}（{g50017.StandardCode} {eval.SectionWidthThicknessClass}）· 回转半径 r_min = {eval.MinGyrationRadiusMm:0.0} mm"
            : $"净宽厚比 b₀/t = {eval.NetFlatWidthThicknessRatio:0.#}（{g50017.StandardCode} {eval.SectionWidthThicknessClass}）· 外缘 b/t = {eval.OuterWidthThicknessRatio:0.#}（{g50017.StandardCode} 13.1.2）";

        return new WelcomeMemberBrief(
            RoleTitle: roleTitle,
            SpecText: $"{spec.SpecText} mm",
            StatusBadgeText: badge,
            HasWarning: eval.HasBoundaryWarning,
            Line1: line1,
            Line2: line2,
            StatusBadgeTooltip: badgeTooltip);
    }

    private static IReadOnlyList<WelcomeScenarioCardItem> BuildScenarioCards(
        DesignProjectRecord? active,
        MemberSectionSpecRecord upper,
        MemberSectionSpecRecord lower,
        bool isModelOpened,
        bool isApdlConfigured,
        bool isApdlRunning)
    {
        var isIterated = active is not null && active.CurrentVersionNumber > 0;

        // 左上：设计方案评估（整车多目标结构设计，覆盖提载/提刚/减重/严寒耐蚀，用户无需记零件名或毫米数）
        var consultTitle = isIterated ? "延续当前版本开展整车多目标优化" : "整车多目标结构方案设计";
        var consultDesc = isIterated
            ? $"结合当前 {active!.VersionTag} 实时截面（上 {upper.SpecText} / 下 {lower.SpecText}），输出提载/提刚/减重梯度方案与边界分析"
            : "直接提工程目标（提载升级 / 提刚抗风 / 轻量化减重 / 严寒沿海耐蚀），自动匹配规范红线与整车零干涉优化方案";
        var consultPrompt = isIterated
            ? $"结合我当前模型 {active!.VersionTag}（上弦杆 {upper.SpecText} mm、下弦杆 {lower.SpecText} mm），下一步兼顾刚度、强度与重量的整车优化怎么改更稳妥？有哪些结构边界与反事实排除建议？"
            : "结合当前选定的材料和结构，帮我从提载升级、提刚抗风和减重三个角度分析这台检查车有哪些稳妥的优化方案？";

        // 右上：SolidWorks 三维协同（整车 8 大结构域联动改模 + 全车材质与总重/质心回写）
        var cadTitle = isModelOpened ? "执行三维联动改模与材质总重同步" : "打开当前 SolidWorks 工作模型";
        var cadDesc = isModelOpened
            ? "三维工作副本已就绪，支持一键联动修改主桁架、门架、走道板、护栏与法兰尺寸，并回写全车国标材质与实测总重"
            : "自动准备隔离工作副本并在 SolidWorks 中打开总装配体，支持整车多部位零干涉改模、国标材质回写与总重质心实测";
        var cadPrompt = isModelOpened ? "查询可编辑参数" : "打开当前模型";
        var cadActionCue = isModelOpened ? "点击查看可编辑构件 →" : "点击执行：打开当前模型 →";

        // 右下：ANSYS APDL 四维全工况实算（紧跟当前所选材料与尺寸，不硬编码纯钢或轻量化）
        var simCanLaunch = isApdlConfigured && !isApdlRunning;
        var simTitle = simCanLaunch ? "本机 ANSYS 四维全工况实算核验" : "梳理本车仿真工况与验收红线";
        var simDesc = simCanLaunch
            ? "基于当前选定材料与尺寸，自动完成满载、6级抗风、动静载、12阶预应力模态与疲劳校核，回传云图与合规结论"
            : "汇总额定工作、6 级抗风、1.25 倍动载、1.5 倍静载、模态与疲劳边界条件及 APDL 校核要点";
        var simPrompt = simCanLaunch
            ? "用本地 ANSYS 对当前方案做强度刚度、前12阶预应力模态与 E4 疲劳全套实算"
            : "结合我当前模型与已挂载规范，帮我梳理 ANSYS APDL 有限元校核需要设置的工况、载荷边界和验收判据";
        var simActionCue = simCanLaunch ? "点击启动当前方案四维实算 →" : "点击整理仿真工况 →";

        return
        [
            new WelcomeScenarioCardItem(
                Tag: "多目标结构设计",
                TagBackgroundHex: "#FFE0F2FE",
                TagForegroundHex: "#FF0369A1",
                Title: consultTitle,
                Description: consultDesc,
                Prompt: consultPrompt,
                ActionCue: "点击由大模型实时推演方案 →"),
            new WelcomeScenarioCardItem(
                Tag: "SolidWorks 建模与材质",
                TagBackgroundHex: "#FFECFDF5",
                TagForegroundHex: "#FF047857",
                Title: cadTitle,
                Description: cadDesc,
                Prompt: cadPrompt,
                ActionCue: cadActionCue),
            new WelcomeScenarioCardItem(
                Tag: "多规范公式溯源",
                TagBackgroundHex: "#FFEEF2FF",
                TagForegroundHex: "#FF4338CA",
                Title: "跨规范查证公式与核心限值",
                Description: "检索桥梁检查车、起重机、钢结构与焊接相关国家/行业标准的核心条文、计算公式与构造参考图",
                Prompt: "对比 JT/T 1430-2022 与 GB/T 3811-2008 对桥梁检查车悬臂静挠度、桁架弦杆长细比及许用应力的规定",
                ActionCue: "点击检索多规范原文 →"),
            new WelcomeScenarioCardItem(
                Tag: "ANSYS 四维仿真",
                TagBackgroundHex: "#FFFFFBEB",
                TagForegroundHex: "#FFB45309",
                Title: simTitle,
                Description: simDesc,
                Prompt: simPrompt,
                ActionCue: simActionCue)
        ];
    }

    private static string FormatCompactKbBadge(string catalogSummary, bool isReady)
    {
        if (!isReady)
        {
            return "规范知识库待检测";
        }

        var countMatches = Regex.Matches(catalogSummary, @"(\d+)\s*项");
        var totalRules = 0;
        foreach (Match m in countMatches)
        {
            if (int.TryParse(m.Groups[1].Value, out var n))
            {
                totalRules += n;
            }
        }

        var packCount = Math.Max(1, countMatches.Count);
        return totalRules > 0
            ? $"{packCount} 本规范已挂载（{totalRules} 项）"
            : "多标准规范知识库已挂载";
    }
}
