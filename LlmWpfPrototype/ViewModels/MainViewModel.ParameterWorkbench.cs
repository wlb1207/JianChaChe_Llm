using System.Globalization;
using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.ViewModels;

public sealed record SchemeComparisonRowItem(
    string Title,
    string SourceBadge,
    string MaterialShort,
    string MassText,
    string DeltaMassText,
    string CostText,
    string Lc2Text,
    string Lc7WalkwayText,
    string SafetyText,
    string VerdictText,
    bool IsCompliant,
    FiveDomainParameterTarget Target,
    string VerdictFgHex = "#FF15803D",
    string CardTooltip = "");

public sealed partial class MainViewModel
{
    private bool _isParameterWorkbenchExpanded;
    private bool _suppressParameterWorkbenchCalc;

    private bool _isUpperRectangularMode;
    private decimal _draftUpperOuterMm = 70m;
    private decimal _draftUpperHeightMm = 70m;
    private decimal _draftUpperWallMm = 5.0m;

    private bool _isLowerRectangularMode;
    private decimal _draftLowerOuterMm = 70m;
    private decimal _draftLowerHeightMm = 70m;
    private decimal _draftLowerWallMm = 5.0m;

    private decimal _draftCol70WallMm = 5.0m;
    private decimal _draftWebWallMm = 5.0m;
    private decimal _draftTowerWallMm = 5.0m;
    private decimal _draftPortalTfMm = 7.0m;
    private decimal _draftPortalTwMm = 10.0m;

    private bool _isPlateSplitMode;
    private decimal _draftPlateThickMm = 4.0m;
    private decimal _draftPlateMidThickMm = 4.0m;
    private decimal _draftPlateIncThickMm = 4.0m;
    private decimal _draftPlateKickThickMm = 4.0m;

    private decimal _draftGuardrailOuterMm = 30.0m;
    private decimal _draftGuardrailWallMm = 3.0m;
    private decimal _draftFlangeThickMm = 20.0m;
    private double _draftRatedLiveLoadKg = 1600.0;

    private string _draftCorrosionLevel = "Moderate";
    private string _draftFatigueWorkClass = "E4";
    private double _draftWindPressurePa = 125.0;
    private bool _isStandardCatalogLocked = true;

    public RelayCommand ToggleParameterWorkbenchCommand { get; private set; } = null!;
    public RelayCommand OpenParameterWorkbenchCommand { get; private set; } = null!;
    public RelayCommand ResetParameterDraftToBaselineCommand { get; private set; } = null!;
    public RelayCommand SyncParameterDraftFromProjectCommand { get; private set; } = null!;
    public RelayCommand<string> ApplyDimensionPresetCommand { get; private set; } = null!;
    public RelayCommand<string> AdjustParameterStepCommand { get; private set; } = null!;
    public RelayCommand<string> SetUpperSectionModeCommand { get; private set; } = null!;
    public RelayCommand<string> SetLowerSectionModeCommand { get; private set; } = null!;
    public RelayCommand<string> SetPlateSplitModeCommand { get; private set; } = null!;
    public RelayCommand<string> SetCorrosionLevelCommand { get; private set; } = null!;
    public RelayCommand<string> SetFatigueWorkClassCommand { get; private set; } = null!;
    public RelayCommand<string> SetWindPressureCommand { get; private set; } = null!;
    public RelayCommand AutoOptimizeWalkwayThicknessCommand { get; private set; } = null!;
    public RelayCommand SnapDraftToGbT6728Command { get; private set; } = null!;
    public RelayCommand<SchemeComparisonRowItem> LoadSchemeComparisonRowCommand { get; private set; } = null!;
    public AsyncRelayCommand RunAnsysWithDraftParametersCommand { get; private set; } = null!;
    public AsyncRelayCommand ProposeSolidWorksWithDraftParametersCommand { get; private set; } = null!;

    public bool IsParameterWorkbenchExpanded
    {
        get => _isParameterWorkbenchExpanded;
        set
        {
            if (SetProperty(ref _isParameterWorkbenchExpanded, value) && value)
            {
                if (IsMaterialConfigPanelExpanded) IsMaterialConfigPanelExpanded = false;
                if (IsReleasePanelExpanded) IsReleasePanelExpanded = false;
                if (IsSideChatPanelExpanded) IsSideChatPanelExpanded = false;
                if (IsDatabaseCenterPanelExpanded) IsDatabaseCenterPanelExpanded = false;
                if (IsCrossSectionPanelExpanded) IsCrossSectionPanelExpanded = false;
                SyncParameterDraftFromActiveProject();
            }
        }
    }

    // ==================== G1 / G2 Square <-> Rectangular Mode Properties ====================

    public bool IsUpperRectangularMode
    {
        get => _isUpperRectangularMode;
        set
        {
            if (SetProperty(ref _isUpperRectangularMode, value))
            {
                if (!value && _draftUpperHeightMm != _draftUpperOuterMm)
                {
                    _draftUpperHeightMm = _draftUpperOuterMm;
                    OnPropertyChanged(nameof(DraftUpperHeightMm));
                }
                OnPropertyChanged(nameof(IsUpperSquareMode));
                OnPropertyChanged(nameof(UpperOuterWidthLabel));
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public bool IsUpperSquareMode => !_isUpperRectangularMode;

    public string UpperOuterWidthLabel => _isUpperRectangularMode ? "横向宽 B（70~100）" : "方管边长 B（60~100）";

    public decimal DraftUpperOuterMm
    {
        get => _draftUpperOuterMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 50m, 110m);
            if (SetProperty(ref _draftUpperOuterMm, clamped))
            {
                if (!_isUpperRectangularMode && _draftUpperHeightMm != clamped)
                {
                    _draftUpperHeightMm = clamped;
                    OnPropertyChanged(nameof(DraftUpperHeightMm));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public decimal DraftUpperHeightMm
    {
        get => _draftUpperHeightMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 50m, 110m);
            if (SetProperty(ref _draftUpperHeightMm, clamped))
            {
                if (clamped != _draftUpperOuterMm && !_isUpperRectangularMode)
                {
                    _isUpperRectangularMode = true;
                    OnPropertyChanged(nameof(IsUpperRectangularMode));
                    OnPropertyChanged(nameof(IsUpperSquareMode));
                    OnPropertyChanged(nameof(UpperOuterWidthLabel));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    private decimal EffectiveUpperHeightMm => _isUpperRectangularMode ? _draftUpperHeightMm : _draftUpperOuterMm;

    public decimal DraftUpperWallMm
    {
        get => _draftUpperWallMm;
        set { if (SetProperty(ref _draftUpperWallMm, Math.Clamp(Math.Round(value, 1), 2.0m, 10.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public bool IsLowerRectangularMode
    {
        get => _isLowerRectangularMode;
        set
        {
            if (SetProperty(ref _isLowerRectangularMode, value))
            {
                if (!value && _draftLowerHeightMm != _draftLowerOuterMm)
                {
                    _draftLowerHeightMm = _draftLowerOuterMm;
                    OnPropertyChanged(nameof(DraftLowerHeightMm));
                }
                OnPropertyChanged(nameof(IsLowerSquareMode));
                OnPropertyChanged(nameof(LowerOuterWidthLabel));
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public bool IsLowerSquareMode => !_isLowerRectangularMode;

    public string LowerOuterWidthLabel => _isLowerRectangularMode ? "横向宽 B（70~100）" : "方管边长 B（60~100）";

    public decimal DraftLowerOuterMm
    {
        get => _draftLowerOuterMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 50m, 110m);
            if (SetProperty(ref _draftLowerOuterMm, clamped))
            {
                if (!_isLowerRectangularMode && _draftLowerHeightMm != clamped)
                {
                    _draftLowerHeightMm = clamped;
                    OnPropertyChanged(nameof(DraftLowerHeightMm));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public decimal DraftLowerHeightMm
    {
        get => _draftLowerHeightMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 50m, 110m);
            if (SetProperty(ref _draftLowerHeightMm, clamped))
            {
                if (clamped != _draftLowerOuterMm && !_isLowerRectangularMode)
                {
                    _isLowerRectangularMode = true;
                    OnPropertyChanged(nameof(IsLowerRectangularMode));
                    OnPropertyChanged(nameof(IsLowerSquareMode));
                    OnPropertyChanged(nameof(LowerOuterWidthLabel));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    private decimal EffectiveLowerHeightMm => _isLowerRectangularMode ? _draftLowerHeightMm : _draftLowerOuterMm;

    public decimal DraftLowerWallMm
    {
        get => _draftLowerWallMm;
        set { if (SetProperty(ref _draftLowerWallMm, Math.Clamp(Math.Round(value, 1), 2.0m, 10.0m))) NotifyParameterWorkbenchChanged(); }
    }

    // ==================== G2C / G3 / G4 / G5 Properties ====================

    public decimal DraftCol70WallMm
    {
        get => _draftCol70WallMm;
        set { if (SetProperty(ref _draftCol70WallMm, Math.Clamp(Math.Round(value, 1), 2.0m, 10.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public decimal DraftWebWallMm
    {
        get => _draftWebWallMm;
        set { if (SetProperty(ref _draftWebWallMm, Math.Clamp(Math.Round(value, 1), 2.0m, 10.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public decimal DraftTowerWallMm
    {
        get => _draftTowerWallMm;
        set { if (SetProperty(ref _draftTowerWallMm, Math.Clamp(Math.Round(value, 1), 2.0m, 10.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public decimal DraftPortalTfMm
    {
        get => _draftPortalTfMm;
        set { if (SetProperty(ref _draftPortalTfMm, Math.Clamp(Math.Round(value, 1), 4.5m, 10.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public decimal DraftPortalTwMm
    {
        get => _draftPortalTwMm;
        set { if (SetProperty(ref _draftPortalTwMm, Math.Clamp(Math.Round(value, 1), 5.5m, 12.0m))) NotifyParameterWorkbenchChanged(); }
    }

    // ==================== G6 Unified <-> Split Walkway Plate Properties ====================

    public bool IsPlateSplitMode
    {
        get => _isPlateSplitMode;
        set
        {
            if (SetProperty(ref _isPlateSplitMode, value))
            {
                if (!value)
                {
                    _draftPlateThickMm = _draftPlateMidThickMm;
                    _draftPlateIncThickMm = _draftPlateMidThickMm;
                    _draftPlateKickThickMm = _draftPlateMidThickMm;
                    OnPropertyChanged(nameof(DraftPlateThickMm));
                    OnPropertyChanged(nameof(DraftPlateIncThickMm));
                    OnPropertyChanged(nameof(DraftPlateKickThickMm));
                }
                OnPropertyChanged(nameof(IsPlateUnifiedMode));
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public bool IsPlateUnifiedMode => !_isPlateSplitMode;

    public decimal DraftPlateThickMm
    {
        get => _draftPlateThickMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 2.5m, 10.0m);
            if (SetProperty(ref _draftPlateThickMm, clamped))
            {
                if (!_isPlateSplitMode)
                {
                    _draftPlateMidThickMm = clamped;
                    _draftPlateIncThickMm = clamped;
                    _draftPlateKickThickMm = clamped;
                    OnPropertyChanged(nameof(DraftPlateMidThickMm));
                    OnPropertyChanged(nameof(DraftPlateIncThickMm));
                    OnPropertyChanged(nameof(DraftPlateKickThickMm));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public decimal DraftPlateMidThickMm
    {
        get => _draftPlateMidThickMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 2.5m, 10.0m);
            if (SetProperty(ref _draftPlateMidThickMm, clamped))
            {
                _draftPlateThickMm = clamped;
                OnPropertyChanged(nameof(DraftPlateThickMm));
                if (!_isPlateSplitMode)
                {
                    _draftPlateIncThickMm = clamped;
                    _draftPlateKickThickMm = clamped;
                    OnPropertyChanged(nameof(DraftPlateIncThickMm));
                    OnPropertyChanged(nameof(DraftPlateKickThickMm));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public decimal DraftPlateIncThickMm
    {
        get => _draftPlateIncThickMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 2.5m, 10.0m);
            if (SetProperty(ref _draftPlateIncThickMm, clamped))
            {
                if (clamped != _draftPlateMidThickMm && !_isPlateSplitMode)
                {
                    _isPlateSplitMode = true;
                    OnPropertyChanged(nameof(IsPlateSplitMode));
                    OnPropertyChanged(nameof(IsPlateUnifiedMode));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public decimal DraftPlateKickThickMm
    {
        get => _draftPlateKickThickMm;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 1), 2.0m, 6.0m);
            if (SetProperty(ref _draftPlateKickThickMm, clamped))
            {
                if (clamped != _draftPlateIncThickMm && !_isPlateSplitMode)
                {
                    _isPlateSplitMode = true;
                    OnPropertyChanged(nameof(IsPlateSplitMode));
                    OnPropertyChanged(nameof(IsPlateUnifiedMode));
                }
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    // ==================== G7 Guardrail Outer + Wall & G8 Flange & LiveLoad ====================

    public decimal DraftGuardrailOuterMm
    {
        get => _draftGuardrailOuterMm;
        set { if (SetProperty(ref _draftGuardrailOuterMm, Math.Clamp(Math.Round(value, 1), 25.0m, 45.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public decimal DraftGuardrailWallMm
    {
        get => _draftGuardrailWallMm;
        set { if (SetProperty(ref _draftGuardrailWallMm, Math.Clamp(Math.Round(value, 1), 2.0m, 6.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public decimal DraftFlangeThickMm
    {
        get => _draftFlangeThickMm;
        set { if (SetProperty(ref _draftFlangeThickMm, Math.Clamp(Math.Round(value, 1), 12.0m, 28.0m))) NotifyParameterWorkbenchChanged(); }
    }

    public double DraftRatedLiveLoadKg
    {
        get => _draftRatedLiveLoadKg;
        set { if (SetProperty(ref _draftRatedLiveLoadKg, Math.Clamp(Math.Round(value, 0), 600.0, 5000.0))) NotifyParameterWorkbenchChanged(); }
    }

    // ==================== Section ⑤ Service Condition Boundaries (Corrosion / Fatigue / Wind) ====================

    public string DraftCorrosionLevel
    {
        get => _draftCorrosionLevel;
        set
        {
            var norm = NormalizeCorrosionKey(value);
            if (SetProperty(ref _draftCorrosionLevel, norm))
            {
                OnPropertyChanged(nameof(IsCorrosionMild));
                OnPropertyChanged(nameof(IsCorrosionModerate));
                OnPropertyChanged(nameof(IsCorrosionSevere));
                OnPropertyChanged(nameof(CorrosionBoundaryHint));
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public bool IsCorrosionMild => string.Equals(_draftCorrosionLevel, "Mild", StringComparison.OrdinalIgnoreCase);
    public bool IsCorrosionModerate => string.Equals(_draftCorrosionLevel, "Moderate", StringComparison.OrdinalIgnoreCase);
    public bool IsCorrosionSevere => string.Equals(_draftCorrosionLevel, "Severe", StringComparison.OrdinalIgnoreCase);

    public string DraftFatigueWorkClass
    {
        get => _draftFatigueWorkClass;
        set
        {
            var norm = FatigueAndModalEvaluationService.NormalizeWorkClass(value);
            if (SetProperty(ref _draftFatigueWorkClass, norm))
            {
                OnPropertyChanged(nameof(IsFatigueE1));
                OnPropertyChanged(nameof(IsFatigueE2));
                OnPropertyChanged(nameof(IsFatigueE3));
                OnPropertyChanged(nameof(IsFatigueE4));
                OnPropertyChanged(nameof(IsFatigueE5));
                OnPropertyChanged(nameof(IsFatigueE6));
                OnPropertyChanged(nameof(IsFatigueE7));
                OnPropertyChanged(nameof(IsFatigueE8));
                OnPropertyChanged(nameof(FatigueBoundaryHint));
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public bool IsFatigueE1 => string.Equals(_draftFatigueWorkClass, "E1", StringComparison.OrdinalIgnoreCase);
    public bool IsFatigueE2 => string.Equals(_draftFatigueWorkClass, "E2", StringComparison.OrdinalIgnoreCase);
    public bool IsFatigueE3 => string.Equals(_draftFatigueWorkClass, "E3", StringComparison.OrdinalIgnoreCase);
    public bool IsFatigueE4 => string.Equals(_draftFatigueWorkClass, "E4", StringComparison.OrdinalIgnoreCase);
    public bool IsFatigueE5 => string.Equals(_draftFatigueWorkClass, "E5", StringComparison.OrdinalIgnoreCase);
    public bool IsFatigueE6 => string.Equals(_draftFatigueWorkClass, "E6", StringComparison.OrdinalIgnoreCase);
    public bool IsFatigueE7 => string.Equals(_draftFatigueWorkClass, "E7", StringComparison.OrdinalIgnoreCase);
    public bool IsFatigueE8 => string.Equals(_draftFatigueWorkClass, "E8", StringComparison.OrdinalIgnoreCase);

    public double DraftWindPressurePa
    {
        get => _draftWindPressurePa;
        set
        {
            var clamped = Math.Clamp(Math.Round(value, 0), 80.0, 400.0);
            if (SetProperty(ref _draftWindPressurePa, clamped))
            {
                OnPropertyChanged(nameof(IsWindLevel6));
                OnPropertyChanged(nameof(IsWindLevel7));
                OnPropertyChanged(nameof(IsWindLevel8));
                OnPropertyChanged(nameof(WindBoundaryHint));
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public bool IsWindLevel6 => _draftWindPressurePa < 160.0;
    public bool IsWindLevel7 => _draftWindPressurePa >= 160.0 && _draftWindPressurePa < 235.0;
    public bool IsWindLevel8 => _draftWindPressurePa >= 235.0;

    public string CorrosionBoundaryHint
    {
        get
        {
            var req = RequiredMinClosedTubeWallMm;
            return _draftCorrosionLevel switch
            {
                "Mild" => $"室内干燥/内陆轻腐蚀 · GB/T 3811 闭口管壁厚红线 ≥ {req:0.#} mm",
                "Severe" => $"沿海跨海/高湿重腐蚀 · GB/T 3811 表34 闭口管壁厚强制 ≥ {req:0.#} mm",
                _ => $"室外桥梁常态中腐蚀 · GB/T 3811 表34 闭口管壁厚红线 ≥ {req:0.#} mm"
            };
        }
    }

    public string FatigueBoundaryHint => _draftFatigueWorkClass switch
    {
        "E1" => "E1（极轻偶尔巡检）· Q355B 表33 [σ₋₁]：K3=193.9 / K4=116.0 MPa",
        "E2" => "E2（低频季节养护）· Q355B 表33 [σ₋₁]：K3=157.4 / K4=94.4 MPa",
        "E3" => "E3（中低频常规维保）· Q355B 表33 [σ₋₁]：K3=127.7 / K4=76.6 MPa",
        "E4" => "E4（桥梁检查车标准基准）· Q355B 表33 [σ₋₁]：K3=103.7 / K4=62.2 MPa",
        "E5" => "E5（中高频干线桥检）· Q355B 表33 [σ₋₁]：K3=84.2 / K4=50.5 MPa",
        "E6" => "E6（高频重载跨江桥检）· Q355B 表33 [σ₋₁]：K3=68.3 / K4=41.0 MPa",
        "E7" => "E7（连续倒班高强作业）· Q355B 表33 [σ₋₁]：K3=55.4 / K4=33.3 MPa",
        "E8" => "E8（极高疲劳严苛工况）· Q355B 表33 [σ₋₁]：K3=45.0 / K4=27.0 MPa",
        _ => "E4（桥梁检查车标准基准）· Q355B 表33 [σ₋₁]：K3=103.7 / K4=62.2 MPa"
    };

    public string WindBoundaryHint => _draftWindPressurePa switch
    {
        >= 235.0 => $"8 级大风（{_draftWindPressurePa:0} Pa）· 峡谷/跨海大桥极限作业抗风校核",
        >= 160.0 => $"7 级强风（{_draftWindPressurePa:0} Pa）· 高风速区提档侧摆复核（LC2）",
        _ => $"6 级工作风（{_draftWindPressurePa:0} Pa）· JT/T 1430 标准工作风压基准"
    };

    private decimal RequiredMinClosedTubeWallMm
    {
        get
        {
            var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            var trussMat = VehicleMaterialCatalogService.GetMaterial(cur.TrussMaterialCode, "Q355B");
            return _draftCorrosionLevel switch
            {
                "Mild" => Math.Max(3.5m, trussMat.MinWallMildMm),
                "Severe" => Math.Max(4.0m, trussMat.MinWallSevereMm),
                _ => trussMat.MinWallModerateMm
            };
        }
    }

    // ==================== Per-Domain CAD Linkage Transparency Badges & Tooltips ====================

    private static FiveDomainCadWhitelistDomain? GetWhitelistDomain(string domainId) =>
        FiveDomainCadWhitelistLoader.Load().Domains
            .FirstOrDefault(d => string.Equals(d.DomainId, domainId, StringComparison.OrdinalIgnoreCase));

    private static string FormatDomainBadge(string domainId, int fallbackParts, int fallbackInst)
    {
        var d = GetWhitelistDomain(domainId);
        return $"联动 {d?.PartCount ?? fallbackParts} 件 / {d?.InstanceCount ?? fallbackInst} 处";
    }

    private static string BuildDomainPartTooltip(string domainId, string headerNote)
    {
        var d = GetWhitelistDomain(domainId);
        if (d is null || d.Parts.Count == 0) return headerNote;
        var names = d.Parts.Take(8).Select(p => $"• {Path.GetFileNameWithoutExtension(p.RelPath)}（×{p.Qty}）");
        var suffix = d.Parts.Count > 8 ? $"\n… 等共 {d.PartCount} 件 / {d.InstanceCount} 处实例（{d.MassKg:0.#} kg）" : $"\n共 {d.PartCount} 件 / {d.InstanceCount} 处实例（{d.MassKg:0.#} kg）";
        return $"{headerNote}\n{string.Join("\n", names)}{suffix}";
    }

    public string WorkbenchCoverageSummaryBadge
    {
        get
        {
            var wl = FiveDomainCadWhitelistLoader.Load();
            var totalParts = wl.Domains.Sum(d => d.PartCount);
            var totalInst = wl.Domains.Sum(d => d.InstanceCount);
            var totalKg = wl.Domains.Sum(d => d.MassKg);
            var pct = totalKg > 0 ? totalKg / 6535.42 * 100.0 : 91.8;
            return totalParts > 0
                ? $"实控 {totalParts} 件 / {totalInst} 实例 · {pct:0.0}% 结构重 · 含 3 件自愈管"
                : "实控 74 件 / 451 实例 · 91.8% 结构重 · 含 3 件自愈管";
        }
    }

    public string G1LinkageBadge => "联动 5 件 / 12 处";
    public string G1LinkageTooltip => "上弦主梁 4 件（4/5/2-379/2-1202）+ 2 件联动红管（10/20-1280 防穿模补偿）+ 1 件工作副本无损自愈直方管（3-方管70×70×5-1603 ×4 处，并入壁厚联动）";

    public string G2LinkageBadge => "联动 4 件 / 8 处";
    public string G2LinkageTooltip => "下弦主梁 3 件（34/33/10-方管70）+ 1 件下桁架联动管（1-方管70×70×5-1159），共 8 处总装实例";

    public string G2CLinkageBadge => FormatDomainBadge("G1G2_END_COLUMNS", 2, 12);
    public string G2CLinkageTooltip => BuildDomainPartTooltip("G1G2_END_COLUMNS", "70 系端框过渡立柱（外廓 70×70 锁定，仅调内壁厚零干涉）：");

    public string G3LinkageBadge => FormatDomainBadge("G3_MAIN_TRUSS_WEBS", 26, 163);
    public string G3LinkageTooltip => BuildDomainPartTooltip("G3_MAIN_TRUSS_WEBS", "主桁架 50 系腹杆/斜撑（含 2 件工作副本无损自愈直方管 7-1748 / 5-1603，100% 全量闭合）：");

    public string G4LinkageBadge => FormatDomainBadge("G4_END_TOWER", 11, 108);
    public string G4LinkageTooltip => BuildDomainPartTooltip("G4_END_TOWER", "悬臂端部塔架与上下爬梯 50 系方管骨架（100% 闭合零干涉）：");

    public string G5LinkageBadge => FormatDomainBadge("G5_PORTAL_HBEAM", 5, 44);
    public string G5LinkageTooltip => BuildDomainPartTooltip("G5_PORTAL_HBEAM", "顶部固定/活动门架 H150 型钢 + 24 件腹板加劲肋 + 8 件角部筋板自动修切联动：");

    public string G6LinkageBadge => FormatDomainBadge("G6_WALKWAY_PLATES", 11, 45);
    public string G6LinkageTooltip => BuildDomainPartTooltip("G6_WALKWAY_PLATES", "走道防滑花纹板与踢脚板（含 3 件折弯板双壁厚联动，支持主跨/斜坡独立分调）：");

    public string G7LinkageBadge => FormatDomainBadge("G7_SAFETY_GUARDRAILS", 4, 12);
    public string G7LinkageTooltip => BuildDomainPartTooltip("G7_SAFETY_GUARDRAILS", "全车安全护栏方管（支持 30~40 mm 外廓与 2.5~4.5 mm 壁厚，斜段自动贴面防穿模）：");

    public string G8LinkageBadge => FormatDomainBadge("G8_SPLICE_FLANGES", 3, 24);
    public string G8LinkageTooltip => BuildDomainPartTooltip("G8_SPLICE_FLANGES", "桁架分段高强螺栓对接法兰板（自动排除背部贴合筋板的 29 号法兰板）：");

    // ==================== One-Click Preset Active Indicators ====================

    private decimal DefaultDeckBaselineMm
    {
        get
        {
            var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            var plateMat = VehicleMaterialCatalogService.GetMaterial(cur.EffectivePlateMaterialCode, "Q355B");
            return plateMat.IsAluminum ? 5.0m : 4.0m;
        }
    }

    private decimal LightweightDeckTargetMm
    {
        get
        {
            var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            var plateMat = VehicleMaterialCatalogService.GetMaterial(cur.EffectivePlateMaterialCode, "Q355B");
            return plateMat.IsAluminum ? 5.0m : 3.5m;
        }
    }

    public bool IsDimBaselinePresetActive =>
        _draftUpperOuterMm == 70m && EffectiveUpperHeightMm == 70m && _draftUpperWallMm == 5.0m &&
        _draftLowerOuterMm == 70m && EffectiveLowerHeightMm == 70m && _draftLowerWallMm == 5.0m &&
        _draftCol70WallMm == 5.0m && _draftWebWallMm == 5.0m && _draftTowerWallMm == 5.0m &&
        _draftPortalTfMm == 7.0m && _draftPortalTwMm == 10.0m &&
        _draftPlateMidThickMm == DefaultDeckBaselineMm && _draftPlateIncThickMm == DefaultDeckBaselineMm &&
        _draftGuardrailOuterMm == 30.0m && _draftGuardrailWallMm == 3.0m && _draftFlangeThickMm == 20.0m &&
        Math.Abs(_draftRatedLiveLoadKg - 1600.0) < 1.0;

    public bool IsDimLightweightPresetActive =>
        _draftUpperOuterMm == 70m && EffectiveUpperHeightMm == 70m && _draftUpperWallMm == Math.Max(RequiredMinClosedTubeWallMm, 4.0m) &&
        _draftLowerOuterMm == 70m && EffectiveLowerHeightMm == 70m && _draftLowerWallMm == Math.Max(RequiredMinClosedTubeWallMm, 4.0m) &&
        _draftCol70WallMm == Math.Max(RequiredMinClosedTubeWallMm, 4.0m) && _draftWebWallMm == Math.Max(RequiredMinClosedTubeWallMm, 4.0m) &&
        _draftTowerWallMm == Math.Max(RequiredMinClosedTubeWallMm, 4.0m) &&
        _draftPortalTfMm == 6.0m && _draftPortalTwMm == 8.0m &&
        _draftPlateMidThickMm == LightweightDeckTargetMm && _draftPlateIncThickMm == LightweightDeckTargetMm &&
        _draftGuardrailOuterMm == 30.0m && _draftGuardrailWallMm == 2.5m && _draftFlangeThickMm == 16.0m;

    public bool IsDimStiffWindPresetActive =>
        _draftUpperOuterMm == 80m && EffectiveUpperHeightMm == 80m && _draftUpperWallMm == Math.Max(RequiredMinClosedTubeWallMm, 5.0m) &&
        _draftLowerOuterMm == 80m && EffectiveLowerHeightMm == 80m && _draftLowerWallMm == Math.Max(RequiredMinClosedTubeWallMm, 5.0m) &&
        _draftCol70WallMm == Math.Max(RequiredMinClosedTubeWallMm, 5.0m) && _draftWebWallMm == Math.Max(RequiredMinClosedTubeWallMm, 5.5m) &&
        _draftTowerWallMm == Math.Max(RequiredMinClosedTubeWallMm, 4.0m) &&
        _draftPortalTfMm == 7.5m && _draftPortalTwMm == 10.0m;

    // ==================== Per-Field Modified Highlight Flags ====================

    public bool IsUpperOuterModified => _draftUpperOuterMm != 70m;
    public bool IsUpperHeightModified => EffectiveUpperHeightMm != 70m;
    public bool IsUpperWallModified => _draftUpperWallMm != 5.0m;
    public bool IsUpperAnyModified => IsUpperOuterModified || IsUpperHeightModified || IsUpperWallModified;

    public bool IsLowerOuterModified => _draftLowerOuterMm != 70m;
    public bool IsLowerHeightModified => EffectiveLowerHeightMm != 70m;
    public bool IsLowerWallModified => _draftLowerWallMm != 5.0m;
    public bool IsLowerAnyModified => IsLowerOuterModified || IsLowerHeightModified || IsLowerWallModified;

    public bool IsCol70Modified => _draftCol70WallMm != 5.0m;
    public bool IsWebModified => _draftWebWallMm != 5.0m;
    public bool IsTowerModified => _draftTowerWallMm != 5.0m;

    public bool IsPortalTfModified => _draftPortalTfMm != 7.0m;
    public bool IsPortalTwModified => _draftPortalTwMm != 10.0m;
    public bool IsPortalAnyModified => IsPortalTfModified || IsPortalTwModified;

    public bool IsPlateMidModified => _draftPlateMidThickMm != DefaultDeckBaselineMm;
    public bool IsPlateIncModified => _draftPlateIncThickMm != DefaultDeckBaselineMm;
    public bool IsPlateKickModified => _draftPlateKickThickMm != DefaultDeckBaselineMm;
    public bool IsPlateModified => IsPlateMidModified || IsPlateIncModified || IsPlateKickModified;

    public bool IsGuardOuterModified => _draftGuardrailOuterMm != 30.0m;
    public bool IsGuardWallModified => _draftGuardrailWallMm != 3.0m;
    public bool IsGuardModified => IsGuardOuterModified || IsGuardWallModified;

    public bool IsFlangeModified => _draftFlangeThickMm != 20.0m;
    public bool IsLiveLoadModified => Math.Abs(_draftRatedLiveLoadKg - 1600.0) >= 1.0;

    public bool IsServiceBoundaryModified =>
        !IsCorrosionModerate || !IsFatigueE4 || !IsWindLevel6;

    public string ActiveParameterShortBadge
    {
        get
        {
            var s = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            var changedCount = CountChangedDomainsVsBaseline(s);
            var sec = s.UpperB == s.UpperH
                ? $"{s.UpperB:0}×{s.UpperT:0.#}"
                : $"{s.UpperB:0}×{s.UpperH:0}×{s.UpperT:0.#}";
            return changedCount == 0
                ? $"规格 {sec} (母型)"
                : $"规格 {sec} (改{changedCount}处)";
        }
    }

    public bool IsWorkbenchDraftValid => ValidateWorkbenchDraft(out _);

    public string WorkbenchRedlineStatusText
    {
        get
        {
            if (ValidateWorkbenchDraft(out var issues))
            {
                var redLen = 1280m + (70m - _draftUpperOuterMm);
                var guardSuffix = _draftGuardrailOuterMm > 30m
                    ? $"；护栏斜段自动贴面避让（B={_draftGuardrailOuterMm:0.#} mm）"
                    : string.Empty;
                return $"全部符合国标防锈（≥{RequiredMinClosedTubeWallMm:0.#} mm）、走道踩踏与零穿模红线（联动横管 {redLen:0.#} mm{guardSuffix}）";
            }
            return string.Join("；", issues);
        }
    }

    private string? _cachedWorkbenchPredKey;
    private FiveDomainSurrogatePrediction? _cachedWorkbenchPredValue;
    public int WorkbenchSurrogatePredictCallCount { get; private set; }

    private FiveDomainSurrogatePrediction GetCachedWorkbenchSurrogatePrediction()
    {
        var draftTarget = BuildDraftParameterTarget();
        var corr = NormalizeCorrosionEnum(_draftCorrosionLevel);
        var dbRev = "none";
        try
        {
            var db = Services.Database.EngineeringDatabaseService.AmbientOverrideForTests;
            if (db is null && File.Exists(Services.Database.EngineeringDatabaseService.ResolveDefaultDatabasePath()))
            {
                db = Services.Database.EngineeringDatabaseService.Default;
            }
            if (db is not null)
            {
                dbRev = db.GetFeaSamplesRevisionToken();
            }
        }
        catch
        {
            dbRev = "err";
        }

        var simCount = ActiveProject?.FiveDomainSimulations?.Count ?? 0;
        var fp = Services.Database.EngineeringDatabaseService.ComputeParameterFingerprint(draftTarget, corr);
        var key = $"{fp}|{(int)corr}|{ActiveProject?.Id ?? ""}|{simCount}|{dbRev}";
        if (_cachedWorkbenchPredValue is not null && string.Equals(_cachedWorkbenchPredKey, key, StringComparison.Ordinal))
        {
            return _cachedWorkbenchPredValue;
        }

        WorkbenchSurrogatePredictCallCount++;
        var pred = FiveDomainSurrogateModelService.Predict(draftTarget, corr, ActiveProject?.FiveDomainSimulations);
        _cachedWorkbenchPredKey = key;
        _cachedWorkbenchPredValue = pred;
        return pred;
    }

    // These workbench cards are parameter estimates for the original (4,5) chassis only.
    // Loading a section variant does not re-train that predictor or change its fixed span.
    private bool OutsideWorkbenchTemplate
    {
        get
        {
            if (_csAdaptiveSelection)
            {
                return CsSelectedN1 != 4 || CsSelectedN2 != 5 ||
                    _lastSelectedCandidate is null || Math.Abs(_lastSelectedCandidate.RailGaugeMm - 4200.0) > 1e-6 ||
                    (CsIsFixedRail && (ReadDimension(CsRailGaugeText) is not double g || Math.Abs(g-4200.0)>1e-6));
            }
            return ActiveProject?.CrossSectionDesign is { } snap &&
                (snap.N1 != 4 || snap.N2 != 5 || Math.Abs(snap.CarRailGaugeMm - 4200.0) > 1e-6 ||
                 snap.RailMode=="fixed" && snap.RailGaugeTargetMm is double t && Math.Abs(t-4200.0)>1e-6);
        }
    }

    private void RefreshWorkbenchScopeNotices()
    {
        OnPropertyChanged(nameof(WorkbenchPlainSummaryHeadline));
        OnPropertyChanged(nameof(WorkbenchPiGpUqReadout));
        OnPropertyChanged(nameof(WorkbenchPiGpUqTooltip));
        OnPropertyChanged(nameof(WorkbenchCostAndSafetyText));
        OnPropertyChanged(nameof(WorkbenchCostAndSafetyTooltip));
    }

    public string WorkbenchPlainSummaryHeadline
    {
        get
        {
            if (OutsideWorkbenchTemplate) return "当前断面超出母型预测范围，请用变节数仿真核对质量。";
            var pred = GetCachedWorkbenchSurrogatePrediction();
            var estMassKg = pred.MassTotalKg > 100.0 ? pred.MassTotalKg : EstimateHangingMassKg(pred.Target);
            var deltaKg = estMassKg - 5587.65;
            var changedFields = CountChangedDraftFieldsVsBaseline();
            var prefix = changedFields == 0 ? "当前为原车基准规格 · " : $"已微调 {changedFields} 项参数 · ";
            var engineTag = pred.HasStatisticalUq ? "PI-GP" : "物理先验";
            if (deltaKg < -1.0)
            {
                return $"{prefix}{engineTag} 预估下挂重 ≈ {estMassKg:0} kg（较母型减重约 {Math.Abs(deltaKg):0} kg）";
            }
            if (deltaKg > 1.0)
            {
                return $"{prefix}{engineTag} 预估下挂重 ≈ {estMassKg:0} kg（较母型增重约 {deltaKg:0} kg）";
            }
            return $"{prefix}{engineTag} 预估下挂重 ≈ {estMassKg:0} kg（与母型 5588 kg 持平）";
        }
    }

    public string WorkbenchPiGpUqReadout
    {
        get
        {
            if (OutsideWorkbenchTemplate) return "当前方案不显示母型 PI-GP 预测与达标概率，须独立仿真。";
            var pred = GetCachedWorkbenchSurrogatePrediction();
            if (pred.HasStatisticalUq)
            {
                var stressCi95 = 1.96 * pred.Lc2StressStdMpa;
                var deflCi95 = 1.96 * pred.Lc2DeflStdMm;
                return $"{pred.SurrogateBackend}：LC2 应力 {pred.Lc2StressMpa:0.0}±{stressCi95:0.0} MPa（UCB95={pred.Lc2StressUcb95Mpa:0.0}） · 挠度 {pred.Lc2DeflectionMm:0.00}±{deflCi95:0.00} mm（UCB95={pred.Lc2DeflUcb95Mm:0.00}） · f₁≈{pred.ModalF1Hz:0.00} Hz · 联合达标概率 {pred.ChanceConstrainedPassProbPct:0.0}%（独立近似）";
            }

            return $"{pred.SurrogateBackend}：LC2 预估应力 {pred.Lc2StressMpa:0.0} MPa · 挠度 {pred.Lc2DeflectionMm:0.00} mm · f₁≈{pred.ModalF1Hz:0.00} Hz（{(pred.AllCompliant ? "物理预估通过，概率未计算" : "物理预估超限，概率未计算")}；积累 ≥4 组四维真值后启用 PI-GP 置信带）";
        }
    }

    public string WorkbenchPiGpUqTooltip
    {
        get
        {
            if (OutsideWorkbenchTemplate) return "原代理模型未纳入中跨节数、斜臂节数和非标准轨距。请在跨断面工作台核对当前构型的有限元结果。";
            var pred = GetCachedWorkbenchSurrogatePrediction();
            if (pred.HasStatisticalUq)
            {
                return $"代理引擎：{pred.SurrogateBackend}\n" +
                       $"悬吊质量：{pred.MassTotalKg:0.0} ± {1.96 * pred.MassStdKg:0.0} kg\n" +
                       $"LC2 应力均值 / 95% UCB：{pred.Lc2StressMpa:0.0} / {pred.Lc2StressUcb95Mpa:0.0} MPa（σ={pred.Lc2StressStdMpa:0.00}）\n" +
                       $"LC2 挠度均值 / 95% UCB：{pred.Lc2DeflectionMm:0.00} / {pred.Lc2DeflUcb95Mm:0.00} mm（σ={pred.Lc2DeflStdMm:0.00}）\n" +
                       $"预应力一阶基频 f₁：{pred.ModalF1Hz:0.000} ± {1.96 * pred.ModalF1StdHz:0.000} Hz\n" +
                       $"机会约束初筛判定：{pred.SurrogateMarginNote}（联合达标概率 {pred.ChanceConstrainedPassProbPct:0.0}%，按四项边际概率独立近似乘积）";
            }

            return $"代理引擎：{pred.SurrogateBackend}（未启用 PI-GP 统计底座）\n" +
                   $"悬吊质量预估：{pred.MassTotalKg:0.0} kg\n" +
                   $"LC2 确定性预估：应力 {pred.Lc2StressMpa:0.0} MPa / 挠度 {pred.Lc2DeflectionMm:0.00} mm\n" +
                   $"预应力一阶基频 f₁ 初估：{pred.ModalF1Hz:0.000} Hz\n" +
                   $"初筛判定：{(pred.AllCompliant ? "物理预估通过，概率未计算" : "物理预估存在超限，概率未计算")}（{pred.SurrogateMarginNote}）";
        }
    }

    // ==================== Concise (Beginner) vs Expert (Engineer) Readouts ====================

    public string UpperChordConciseHint
    {
        get
        {
            var h = EffectiveUpperHeightMm;
            var m = SectionMechanicsCalculator.CalculateRectangularTube(_draftUpperOuterMm, h, _draftUpperWallMm);
            var redLen = 1280m + (70m - _draftUpperOuterMm);
            if (!IsUpperAnyModified)
            {
                return $"母型标准 70×70×5 mm · 联动横管 {redLen:0} mm";
            }
            var shapeNote = _draftUpperOuterMm == h ? "抗弯刚度" : "竖向强轴刚度";
            return string.Create(CultureInfo.InvariantCulture,
                $"较母型：{shapeNote} {RectangularTubeMechanicsResult.FormatSignedPercent(m.IxDeltaPercentVsBase)} · 单米重 {RectangularTubeMechanicsResult.FormatSignedPercent(m.MassDeltaPercentVsBase)}（联动横管 {redLen:0} mm）");
        }
    }

    public string UpperChordMechanicsText
    {
        get
        {
            var h = EffectiveUpperHeightMm;
            var m = SectionMechanicsCalculator.CalculateRectangularTube(_draftUpperOuterMm, h, _draftUpperWallMm);
            var ixCm4 = (double)m.IxMm4 / 10000.0;
            var wxCm3 = (double)m.WxMm3 / 1000.0;
            if (_draftUpperOuterMm == h)
            {
                return string.Create(CultureInfo.InvariantCulture,
                    $"截面 □{_draftUpperOuterMm:0}×{h:0}×{_draftUpperWallMm:0.#} · A = {m.AreaMm2:0} mm² · Ix = {ixCm4:F1} cm⁴ · Wx = {wxCm3:F1} cm³");
            }
            var iyCm4 = (double)m.IyMm4 / 10000.0;
            var wyCm3 = (double)m.WyMm3 / 1000.0;
            return string.Create(CultureInfo.InvariantCulture,
                $"矩形管 ▭{_draftUpperOuterMm:0}×{h:0}×{_draftUpperWallMm:0.#} · A={m.AreaMm2:0} mm² · 竖向 Ix={ixCm4:F1} cm⁴ (Wx={wxCm3:F1}) · 横向 Iy={iyCm4:F1} cm⁴ (Wy={wyCm3:F1})");
        }
    }

    public string LowerChordConciseHint
    {
        get
        {
            var h = EffectiveLowerHeightMm;
            var m = SectionMechanicsCalculator.CalculateRectangularTube(_draftLowerOuterMm, h, _draftLowerWallMm);
            if (!IsLowerAnyModified)
            {
                return "母型标准 70×70×5 mm · 与底部走道横梁平齐联动";
            }
            var shapeNote = _draftLowerOuterMm == h ? "抗弯刚度" : "竖向强轴刚度";
            return string.Create(CultureInfo.InvariantCulture,
                $"较母型：{shapeNote} {RectangularTubeMechanicsResult.FormatSignedPercent(m.IxDeltaPercentVsBase)} · 单米重 {RectangularTubeMechanicsResult.FormatSignedPercent(m.MassDeltaPercentVsBase)}");
        }
    }

    public string LowerChordMechanicsText
    {
        get
        {
            var h = EffectiveLowerHeightMm;
            var m = SectionMechanicsCalculator.CalculateRectangularTube(_draftLowerOuterMm, h, _draftLowerWallMm);
            var ixCm4 = (double)m.IxMm4 / 10000.0;
            var wxCm3 = (double)m.WxMm3 / 1000.0;
            if (_draftLowerOuterMm == h)
            {
                return string.Create(CultureInfo.InvariantCulture,
                    $"截面 □{_draftLowerOuterMm:0}×{h:0}×{_draftLowerWallMm:0.#} · A = {m.AreaMm2:0} mm² · Ix = {ixCm4:F1} cm⁴ · Wx = {wxCm3:F1} cm³");
            }
            var iyCm4 = (double)m.IyMm4 / 10000.0;
            var wyCm3 = (double)m.WyMm3 / 1000.0;
            return string.Create(CultureInfo.InvariantCulture,
                $"矩形管 ▭{_draftLowerOuterMm:0}×{h:0}×{_draftLowerWallMm:0.#} · A={m.AreaMm2:0} mm² · 竖向 Ix={ixCm4:F1} cm⁴ (Wx={wxCm3:F1}) · 横向 Iy={iyCm4:F1} cm⁴ (Wy={wyCm3:F1})");
        }
    }

    public string WebAndTowerMechanicsText
    {
        get
        {
            var colM = SectionMechanicsCalculator.CalculateRectangularTube(70m, 70m, _draftCol70WallMm);
            var webM = SectionMechanicsCalculator.CalculateRectangularTube(50m, 50m, _draftWebWallMm);
            var towM = SectionMechanicsCalculator.CalculateRectangularTube(50m, 50m, _draftTowerWallMm);
            var webIxCm4 = (double)webM.IxMm4 / 10000.0;
            return string.Create(CultureInfo.InvariantCulture,
                $"立柱 □70×{_draftCol70WallMm:0.#} (A={colM.AreaMm2:0} mm²) · 斜腹杆 □50×{_draftWebWallMm:0.#} (A={webM.AreaMm2:0} mm², Ix={webIxCm4:F1} cm⁴，含 2 件自愈管) · 端塔 □50×{_draftTowerWallMm:0.#} (A={towM.AreaMm2:0} mm²)");
        }
    }

    public string PortalMechanicsText
    {
        get
        {
            var hw = 150.0 - 2.0 * (double)_draftPortalTfMm;
            var aH150 = 2.0 * 150.0 * (double)_draftPortalTfMm + hw * (double)_draftPortalTwMm;
            var ixH150Cm4 = (150.0 * Math.Pow(150.0, 3) - (150.0 - (double)_draftPortalTwMm) * Math.Pow(hw, 3)) / 12.0 / 10000.0;
            var wxH150Cm3 = ixH150Cm4 * 10.0 / 75.0;
            return string.Create(CultureInfo.InvariantCulture,
                $"H150×150×{_draftPortalTwMm:0.#}×{_draftPortalTfMm:0.#} · A = {aH150:F0} mm² · Ix = {ixH150Cm4:F1} cm⁴ · Wx = {wxH150Cm3:F1} cm³");
        }
    }

    public string GuardrailMechanicsText
    {
        get
        {
            var m = SectionMechanicsCalculator.CalculateRectangularTube(_draftGuardrailOuterMm, _draftGuardrailOuterMm, _draftGuardrailWallMm);
            var ixCm4 = (double)m.IxMm4 / 10000.0;
            var flushNote = _draftGuardrailOuterMm > 30m
                ? $" · 斜段 8/9 号管贴面锁 30 mm、竖向扩至 {_draftGuardrailOuterMm:0.#} mm 防穿模"
                : " · 母型 30×30 外廓零干涉";
            return string.Create(CultureInfo.InvariantCulture,
                $"护栏 □{_draftGuardrailOuterMm:0.#}×{_draftGuardrailOuterMm:0.#}×{_draftGuardrailWallMm:0.#} · A={m.AreaMm2:0} mm² · Ix={ixCm4:F1} cm⁴{flushNote}");
        }
    }

    public string GuardrailConciseHint => _draftGuardrailOuterMm > 30m
        ? $"外廓已扩至 {_draftGuardrailOuterMm:0.#} mm · 桁架1主跨全扩 + 桁架2斜段横向锁 30 mm 避让立柱"
        : "母型 □30×30×3 mm · 支持 30~40 mm 外廓防穿模调节";

    public string WalkwayMinThicknessHint
    {
        get
        {
            var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            var plateMat = VehicleMaterialCatalogService.GetMaterial(cur.EffectivePlateMaterialCode, "Q355B");
            var safeMin = WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm(plateMat.Code, 3500.0);
            return $"{plateMat.Code} · 3.5kN踩踏安全下限 ≥ {safeMin:0.#} mm（防坠踢脚板可减至 2.0~4.0 mm）";
        }
    }

    public bool WalkwayStandingHasWarning =>
        !WalkwayPlateMechanicsService.Evaluate(BuildDraftParameterTarget()).StrengthPassed;

    public string WalkwayStandingStatusText
    {
        get
        {
            var eval = WalkwayPlateMechanicsService.Evaluate(BuildDraftParameterTarget());
            return eval.StrengthPassed
                ? $"LC7 3.5kN 踩踏：✅ 安全（峰值 {eval.GoverningStressMpa:0.0} / {eval.AllowableStressMpa:0.0} MPa · 相对挠度 {eval.GoverningRelDeflMm:0.0} mm）"
                : $"LC7 3.5kN 踩踏：⚠️ 超限（峰值 {eval.GoverningStressMpa:0.0} > {eval.AllowableStressMpa:0.0} MPa · {eval.PlateMaterialCode} 建议 ≥{eval.RecommendedMinSafeThicknessMm:0.#} mm）";
        }
    }

    public string WalkwayStandingDetailText
    {
        get
        {
            var eval = WalkwayPlateMechanicsService.Evaluate(BuildDraftParameterTarget());
            var kickNote = eval.KickplateMassSavedVs4MmKg > 0.5
                ? $" · 踢脚板再省 {eval.KickplateMassSavedVs4MmKg:0.0} kg"
                : string.Empty;
            var comfortNote = !eval.ComfortDeflPassed ? " · 脚感偏软(>10mm)" : string.Empty;
            return $"中跨35# {eval.Part35StressMpa:0.0} MPa(w={eval.Part35RelDeflMm:0.0}mm) · 斜坡17# {eval.Part17StressMpa:0.0} MPa(w={eval.Part17RelDeflMm:0.0}mm){kickNote}{comfortNote}";
        }
    }

    public string WorkbenchCostAndSafetyText
    {
        get
        {
            if (OutsideWorkbenchTemplate) return "变型工况的成本与性能需按实际部件和仿真结果复核。";
            var pred = GetCachedWorkbenchSurrogatePrediction();
            var costWan = pred.CostEstimate.TotalEstimatedCostRmb / 10000.0;
            var maxBuck = Math.Max(pred.SafetyAudit.LowerChordBucklingEtaPct, pred.SafetyAudit.WebBucklingEtaPct);
            return $"当前草稿初筛：结构估价 ¥{costWan:0.00}万 · K2={pred.SafetyAudit.KOverturningCase2:0.00} · 屈曲~{maxBuck:0.0}% · f1≈{pred.ModalF1Hz:0.00}Hz";
        }
    }

    public string WorkbenchCostAndSafetyTooltip
    {
        get
        {
            if (OutsideWorkbenchTemplate) return "参数台的成本、频率及稳定性估算采用母型布置。请单独核对当前断面。";
            var pred = GetCachedWorkbenchSurrogatePrediction();
            var target = pred.Target;
            var isPiGp = pred.HasStatisticalUq;
            var uqLine = isPiGp
                ? $"• 机会约束置信状态：{pred.SurrogateMarginNote}（联合达标概率 {pred.ChanceConstrainedPassProbPct:0.0}%，基于四项边际概率独立近似）。"
                : $"• 确定性初筛状态：{(pred.AllCompliant ? "物理预估通过，概率未计算" : "物理预估存在超限，概率未计算")}（{pred.SurrogateMarginNote}）。";
            return $"【当前工作台草稿 {pred.SurrogateBackend} 实时初筛（终审以本机 ANSYS 18.0 四维实算为准）】\n" +
                   $"• 结构估价（¥{pred.CostEstimate.TotalEstimatedCostRmb / 10000.0:0.00}万）：仅含主体金属结构材料 + 下料焊接涂装估算（不含驱动机电/PLC/安装运输），母型基准随材质单价库实时联动；\n" +
                   $"• 质量口径：悬吊桁架+走道板+护栏 {pred.MassTotalKg:0} kg" + (isPiGp ? $"（±{1.96 * pred.MassStdKg:0} kg）" : string.Empty) + $"，计入上部 H150 轨道门架后主体结构重 {pred.MassVehicleKg:0} kg；\n" +
                   $"• 抗倾覆 K2（{pred.SafetyAudit.KOverturningCase2:0.00}）：按 GB/T 3811 表 54 工况Ⅱ（4.20 m 轨距、单端 25% 额定活载 @ 7.348 m 悬臂端 + {target.WindPressurePa:0} Pa 工作风压，计入门架自重）；\n" +
                   $"• 压杆屈曲（下弦 {pred.SafetyAudit.LowerChordBucklingEtaPct:0.0}% / 腹杆 {pred.SafetyAudit.WebBucklingEtaPct:0.0}%）：按 {pred.SafetyAudit.BucklingStandardRef} 与 H=1.60 m 平衡轴力包络校核；\n" +
                   $"• 一阶频率（f1≈{pred.ModalF1Hz:0.00} Hz" + (isPiGp ? $" ± {1.96 * pred.ModalF1StdHz:0.00} Hz" : string.Empty) + $"）：{(isPiGp ? "基于 PI-GP 预应力模态残差后验预测" : "基于空间桁架移轴刚度物理先验初估")}；\n" +
                   uqLine;
        }
    }

    public IReadOnlyList<SchemeComparisonRowItem> SchemeComparisonRows
    {
        get
        {
            var rows = new List<SchemeComparisonRowItem>();
            var corr = NormalizeCorrosionEnum(_draftCorrosionLevel);

            static string FormatWalkwayCompact(WalkwayPlateEvaluationResult w)
            {
                if (!w.StrengthPassed) return $"{w.GoverningStressMpa:0}MPa ⚠️";
                if (!w.ComfortDeflPassed) return $"{w.GoverningStressMpa:0}MPa(偏软)";
                return $"{w.GoverningStressMpa:0}MPa ✓";
            }

            if (ActiveProject?.FiveDomainSimulations is { Count: > 0 } sims)
            {
                foreach (var s in sims.TakeLast(4).Reverse())
                {
                    var t = s.Parameters.ToParameterTarget();
                    var wEval = WalkwayPlateMechanicsService.Evaluate(t);
                    var lc7AuditRow = FiveDomainApdlVerificationService.EvaluateShellLc7(s, wEval.AllowableStressMpa);
                    var lc7Text = lc7AuditRow.HasShellModel
                        ? (!lc7AuditRow.DataComplete
                            ? $"{lc7AuditRow.MaxStressMpa:0}MPa(缺区)"
                            : $"{lc7AuditRow.MaxStressMpa:0}MPa {(s.ShellLc7Passed && lc7AuditRow.Passed ? "✓" : "⚠️")}")
                        : FormatWalkwayCompact(wEval);
                    var costWan = s.EstimatedVehicleCostRmb > 100.0
                        ? s.EstimatedVehicleCostRmb / 10000.0
                        : FiveDomainSurrogateModelService.Predict(t, corr).CostEstimate.TotalEstimatedCostRmb / 10000.0;
                    var vehMassKg = s.MassVehicleKg > 1 ? s.MassVehicleKg : s.MassTotalKg + 498.7;
                    var k2 = s.OverturningKCase2 > 0.05
                        ? s.OverturningKCase2
                        : WholeVehicleSafetyAuditService.Evaluate(t, s.MassTotalKg, vehMassKg, s.Lc2StressMpa * 0.72, s.Lc2StressMpa).KOverturningCase2;
                    var dmSign = s.DeltaMassKg >= 0 ? "+" : string.Empty;
                    rows.Add(new SchemeComparisonRowItem(
                        Title: string.IsNullOrWhiteSpace(s.SchemeLabel) ? s.CaseLabel : s.SchemeLabel,
                        SourceBadge: "ANSYS 实算",
                        MaterialShort: $"{t.TrussMaterialCode}/{t.EffectivePlateMaterialCode}",
                        MassText: $"{s.MassTotalKg:0} kg",
                        DeltaMassText: $"{dmSign}{s.DeltaMassKg:0} kg",
                        CostText: $"¥{costWan:0.00}万",
                        Lc2Text: $"{s.Lc2StressMpa:0} MPa / {s.Lc2DeflectionMm:0.0} mm",
                        Lc7WalkwayText: lc7Text,
                        SafetyText: $"K2={k2:0.00}",
                        VerdictText: s.CompliancePassed ? "✅ 实算达标" : "⚠️ 实算超限",
                        IsCompliant: s.CompliancePassed,
                        Target: t,
                        VerdictFgHex: s.CompliancePassed ? "#FF15803D" : "#FFB91C1C",
                        CardTooltip: $"本机 ANSYS 18.0 实算方案 · 上弦 {t.UpperB:0.#}×{t.UpperH:0.#}×{t.UpperT:0.#} · 腹杆 {t.WebT:0.#} · 走道 中{t.PlateMidT:0.#}/斜{t.PlateIncT:0.#}/踢脚{t.EffectivePlateKickT:0.#}mm\n悬吊重 {s.MassTotalKg:0} kg（含 H150 门架约 {vehMassKg:0} kg）· 结构估价 ¥{costWan:0.00}万（仅主体金属结构）"));
                }
            }

            // Always supplement with live surrogate Pareto frontier candidates so user can compare & one-click load immediately
            var draftDemand = new ParsedEngineeringDemand(
                IsDemandDrivenDesignIntent: true,
                PrimaryPerspective: DesignDemandPerspective.Lightweighting,
                ActivePerspectives: [DesignDemandPerspective.Lightweighting],
                CorrosionLevel: corr,
                CorrosionExplicitlySpecified: true,
                TargetRatedLiveLoadKg: _draftRatedLiveLoadKg,
                PreferNoWeightIncrease: false,
                PreferNoStiffnessLoss: false,
                PreferZeroInterferenceOnly: true,
                MentionsPortalHBeam: false,
                ProbesThinSteelWalkwayPlate: false,
                ProbedPlateThicknessMm: null,
                ProbesThinClosedTubeWall: false,
                ProbedTubeWallMm: null,
                ProbesWebOrTowerOuterChange: false);
            var paretoOpts = FiveDomainSurrogateModelService.GenerateCustomParetoOptions(draftDemand, ActiveProject);
            foreach (var opt in paretoOpts.Take(3))
            {
                var p = FiveDomainSurrogateModelService.Predict(opt.TargetParameters, corr, ActiveProject?.FiveDomainSimulations);
                var dmSign = p.DeltaMassKg >= 0 ? "+" : string.Empty;
                var shortTitle = opt.ScenarioTag switch
                {
                    "SURROGATE_CUSTOM_LIGHT" => "代理前沿 · 轻量化优选",
                    "SURROGATE_CUSTOM_BALANCED" => "代理前沿 · 综合均衡 ★",
                    "SURROGATE_CUSTOM_STIFF" => "代理前沿 · 高刚度储备",
                    _ => opt.Title
                };
                var (verdictText, verdictFg) = p.PassesSurrogateConfidenceMargin
                    ? ("✅ 初筛稳妥", "#FF15803D")
                    : (p.AllCompliant ? ("⚠️ 临界待实算", "#FFB45309") : ("❌ 超限待调", "#FFB91C1C"));
                var t = opt.TargetParameters;
                var isPiGpRow = p.HasStatisticalUq;
                var uqRowText = isPiGpRow
                    ? $"• LC2 预测与 95% UCB：应力 {p.Lc2StressMpa:0.0} MPa（UCB95={p.Lc2StressUcb95Mpa:0.0}）/ 挠度 {p.Lc2DeflectionMm:0.00} mm（UCB95={p.Lc2DeflUcb95Mm:0.00}），联合达标概率 {p.ChanceConstrainedPassProbPct:0.0}%（独立近似）\n"
                    : $"• LC2 物理先验预估：应力 {p.Lc2StressMpa:0.0} MPa / 挠度 {p.Lc2DeflectionMm:0.00} mm（概率未计算）\n";
                var tip = $"{p.SurrogateBackend} 代理前沿候选（终审需送 ANSYS 实算）\n" +
                          $"• 规格：上/下弦 {t.UpperB:0.#}×{t.UpperH:0.#}×{t.UpperT:0.#} · 腹杆 {t.WebT:0.#} · 端塔 {t.TowerT:0.#} · 走道 中{t.PlateMidT:0.#}/斜{t.PlateIncT:0.#}/踢脚{t.EffectivePlateKickT:0.#}mm\n" +
                          $"• 质量：悬吊重 {p.MassTotalKg:0} kg（含 H150 门架主体重 {p.MassVehicleKg:0} kg），结构估价 ¥{p.CostEstimate.TotalEstimatedCostRmb / 10000.0:0.00}万\n" +
                          uqRowText +
                          $"• 走道 {t.StandingLoadN / 1000.0:0.#} kN 踩踏：峰值 {p.WalkwayEvaluation.GoverningStressMpa:0.0}/{p.WalkwayEvaluation.AllowableStressMpa:0.0} MPa，相对挠度 {p.WalkwayEvaluation.GoverningRelDeflMm:0.0} mm（舒适限值 10 mm）\n" +
                          $"• 置信裕度状态：{p.SurrogateMarginNote}";
                rows.Add(new SchemeComparisonRowItem(
                    Title: shortTitle,
                    SourceBadge: isPiGpRow ? "PI-GP 前沿" : "代理前沿",
                    MaterialShort: $"{t.TrussMaterialCode}/{t.EffectivePlateMaterialCode}",
                    MassText: $"{p.MassTotalKg:0} kg",
                    DeltaMassText: $"{dmSign}{p.DeltaMassKg:0} kg",
                    CostText: $"¥{p.CostEstimate.TotalEstimatedCostRmb / 10000.0:0.00}万",
                    Lc2Text: $"{p.Lc2StressMpa:0} MPa / {p.Lc2DeflectionMm:0.0} mm",
                    Lc7WalkwayText: FormatWalkwayCompact(p.WalkwayEvaluation),
                    SafetyText: $"K2={p.SafetyAudit.KOverturningCase2:0.00}",
                    VerdictText: verdictText,
                    IsCompliant: p.AllCompliant,
                    Target: t,
                    VerdictFgHex: verdictFg,
                    CardTooltip: tip));
            }

            return rows;
        }
    }

    private static CorrosionEnvironmentLevel NormalizeCorrosionEnum(string key) => key switch
    {
        "Mild" => CorrosionEnvironmentLevel.Mild,
        "Severe" => CorrosionEnvironmentLevel.Severe,
        _ => CorrosionEnvironmentLevel.Moderate
    };

    private void InitializeParameterWorkbenchCommands()
    {
        ToggleParameterWorkbenchCommand = new RelayCommand(() =>
        {
            if (ActiveProject is null) return;
            IsParameterWorkbenchExpanded = !IsParameterWorkbenchExpanded;
        });

        OpenParameterWorkbenchCommand = new RelayCommand(() =>
        {
            if (ActiveProject is null) return;
            IsParameterWorkbenchExpanded = true;
        });

        ResetParameterDraftToBaselineCommand = new RelayCommand(() =>
        {
            ApplyDimensionPresetCore("BASELINE_70x5");
        });

        SyncParameterDraftFromProjectCommand = new RelayCommand(() =>
        {
            SyncParameterDraftFromActiveProject();
            StatusMessage = "已从当前活动方案同步最新部位尺寸。";
        });

        ApplyDimensionPresetCommand = new RelayCommand<string>(presetKey =>
        {
            if (string.IsNullOrWhiteSpace(presetKey)) return;
            ApplyDimensionPresetCore(presetKey);
        });

        SetUpperSectionModeCommand = new RelayCommand<string>(mode =>
        {
            IsUpperRectangularMode = string.Equals(mode, "Rect", StringComparison.OrdinalIgnoreCase);
        });

        SetLowerSectionModeCommand = new RelayCommand<string>(mode =>
        {
            IsLowerRectangularMode = string.Equals(mode, "Rect", StringComparison.OrdinalIgnoreCase);
        });

        SetPlateSplitModeCommand = new RelayCommand<string>(mode =>
        {
            IsPlateSplitMode = string.Equals(mode, "Split", StringComparison.OrdinalIgnoreCase);
        });

        SetCorrosionLevelCommand = new RelayCommand<string>(level =>
        {
            if (!string.IsNullOrWhiteSpace(level)) DraftCorrosionLevel = level;
        });

        SetFatigueWorkClassCommand = new RelayCommand<string>(wc =>
        {
            if (!string.IsNullOrWhiteSpace(wc)) DraftFatigueWorkClass = wc;
        });

        SetWindPressureCommand = new RelayCommand<string>(paText =>
        {
            if (double.TryParse(paText, NumberStyles.Float, CultureInfo.InvariantCulture, out var pa))
            {
                DraftWindPressurePa = pa;
            }
        });

        AutoOptimizeWalkwayThicknessCommand = new RelayCommand(() =>
        {
            var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
            var plateMat = VehicleMaterialCatalogService.GetMaterial(cur.EffectivePlateMaterialCode, "Q355B");
            var safeMin = WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm(plateMat.Code, 3500.0);
            var kickOpt = plateMat.IsAluminum ? 3.0m : 2.5m;
            _suppressParameterWorkbenchCalc = true;
            try
            {
                _isPlateSplitMode = true;
                _draftPlateThickMm = safeMin;
                _draftPlateMidThickMm = safeMin;
                _draftPlateIncThickMm = safeMin;
                _draftPlateKickThickMm = kickOpt;
            }
            finally
            {
                _suppressParameterWorkbenchCalc = false;
            }
            OnPropertyChanged(nameof(IsPlateSplitMode));
            OnPropertyChanged(nameof(IsPlateUnifiedMode));
            OnPropertyChanged(nameof(DraftPlateThickMm));
            OnPropertyChanged(nameof(DraftPlateMidThickMm));
            OnPropertyChanged(nameof(DraftPlateIncThickMm));
            OnPropertyChanged(nameof(DraftPlateKickThickMm));
            NotifyParameterWorkbenchChanged();
            var eval = WalkwayPlateMechanicsService.Evaluate(BuildDraftParameterTarget());
            StatusMessage = $"已为 {plateMat.Code} 自动匹配最薄安全走道板厚：踩踏区 {safeMin:0.#} mm + 防坠踢脚板 {kickOpt:0.#} mm（3.5kN峰值 {eval.GoverningStressMpa:0.0}/{eval.AllowableStressMpa:0.0} MPa，踢脚板省重 {eval.KickplateMassSavedVs4MmKg:0.0} kg）。";
        });

        LoadSchemeComparisonRowCommand = new RelayCommand<SchemeComparisonRowItem>(row =>
        {
            if (row is null) return;
            var loaded = FiveDomainStateRecord.FromParameterTarget(
                row.Target,
                row.Title,
                _draftCorrosionLevel,
                _draftFatigueWorkClass);
            LoadDraftFromState(loaded);
            StatusMessage = $"已载入对比方案「{row.Title}」全部 8 域参数（含走道三分区厚度），可直接点底部按钮送 ANSYS 实算或预演改模。";
        });

        SnapDraftToGbT6728Command = new RelayCommand(() =>
        {
            var target = BuildDraftParameterTarget();
            var corr = NormalizeCorrosionEnum(_draftCorrosionLevel);
            var audit = GbT6728SectionCatalogService.EvaluateTargetManufacturability(target, corr);
            if (audit.AllStandardStock)
            {
                StatusMessage = "当前全部 8 域规格均已符合 GB/T 6728-2025 现货型钢与标准板厚。";
                return;
            }

            var snappedState = FiveDomainStateRecord.FromParameterTarget(
                audit.SnappedStandardTarget,
                "GB/T 6728 国标现货圆整",
                _draftCorrosionLevel,
                _draftFatigueWorkClass);
            LoadDraftFromState(snappedState);
            StatusMessage = $"已将 {audit.NonStandardItems.Count} 项非标尺寸一键圆整至最近的 GB/T 6728-2025 现货型钢与标准板厚。";
        });

        AdjustParameterStepCommand = new RelayCommand<string>(token =>
        {
            if (string.IsNullOrWhiteSpace(token)) return;
            var parts = token.Split(':');
            if (parts.Length != 2 || !decimal.TryParse(parts[1], NumberStyles.Float, CultureInfo.InvariantCulture, out var step))
            {
                return;
            }

            var dir = step >= 0m ? 1 : -1;
            var plateMat = VehicleMaterialCatalogService.GetMaterial(ActiveProject?.FiveDomainState?.EffectivePlateMaterialCode, "Q355B");
            var minTubeWall = RequiredMinClosedTubeWallMm;

            if (_isStandardCatalogLocked)
            {
                switch (parts[0])
                {
                    case "UpperOuter":
                    {
                        var directB = _draftUpperOuterMm + step;
                        decimal nb, nh;
                        if (Math.Abs(step) >= 10m && !_isUpperRectangularMode &&
                            GbT6728SectionCatalogService.GetStockWallsForEnvelope(directB, directB, minTubeWall, 8.0m).Length > 0)
                        {
                            nb = directB;
                            nh = directB;
                        }
                        else
                        {
                            (nb, nh) = GbT6728SectionCatalogService.StepStockChordEnvelope(_draftUpperOuterMm, EffectiveUpperHeightMm, dir, _isUpperRectangularMode);
                        }
                        DraftUpperOuterMm = nb;
                        if (_isUpperRectangularMode) DraftUpperHeightMm = nh;
                        DraftUpperWallMm = GbT6728SectionCatalogService.SnapToDiscreteList(_draftUpperWallMm, GbT6728SectionCatalogService.GetStockWallsForEnvelope(nb, nh, minTubeWall, 8.0m), minTubeWall, 8.0m);
                        return;
                    }
                    case "UpperHeight":
                    {
                        var (nb, nh) = GbT6728SectionCatalogService.StepStockChordEnvelope(_draftUpperOuterMm, EffectiveUpperHeightMm, dir, rectangularMode: true);
                        DraftUpperOuterMm = nb;
                        DraftUpperHeightMm = nh;
                        DraftUpperWallMm = GbT6728SectionCatalogService.SnapToDiscreteList(_draftUpperWallMm, GbT6728SectionCatalogService.GetStockWallsForEnvelope(nb, nh, minTubeWall, 8.0m), minTubeWall, 8.0m);
                        return;
                    }
                    case "UpperWall":
                    {
                        var walls = GbT6728SectionCatalogService.GetStockWallsForEnvelope(_draftUpperOuterMm, EffectiveUpperHeightMm, minTubeWall, 8.0m);
                        var directW = _draftUpperWallMm + step;
                        DraftUpperWallMm = (Math.Abs(step) >= 1.0m && GbT6728SectionCatalogService.IsInDiscreteList(directW, walls))
                            ? directW
                            : GbT6728SectionCatalogService.StepDiscreteValue(_draftUpperWallMm, dir, walls, minTubeWall, 8.0m);
                        return;
                    }
                    case "LowerOuter":
                    {
                        var directB = _draftLowerOuterMm + step;
                        decimal nb, nh;
                        if (Math.Abs(step) >= 10m && !_isLowerRectangularMode &&
                            GbT6728SectionCatalogService.GetStockWallsForEnvelope(directB, directB, minTubeWall, 8.0m).Length > 0)
                        {
                            nb = directB;
                            nh = directB;
                        }
                        else
                        {
                            (nb, nh) = GbT6728SectionCatalogService.StepStockChordEnvelope(_draftLowerOuterMm, EffectiveLowerHeightMm, dir, _isLowerRectangularMode);
                        }
                        DraftLowerOuterMm = nb;
                        if (_isLowerRectangularMode) DraftLowerHeightMm = nh;
                        DraftLowerWallMm = GbT6728SectionCatalogService.SnapToDiscreteList(_draftLowerWallMm, GbT6728SectionCatalogService.GetStockWallsForEnvelope(nb, nh, minTubeWall, 8.0m), minTubeWall, 8.0m);
                        return;
                    }
                    case "LowerHeight":
                    {
                        var (nb, nh) = GbT6728SectionCatalogService.StepStockChordEnvelope(_draftLowerOuterMm, EffectiveLowerHeightMm, dir, rectangularMode: true);
                        DraftLowerOuterMm = nb;
                        DraftLowerHeightMm = nh;
                        DraftLowerWallMm = GbT6728SectionCatalogService.SnapToDiscreteList(_draftLowerWallMm, GbT6728SectionCatalogService.GetStockWallsForEnvelope(nb, nh, minTubeWall, 8.0m), minTubeWall, 8.0m);
                        return;
                    }
                    case "LowerWall":
                    {
                        var walls = GbT6728SectionCatalogService.GetStockWallsForEnvelope(_draftLowerOuterMm, EffectiveLowerHeightMm, minTubeWall, 8.0m);
                        var directW = _draftLowerWallMm + step;
                        DraftLowerWallMm = (Math.Abs(step) >= 1.0m && GbT6728SectionCatalogService.IsInDiscreteList(directW, walls))
                            ? directW
                            : GbT6728SectionCatalogService.StepDiscreteValue(_draftLowerWallMm, dir, walls, minTubeWall, 8.0m);
                        return;
                    }
                    case "Col70Wall":
                    {
                        var walls = GbT6728SectionCatalogService.GetStockWallsForEnvelope(70m, 70m, minTubeWall, 6.0m);
                        var directW = _draftCol70WallMm + step;
                        DraftCol70WallMm = (Math.Abs(step) >= 1.0m && GbT6728SectionCatalogService.IsInDiscreteList(directW, walls))
                            ? directW
                            : GbT6728SectionCatalogService.StepDiscreteValue(_draftCol70WallMm, dir, walls, minTubeWall, 6.0m);
                        return;
                    }
                    case "WebWall":
                    {
                        var walls = GbT6728SectionCatalogService.GetStockWallsForEnvelope(50m, 50m, minTubeWall, 6.0m);
                        var directW = _draftWebWallMm + step;
                        DraftWebWallMm = (Math.Abs(step) >= 1.0m && GbT6728SectionCatalogService.IsInDiscreteList(directW, walls))
                            ? directW
                            : GbT6728SectionCatalogService.StepDiscreteValue(_draftWebWallMm, dir, walls, minTubeWall, 6.0m);
                        return;
                    }
                    case "TowerWall":
                    {
                        var walls = GbT6728SectionCatalogService.GetStockWallsForEnvelope(50m, 50m, minTubeWall, 6.0m);
                        var directW = _draftTowerWallMm + step;
                        DraftTowerWallMm = (Math.Abs(step) >= 1.0m && GbT6728SectionCatalogService.IsInDiscreteList(directW, walls))
                            ? directW
                            : GbT6728SectionCatalogService.StepDiscreteValue(_draftTowerWallMm, dir, walls, minTubeWall, 6.0m);
                        return;
                    }
                    case "PlateT":
                    {
                        var series = plateMat.IsAluminum ? GbT6728SectionCatalogService.StandardAluminumPlateThicknesses : GbT6728SectionCatalogService.StandardSteelPlateThicknesses;
                        var minP = WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm(plateMat.Code, 3500.0);
                        DraftPlateThickMm = GbT6728SectionCatalogService.StepDiscreteValue(_draftPlateThickMm, dir, series, minP, 8.0m);
                        return;
                    }
                    case "PlateMidT":
                    {
                        var series = plateMat.IsAluminum ? GbT6728SectionCatalogService.StandardAluminumPlateThicknesses : GbT6728SectionCatalogService.StandardSteelPlateThicknesses;
                        var minP = WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm(plateMat.Code, 3500.0);
                        DraftPlateMidThickMm = GbT6728SectionCatalogService.StepDiscreteValue(_draftPlateMidThickMm, dir, series, minP, 8.0m);
                        return;
                    }
                    case "PlateIncT":
                    {
                        var series = plateMat.IsAluminum ? GbT6728SectionCatalogService.StandardAluminumPlateThicknesses : GbT6728SectionCatalogService.StandardSteelPlateThicknesses;
                        var minP = WalkwayPlateMechanicsService.RecommendThinnestSafeThicknessMm(plateMat.Code, 3500.0);
                        DraftPlateIncThickMm = GbT6728SectionCatalogService.StepDiscreteValue(_draftPlateIncThickMm, dir, series, minP, 8.0m);
                        return;
                    }
                    case "PlateKickT":
                    {
                        DraftPlateKickThickMm = GbT6728SectionCatalogService.StepDiscreteValue(_draftPlateKickThickMm, dir, GbT6728SectionCatalogService.StandardKickplateThicknesses, 2.0m, 6.0m);
                        return;
                    }
                    case "GuardB":
                    {
                        var nb = GbT6728SectionCatalogService.StepDiscreteValue(_draftGuardrailOuterMm, dir, GbT6728SectionCatalogService.StandardGuardrailOuters, 30m, 40m);
                        DraftGuardrailOuterMm = nb;
                        return;
                    }
                    case "GuardT":
                    {
                        var walls = GbT6728SectionCatalogService.GetStockWallsForEnvelope(_draftGuardrailOuterMm, _draftGuardrailOuterMm, 2.5m, 4.5m);
                        DraftGuardrailWallMm = GbT6728SectionCatalogService.StepDiscreteValue(_draftGuardrailWallMm, dir, walls, 2.5m, 4.5m);
                        return;
                    }
                    case "FlangeT":
                    {
                        DraftFlangeThickMm = GbT6728SectionCatalogService.StepDiscreteValue(_draftFlangeThickMm, dir, GbT6728SectionCatalogService.StandardFlangeThicknesses, 16.0m, 24.0m);
                        return;
                    }
                }
            }

            switch (parts[0])
            {
                case "UpperOuter": DraftUpperOuterMm += step; break;
                case "UpperHeight": DraftUpperHeightMm += step; break;
                case "UpperWall": DraftUpperWallMm += step; break;
                case "LowerOuter": DraftLowerOuterMm += step; break;
                case "LowerHeight": DraftLowerHeightMm += step; break;
                case "LowerWall": DraftLowerWallMm += step; break;
                case "Col70Wall": DraftCol70WallMm += step; break;
                case "WebWall": DraftWebWallMm += step; break;
                case "TowerWall": DraftTowerWallMm += step; break;
                case "PortalTf": DraftPortalTfMm += step; break;
                case "PortalTw": DraftPortalTwMm += step; break;
                case "PlateT": DraftPlateThickMm += step; break;
                case "PlateMidT": DraftPlateMidThickMm += step; break;
                case "PlateIncT": DraftPlateIncThickMm += step; break;
                case "PlateKickT": DraftPlateKickThickMm += step; break;
                case "GuardB": DraftGuardrailOuterMm += step; break;
                case "GuardT": DraftGuardrailWallMm += step; break;
                case "FlangeT": DraftFlangeThickMm += step; break;
                case "LiveLoad": DraftRatedLiveLoadKg += (double)step; break;
            }
        });

        RunAnsysWithDraftParametersCommand = new AsyncRelayCommand(async () =>
        {
            if (!ValidateWorkbenchDraft(out var issues))
            {
                StatusMessage = "规格存在越界项，请先修正：" + string.Join("；", issues);
                return;
            }

            ApplyDraftToActiveProjectState(saveImmediately: true);
            IsParameterWorkbenchExpanded = false;
            var prompt = BuildNaturalVerificationPromptFromDraft();
            UserInput = prompt;
            if (PrimaryActionCommand.CanExecute(null))
            {
                await PrimaryActionCommand.ExecuteAsync();
            }
        }, () => HasActiveProject && !IsAssistantBusy && IsWorkbenchDraftValid);

        ProposeSolidWorksWithDraftParametersCommand = new AsyncRelayCommand(async () =>
        {
            if (!ValidateWorkbenchDraft(out var issues))
            {
                StatusMessage = "规格存在越界项，请先修正：" + string.Join("；", issues);
                return;
            }

            IsParameterWorkbenchExpanded = false;
            var prompt = BuildNaturalCadSyncPromptFromDraft();
            UserInput = prompt;
            if (PrimaryActionCommand.CanExecute(null))
            {
                await PrimaryActionCommand.ExecuteAsync();
            }
        }, () => HasActiveProject && !IsAssistantBusy && IsWorkbenchDraftValid);
    }

    private void ApplyDimensionPresetCore(string presetKey)
    {
        var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var minWall = RequiredMinClosedTubeWallMm;
        var s = FiveDomainStateRecord.CreateBaseline();
        s.TrussMaterialCode = cur.TrussMaterialCode;
        s.PortalMaterialCode = cur.PortalMaterialCode;
        s.GuardrailMaterialCode = cur.GuardrailMaterialCode;
        s.PlateMaterialCode = cur.EffectivePlateMaterialCode;
        s.CorrosionLevel = _draftCorrosionLevel;
        s.FatigueWorkClass = _draftFatigueWorkClass;
        s.WindPressurePa = _draftWindPressurePa;
        s.RatedLiveLoadKg = _draftRatedLiveLoadKg > 100 ? _draftRatedLiveLoadKg : 1600.0;

        string statusLabel;
        switch (presetKey.Trim().ToUpperInvariant())
        {
            case "LIGHTWEIGHT_T4":
                var lwWall = Math.Max(minWall, 4.0m);
                s.UpperB = 70m; s.UpperH = 70m; s.UpperT = lwWall;
                s.LowerB = 70m; s.LowerH = 70m; s.LowerT = lwWall;
                s.Col70T = lwWall;
                s.WebT = lwWall;
                s.TowerT = lwWall;
                s.PortalTf = 6.0m; s.PortalTw = 8.0m;
                s.PlateMidT = LightweightDeckTargetMm;
                s.PlateIncT = LightweightDeckTargetMm;
                s.PlateKickT = VehicleMaterialCatalogService.GetMaterial(cur.EffectivePlateMaterialCode, "Q355B").IsAluminum ? 3.0m : 2.5m;
                s.GuardrailB = 30.0m;
                s.GuardrailT = 2.5m;
                s.FlangeT = 16.0m;
                statusLabel = $"已带入「零穿模轻量化减重版」规格：外廓不变、壁厚协同减薄至 {lwWall:0.#} mm，可直接点下方按钮送 ANSYS 实算。";
                break;

            case "STIFF_WIND_80":
                var stiffWall = Math.Max(minWall, 5.0m);
                s.UpperB = 80m; s.UpperH = 80m; s.UpperT = stiffWall;
                s.LowerB = 80m; s.LowerH = 80m; s.LowerT = stiffWall;
                s.Col70T = stiffWall;
                s.WebT = Math.Max(minWall, 5.5m);
                s.TowerT = Math.Max(minWall, 4.0m);
                s.PortalTf = 7.5m; s.PortalTw = 10.0m;
                s.PlateMidT = DefaultDeckBaselineMm;
                s.PlateIncT = DefaultDeckBaselineMm;
                s.GuardrailB = 30.0m;
                s.GuardrailT = 3.0m;
                s.FlangeT = 20.0m;
                statusLabel = "已带入「大刚度抗风提载强化版」规格：上/下弦扩至 80×80（联动横管 1270 mm）+ 斜腹杆强化。";
                break;

            default:
                s.CorrosionLevel = "Moderate";
                s.FatigueWorkClass = "E4";
                s.WindPressurePa = 125.0;
                s.PlateMidT = DefaultDeckBaselineMm;
                s.PlateIncT = DefaultDeckBaselineMm;
                s.PlateKickT = DefaultDeckBaselineMm;
                s.GuardrailB = 30.0m;
                s.RatedLiveLoadKg = 1600.0;
                statusLabel = "已恢复「原车标准基准版」规格（70×70×5 mm · 6级风 · E4 · 活载 1600 kg）。";
                break;
        }

        LoadDraftFromState(s);
        StatusMessage = statusLabel;
    }

    public void SyncParameterDraftFromActiveProject()
    {
        var state = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        LoadDraftFromState(state);
    }

    private void LoadDraftFromState(FiveDomainStateRecord state)
    {
        _suppressParameterWorkbenchCalc = true;
        try
        {
            _draftUpperOuterMm = state.UpperB;
            _draftUpperHeightMm = state.UpperH > 0m ? state.UpperH : state.UpperB;
            _isUpperRectangularMode = _draftUpperHeightMm != _draftUpperOuterMm;
            _draftUpperWallMm = state.UpperT;

            _draftLowerOuterMm = state.LowerB;
            _draftLowerHeightMm = state.LowerH > 0m ? state.LowerH : state.LowerB;
            _isLowerRectangularMode = _draftLowerHeightMm != _draftLowerOuterMm;
            _draftLowerWallMm = state.LowerT;

            _draftCol70WallMm = state.Col70T;
            _draftWebWallMm = state.WebT;
            _draftTowerWallMm = state.TowerT;
            _draftPortalTfMm = state.PortalTf;
            _draftPortalTwMm = state.PortalTw;

            _draftPlateMidThickMm = state.PlateMidT;
            _draftPlateIncThickMm = state.PlateIncT;
            _draftPlateKickThickMm = state.EffectivePlateKickT;
            _draftPlateThickMm = state.PlateMidT;
            _isPlateSplitMode = state.PlateMidT != state.PlateIncT || state.EffectivePlateKickT != state.PlateIncT;

            _draftGuardrailOuterMm = state.GuardrailB > 0m ? state.GuardrailB : 30.0m;
            _draftGuardrailWallMm = state.GuardrailT;
            _draftFlangeThickMm = state.FlangeT;
            _draftRatedLiveLoadKg = state.RatedLiveLoadKg > 100 ? state.RatedLiveLoadKg : 1600.0;

            _draftCorrosionLevel = NormalizeCorrosionKey(state.CorrosionLevel);
            _draftFatigueWorkClass = FatigueAndModalEvaluationService.NormalizeWorkClass(state.FatigueWorkClass);
            _draftWindPressurePa = state.WindPressurePa > 0.0 ? state.WindPressurePa : 125.0;
        }
        finally
        {
            _suppressParameterWorkbenchCalc = false;
        }

        OnPropertyChanged(nameof(IsUpperRectangularMode));
        OnPropertyChanged(nameof(IsUpperSquareMode));
        OnPropertyChanged(nameof(UpperOuterWidthLabel));
        OnPropertyChanged(nameof(DraftUpperOuterMm));
        OnPropertyChanged(nameof(DraftUpperHeightMm));
        OnPropertyChanged(nameof(DraftUpperWallMm));
        OnPropertyChanged(nameof(IsLowerRectangularMode));
        OnPropertyChanged(nameof(IsLowerSquareMode));
        OnPropertyChanged(nameof(LowerOuterWidthLabel));
        OnPropertyChanged(nameof(DraftLowerOuterMm));
        OnPropertyChanged(nameof(DraftLowerHeightMm));
        OnPropertyChanged(nameof(DraftLowerWallMm));
        OnPropertyChanged(nameof(DraftCol70WallMm));
        OnPropertyChanged(nameof(DraftWebWallMm));
        OnPropertyChanged(nameof(DraftTowerWallMm));
        OnPropertyChanged(nameof(DraftPortalTfMm));
        OnPropertyChanged(nameof(DraftPortalTwMm));
        OnPropertyChanged(nameof(IsPlateSplitMode));
        OnPropertyChanged(nameof(IsPlateUnifiedMode));
        OnPropertyChanged(nameof(DraftPlateThickMm));
        OnPropertyChanged(nameof(DraftPlateMidThickMm));
        OnPropertyChanged(nameof(DraftPlateIncThickMm));
        OnPropertyChanged(nameof(DraftPlateKickThickMm));
        OnPropertyChanged(nameof(DraftGuardrailOuterMm));
        OnPropertyChanged(nameof(DraftGuardrailWallMm));
        OnPropertyChanged(nameof(DraftFlangeThickMm));
        OnPropertyChanged(nameof(DraftRatedLiveLoadKg));
        OnPropertyChanged(nameof(DraftCorrosionLevel));
        OnPropertyChanged(nameof(IsCorrosionMild));
        OnPropertyChanged(nameof(IsCorrosionModerate));
        OnPropertyChanged(nameof(IsCorrosionSevere));
        OnPropertyChanged(nameof(CorrosionBoundaryHint));
        OnPropertyChanged(nameof(DraftFatigueWorkClass));
        OnPropertyChanged(nameof(IsFatigueE1));
        OnPropertyChanged(nameof(IsFatigueE2));
        OnPropertyChanged(nameof(IsFatigueE3));
        OnPropertyChanged(nameof(IsFatigueE4));
        OnPropertyChanged(nameof(IsFatigueE5));
        OnPropertyChanged(nameof(IsFatigueE6));
        OnPropertyChanged(nameof(IsFatigueE7));
        OnPropertyChanged(nameof(IsFatigueE8));
        OnPropertyChanged(nameof(FatigueBoundaryHint));
        OnPropertyChanged(nameof(DraftWindPressurePa));
        OnPropertyChanged(nameof(IsWindLevel6));
        OnPropertyChanged(nameof(IsWindLevel7));
        OnPropertyChanged(nameof(IsWindLevel8));
        OnPropertyChanged(nameof(WindBoundaryHint));
        NotifyParameterWorkbenchChanged();
    }

    private void NotifyParameterWorkbenchChanged()
    {
        if (_suppressParameterWorkbenchCalc) return;
        OnPropertyChanged(nameof(IsDimBaselinePresetActive));
        OnPropertyChanged(nameof(IsDimLightweightPresetActive));
        OnPropertyChanged(nameof(IsDimStiffWindPresetActive));
        OnPropertyChanged(nameof(IsUpperOuterModified));
        OnPropertyChanged(nameof(IsUpperHeightModified));
        OnPropertyChanged(nameof(IsUpperWallModified));
        OnPropertyChanged(nameof(IsUpperAnyModified));
        OnPropertyChanged(nameof(IsLowerOuterModified));
        OnPropertyChanged(nameof(IsLowerHeightModified));
        OnPropertyChanged(nameof(IsLowerWallModified));
        OnPropertyChanged(nameof(IsLowerAnyModified));
        OnPropertyChanged(nameof(IsCol70Modified));
        OnPropertyChanged(nameof(IsWebModified));
        OnPropertyChanged(nameof(IsTowerModified));
        OnPropertyChanged(nameof(IsPortalTfModified));
        OnPropertyChanged(nameof(IsPortalTwModified));
        OnPropertyChanged(nameof(IsPortalAnyModified));
        OnPropertyChanged(nameof(IsPlateMidModified));
        OnPropertyChanged(nameof(IsPlateIncModified));
        OnPropertyChanged(nameof(IsPlateKickModified));
        OnPropertyChanged(nameof(IsPlateModified));
        OnPropertyChanged(nameof(WalkwayStandingHasWarning));
        OnPropertyChanged(nameof(WalkwayStandingStatusText));
        OnPropertyChanged(nameof(WalkwayStandingDetailText));
        OnPropertyChanged(nameof(WorkbenchCostAndSafetyText));
        OnPropertyChanged(nameof(WorkbenchCostAndSafetyTooltip));
        OnPropertyChanged(nameof(SchemeComparisonRows));
        OnPropertyChanged(nameof(IsGuardOuterModified));
        OnPropertyChanged(nameof(IsGuardWallModified));
        OnPropertyChanged(nameof(IsGuardModified));
        OnPropertyChanged(nameof(IsFlangeModified));
        OnPropertyChanged(nameof(IsLiveLoadModified));
        OnPropertyChanged(nameof(IsServiceBoundaryModified));
        OnPropertyChanged(nameof(IsWorkbenchDraftValid));
        OnPropertyChanged(nameof(WorkbenchRedlineStatusText));
        OnPropertyChanged(nameof(WorkbenchPlainSummaryHeadline));
        OnPropertyChanged(nameof(WorkbenchPiGpUqReadout));
        OnPropertyChanged(nameof(WorkbenchPiGpUqTooltip));
        OnPropertyChanged(nameof(UpperChordConciseHint));
        OnPropertyChanged(nameof(UpperChordMechanicsText));
        OnPropertyChanged(nameof(LowerChordConciseHint));
        OnPropertyChanged(nameof(LowerChordMechanicsText));
        OnPropertyChanged(nameof(WebAndTowerMechanicsText));
        OnPropertyChanged(nameof(PortalMechanicsText));
        OnPropertyChanged(nameof(GuardrailConciseHint));
        OnPropertyChanged(nameof(GuardrailMechanicsText));
        OnPropertyChanged(nameof(WalkwayMinThicknessHint));
        OnPropertyChanged(nameof(CorrosionBoundaryHint));
        OnPropertyChanged(nameof(ActiveParameterShortBadge));
        OnPropertyChanged(nameof(HasNonStandardStockWarning));
        OnPropertyChanged(nameof(ManufacturabilityStatusText));
        OnPropertyChanged(nameof(ManufacturabilityDetailTooltip));
        RunAnsysWithDraftParametersCommand?.RaiseCanExecuteChanged();
        ProposeSolidWorksWithDraftParametersCommand?.RaiseCanExecuteChanged();
    }

    public bool IsStandardCatalogLocked
    {
        get => _isStandardCatalogLocked;
        set
        {
            if (SetProperty(ref _isStandardCatalogLocked, value))
            {
                NotifyParameterWorkbenchChanged();
            }
        }
    }

    public bool HasNonStandardStockWarning
    {
        get
        {
            var audit = GbT6728SectionCatalogService.EvaluateTargetManufacturability(
                BuildDraftParameterTarget(),
                NormalizeCorrosionEnum(_draftCorrosionLevel));
            return !audit.AllStandardStock;
        }
    }

    public string ManufacturabilityStatusText
    {
        get
        {
            var audit = GbT6728SectionCatalogService.EvaluateTargetManufacturability(
                BuildDraftParameterTarget(),
                NormalizeCorrosionEnum(_draftCorrosionLevel));
            if (audit.AllStandardStock)
            {
                return _isStandardCatalogLocked
                    ? "已锁定 GB/T 6728 现货型钢与标准板厚（可直接采购焊接）"
                    : "当前全部规格符合 GB/T 6728 现货（自由探索模式）";
            }
            return $"含 {audit.NonStandardItems.Count} 项非标规格（市场无现成方矩管/标准板，建议一键圆整）";
        }
    }

    public string ManufacturabilityDetailTooltip
    {
        get
        {
            var audit = GbT6728SectionCatalogService.EvaluateTargetManufacturability(
                BuildDraftParameterTarget(),
                NormalizeCorrosionEnum(_draftCorrosionLevel));
            return audit.AllStandardStock
                ? "所有方矩管、花纹板及对接法兰均命中 GB/T 6728-2025 与标准中厚板现货目录；上部 H150 门架调厚时按标准钢板组焊 H 型钢工艺执行。"
                : string.Join("\n", audit.NonStandardItems);
        }
    }

    public FiveDomainParameterTarget BuildDraftParameterTarget()
    {
        var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var plateMat = VehicleMaterialCatalogService.GetMaterial(cur.EffectivePlateMaterialCode, "Q355B");
        var midT = _isPlateSplitMode ? _draftPlateMidThickMm : _draftPlateThickMm;
        var incT = _isPlateSplitMode ? _draftPlateIncThickMm : _draftPlateThickMm;
        var kickT = _isPlateSplitMode ? _draftPlateKickThickMm : _draftPlateThickMm;
        return new FiveDomainParameterTarget(
            UpperB: _draftUpperOuterMm,
            UpperH: EffectiveUpperHeightMm,
            UpperT: _draftUpperWallMm,
            LowerB: _draftLowerOuterMm,
            LowerH: EffectiveLowerHeightMm,
            LowerT: _draftLowerWallMm,
            Col70T: _draftCol70WallMm,
            WebT: _draftWebWallMm,
            TowerT: _draftTowerWallMm,
            PlateMidT: midT,
            PlateIncT: incT,
            PlateMatRatio: plateMat.DensityRatioVsSteel,
            RatedLiveLoadKg: _draftRatedLiveLoadKg,
            PortalTf: _draftPortalTfMm,
            PortalTw: _draftPortalTwMm,
            GuardrailT: _draftGuardrailWallMm,
            FlangeT: _draftFlangeThickMm,
            TrussMaterialCode: cur.TrussMaterialCode,
            PortalMaterialCode: cur.PortalMaterialCode,
            GuardrailMaterialCode: cur.GuardrailMaterialCode,
            PlateMaterialCode: cur.EffectivePlateMaterialCode,
            GuardrailB: _draftGuardrailOuterMm,
            WindPressurePa: _draftWindPressurePa,
            PlateKickT: kickT);
    }

    public void ApplyDraftToActiveProjectState(bool saveImmediately = true)
    {
        if (ActiveProject is not { } proj) return;
        var target = BuildDraftParameterTarget();
        proj.FiveDomainState = FiveDomainStateRecord.FromParameterTarget(
            target,
            "部位规格微调台",
            _draftCorrosionLevel,
            _draftFatigueWorkClass);
        proj.UpperChord.WidthMm = target.UpperB;
        proj.UpperChord.HeightMm = target.UpperH;
        proj.UpperChord.ThicknessMm = target.UpperT;
        proj.LowerChord.WidthMm = target.LowerB;
        proj.LowerChord.HeightMm = target.LowerH;
        proj.LowerChord.ThicknessMm = target.LowerT;
        proj.UpdatedAt = DateTime.Now;
        if (saveImmediately)
        {
            _projectStore.SaveProject(proj);
        }
        RefreshProjectHudProperties();
    }

    private bool ValidateWorkbenchDraft(out List<string> issues)
    {
        issues = [];
        var cur = ActiveProject?.FiveDomainState ?? FiveDomainStateRecord.CreateBaseline();
        var trussMat = VehicleMaterialCatalogService.GetMaterial(cur.TrussMaterialCode, "Q355B");
        var plateMat = VehicleMaterialCatalogService.GetMaterial(cur.EffectivePlateMaterialCode, "Q355B");
        var minWall = RequiredMinClosedTubeWallMm;

        var upperH = EffectiveUpperHeightMm;
        var lowerH = EffectiveLowerHeightMm;
        if (_draftUpperOuterMm is < 60m or > 100m) issues.Add("上弦主梁外宽 B 须在 60~100 mm 范围内");
        if (upperH is < 60m or > 100m) issues.Add("上弦主梁外高 H 须在 60~100 mm 范围内");
        if (_draftLowerOuterMm is < 60m or > 100m) issues.Add("下弦主梁外宽 B 须在 60~100 mm 范围内");
        if (lowerH is < 60m or > 100m) issues.Add("下弦主梁外高 H 须在 60~100 mm 范围内");
        if (_draftUpperWallMm < minWall || _draftUpperWallMm > 8.0m) issues.Add($"上弦壁厚须在 {minWall:0.#}~8.0 mm 之间（{trussMat.Code} / {FormatCorrosionShort(_draftCorrosionLevel)}）");
        if (_draftLowerWallMm < minWall || _draftLowerWallMm > 8.0m) issues.Add($"下弦壁厚须在 {minWall:0.#}~8.0 mm 之间");
        if (_draftCol70WallMm < minWall || _draftCol70WallMm > 8.0m) issues.Add($"立柱壁厚须在 {minWall:0.#}~8.0 mm 之间");
        if (_draftWebWallMm < minWall || _draftWebWallMm > 8.0m) issues.Add($"斜腹杆壁厚须在 {minWall:0.#}~8.0 mm 之间");
        if (_draftTowerWallMm < minWall || _draftTowerWallMm > 8.0m) issues.Add($"端塔壁厚须在 {minWall:0.#}~8.0 mm 之间");
        if (_draftPortalTfMm is < 5.5m or > 8.5m) issues.Add("门架翼缘厚 tf 须在 5.5~8.5 mm 之间");
        if (_draftPortalTwMm is < 7.0m or > 10.0m) issues.Add("门架腹板厚 tw 须在 7.0~10.0 mm 之间（>10 mm 会与槽钢穿模）");

        var minPlate = plateMat.IsAluminum ? Math.Max(5.0m, plateMat.MinWalkwayPlateMm) : plateMat.MinWalkwayPlateMm;
        var midT = _isPlateSplitMode ? _draftPlateMidThickMm : _draftPlateThickMm;
        var incT = _isPlateSplitMode ? _draftPlateIncThickMm : _draftPlateThickMm;
        var kickT = _isPlateSplitMode ? _draftPlateKickThickMm : _draftPlateThickMm;
        if (midT < minPlate || midT > 8.0m) issues.Add($"{plateMat.Code} 中部主平台板厚须在 {minPlate:0.#}~8.0 mm 之间（3.5 kN 踩踏红线）");
        if (incT < minPlate || incT > 8.0m) issues.Add($"{plateMat.Code} 斜坡踏步板厚须在 {minPlate:0.#}~8.0 mm 之间（3.5 kN 踩踏红线）");
        if (kickT < 2.0m || kickT > 6.0m) issues.Add("防坠踢脚板厚须在 2.0~6.0 mm 零干涉工艺范围内");

        if (_draftGuardrailOuterMm is < 30.0m or > 40.0m) issues.Add("安全护栏外廓边长须在 30~40 mm 贴面防穿模范围内");
        if (_draftGuardrailWallMm is < 2.5m or > 4.5m) issues.Add("安全护栏壁厚须在 2.5~4.5 mm 之间");
        if (_draftFlangeThickMm is < 16.0m or > 24.0m) issues.Add("对接法兰板厚须在 16~24 mm 之间");
        if (_draftRatedLiveLoadKg is < 800.0 or > 4000.0) issues.Add("额定作业活载须在 800~4000 kg 之间");

        return issues.Count == 0;
    }

    private int CountChangedDraftFieldsVsBaseline()
    {
        var n = 0;
        if (IsUpperOuterModified) n++;
        if (IsUpperHeightModified && _isUpperRectangularMode) n++;
        if (IsUpperWallModified) n++;
        if (IsLowerOuterModified) n++;
        if (IsLowerHeightModified && _isLowerRectangularMode) n++;
        if (IsLowerWallModified) n++;
        if (IsCol70Modified) n++;
        if (IsWebModified) n++;
        if (IsTowerModified) n++;
        if (IsPortalTfModified) n++;
        if (IsPortalTwModified) n++;
        if (IsPlateMidModified) n++;
        if (_isPlateSplitMode && IsPlateIncModified) n++;
        if (_isPlateSplitMode && IsPlateKickModified) n++;
        if (IsGuardOuterModified) n++;
        if (IsGuardWallModified) n++;
        if (IsFlangeModified) n++;
        if (IsLiveLoadModified) n++;
        if (IsServiceBoundaryModified) n++;
        return n;
    }

    private static double EstimateHangingMassKg(FiveDomainParameterTarget t)
    {
        var trussMat = VehicleMaterialCatalogService.GetMaterial(t.TrussMaterialCode, "Q355B");
        var guardMat = VehicleMaterialCatalogService.GetMaterial(string.IsNullOrWhiteSpace(t.GuardrailMaterialCode) ? t.TrussMaterialCode : t.GuardrailMaterialCode, "Q355B");
        var plateMat = VehicleMaterialCatalogService.GetMaterial(t.EffectivePlateMaterialCode, "Q355B");

        static double AreaRhs(decimal b, decimal h, decimal tw) => (double)(2m * tw * (b + h - 2m * tw));
        var scaleG1 = AreaRhs(t.UpperB, t.UpperH, t.UpperT) / AreaRhs(70m, 70m, 5m);
        var scaleG2 = AreaRhs(t.LowerB, t.LowerH, t.LowerT) / AreaRhs(70m, 70m, 5m);
        var scaleCol = AreaRhs(70m, 70m, t.Col70T) / AreaRhs(70m, 70m, 5m);
        var scaleWeb = AreaRhs(50m, 50m, t.WebT) / AreaRhs(50m, 50m, 5m);
        var scaleTow = AreaRhs(50m, 50m, t.TowerT) / AreaRhs(50m, 50m, 5m);
        var guardB = t.GuardrailB > 0m ? t.GuardrailB : 30m;
        var scaleGrd = AreaRhs(guardB, guardB, t.GuardrailT) / AreaRhs(30m, 30m, 3m);

        var trussRatio = trussMat.DensityRatioVsSteel;
        var guardRatio = guardMat.DensityRatioVsSteel;
        var plateRatio = plateMat.DensityRatioVsSteel;

        var mPrimary = (577.10 * scaleG1 + 543.53 * scaleG2 + 182.82 * scaleCol + 1277.57 * scaleWeb + 805.42 * scaleTow + 878.92) * trussRatio;
        var mGuard = 208.34 * scaleGrd * guardRatio;
        var plateEndT = plateRatio < 0.50 ? (double)t.PlateMidT : 4.0;
        var mPlate = (316.63 * ((double)t.PlateMidT / 4.0) + 675.86 * ((double)t.PlateIncT / 4.0) + 95.44 * ((double)t.EffectivePlateKickT / 4.0)) * plateRatio + 26.03 * (plateEndT / 4.0);
        return mPrimary + mGuard + mPlate;
    }

    private static int CountChangedDomainsVsBaseline(FiveDomainStateRecord s)
    {
        var n = 0;
        if (s.UpperB != 70m || s.UpperH != 70m || s.UpperT != 5m) n++;
        if (s.LowerB != 70m || s.LowerH != 70m || s.LowerT != 5m) n++;
        if (s.Col70T != 5m) n++;
        if (s.WebT != 5m) n++;
        if (s.TowerT != 5m) n++;
        if (s.PortalTf != 7m || s.PortalTw != 10m) n++;
        if (s.PlateMidT != 4m || s.PlateIncT != 4m || s.EffectivePlateKickT != 4m) n++;
        if (s.GuardrailB != 30m || s.GuardrailT != 3m || s.FlangeT != 20m) n++;
        return n;
    }

    private static string NormalizeCorrosionKey(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "Moderate";
        if (raw.Contains("Mild", StringComparison.OrdinalIgnoreCase) || raw.Contains("轻", StringComparison.Ordinal)) return "Mild";
        if (raw.Contains("Severe", StringComparison.OrdinalIgnoreCase) || raw.Contains("重", StringComparison.Ordinal) || raw.Contains("沿海", StringComparison.Ordinal)) return "Severe";
        return "Moderate";
    }

    private static string FormatCorrosionShort(string key) => key switch
    {
        "Mild" => "轻腐蚀",
        "Severe" => "重腐蚀",
        _ => "中腐蚀"
    };

    private string BuildPlatePromptFragment()
    {
        var midT = _isPlateSplitMode ? _draftPlateMidThickMm : _draftPlateThickMm;
        var incT = _isPlateSplitMode ? _draftPlateIncThickMm : _draftPlateThickMm;
        var kickT = _isPlateSplitMode ? _draftPlateKickThickMm : _draftPlateThickMm;
        if (midT == incT && incT == kickT)
        {
            return $"走道板 {midT:0.#}mm";
        }
        return kickT == incT
            ? $"中跨走道板 {midT:0.#}mm，斜坡走道板 {incT:0.#}mm"
            : $"中跨走道板 {midT:0.#}mm，斜坡走道板 {incT:0.#}mm，防坠踢脚板 {kickT:0.#}mm";
    }

    private string BuildGuardrailPromptFragment() =>
        _draftGuardrailOuterMm == 30.0m
            ? $"护栏壁厚 {_draftGuardrailWallMm:0.#}mm"
            : $"护栏 {_draftGuardrailOuterMm:0.#}x{_draftGuardrailOuterMm:0.#}x{_draftGuardrailWallMm:0.#}mm";

    private string BuildNaturalVerificationPromptFromDraft()
    {
        var upperH = EffectiveUpperHeightMm;
        var lowerH = EffectiveLowerHeightMm;
        var corrLabel = FormatCorrosionShort(_draftCorrosionLevel);
        var windGrade = _draftWindPressurePa >= 235.0 ? "8级风" : (_draftWindPressurePa >= 160.0 ? "7级风" : "6级风");
        return $"用本地 ANSYS 实算复核自定义整车参数：上弦 {_draftUpperOuterMm:0}x{upperH:0}x{_draftUpperWallMm:0.#}，下弦 {_draftLowerOuterMm:0}x{lowerH:0}x{_draftLowerWallMm:0.#}，端柱壁厚 {_draftCol70WallMm:0.#}mm，腹杆壁厚 {_draftWebWallMm:0.#}mm，端塔壁厚 {_draftTowerWallMm:0.#}mm，{BuildPlatePromptFragment()}，门架翼缘 {_draftPortalTfMm:0.#}mm，门架腹板 {_draftPortalTwMm:0.#}mm，{BuildGuardrailPromptFragment()}，法兰 {_draftFlangeThickMm:0.#}mm，额定载重 {_draftRatedLiveLoadKg:0}kg，腐蚀环境 {corrLabel}，疲劳级别 {_draftFatigueWorkClass}，工作风压 {_draftWindPressurePa:0}Pa（{windGrade}，含四维全套模态与疲劳）";
    }

    private string BuildNaturalCadSyncPromptFromDraft()
    {
        var upperH = EffectiveUpperHeightMm;
        var lowerH = EffectiveLowerHeightMm;
        return $"把上弦改成 {_draftUpperOuterMm:0}x{upperH:0}x{_draftUpperWallMm:0.#}，下弦改成 {_draftLowerOuterMm:0}x{lowerH:0}x{_draftLowerWallMm:0.#}，端柱壁厚 {_draftCol70WallMm:0.#}mm，腹杆壁厚 {_draftWebWallMm:0.#}mm，端塔壁厚 {_draftTowerWallMm:0.#}mm，{BuildPlatePromptFragment()}，门架翼缘 {_draftPortalTfMm:0.#}mm，门架腹板 {_draftPortalTwMm:0.#}mm，{BuildGuardrailPromptFragment()}，法兰 {_draftFlangeThickMm:0.#}mm，同步修改 SolidWorks 模型";
    }
}
