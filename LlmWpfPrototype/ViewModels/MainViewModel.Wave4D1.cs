using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private CleanPiGpGateReadback? _csCleanGate;
    private byte[]? _screenedDesign;
    private int _gateRevision;
    public bool CsPiGpHasPrediction => _csCleanGate is { Prediction: not null, SurrogateRejected: false };
    public bool CsPiGpIsRejected => _csCleanGate?.SurrogateRejected == true;
    public string CsPiGpStatusText => _csCleanGate?.RawStatus switch
    {
        CleanPiGpGateService.InDomainHighConfidence => "域内高置信 · 可预筛排序",
        CleanPiGpGateService.BorderlineActiveVerifyRequired => "边界样本 · 须独立实算复核",
        CleanPiGpGateService.OodRejectSurrogateDirectAnsysOnly => "域外样本 · 代理拒判，须直算 ANSYS",
        _ => CsOodGateStatus.Contains("不可用") ? "预筛不可用 · 须直算 ANSYS" : "等待当前构型预筛"
    };
    public string CsPiGpTrainingPoolText => _csCleanGate is null ? "仅读取 Clean 实算样本" :
        $"{_csCleanGate.TrainingPoolSize} 条 Clean 实算池" + (_csCleanGate.TrainingPoolSize == 42 ? "（回退）" : "");
    public string CsPiGpPredictionSummary => _csCleanGate?.Prediction is { } p
        ? $"悬挂质量 {p.MassKg.Mean:0.0} kg · UCB95 {p.MassKg.Ucb95:0.0} kg\n" +
          $"LC2 挠度 {p.Lc2GlobalUyminMm.Mean:0.00} mm · UCB95 {p.Lc2GlobalUyminMm.Ucb95:0.00} mm\n" +
          $"组合应力 {p.ComboBPeakMpa.Mean:0.0} MPa · UCB95 {p.ComboBPeakMpa.Ucb95:0.0} MPa"
        : "悬挂质量 —　 LC2 挠度 —　 组合应力 —";
    public string CsPiGpMass => _csCleanGate?.Prediction is { } p ? $"{p.MassKg.Mean:0.0}" : "—";
    public string CsPiGpMassUcb => _csCleanGate?.Prediction is { } p ? $"{p.MassKg.Ucb95:0.0}" : "—";
    public string CsPiGpDeflection => _csCleanGate?.Prediction is { } p ? $"{p.Lc2GlobalUyminMm.Mean:0.00}" : "—";
    public string CsPiGpDeflectionUcb => _csCleanGate?.Prediction is { } p ? $"{p.Lc2GlobalUyminMm.Ucb95:0.00}" : "—";
    public string CsPiGpStress => _csCleanGate?.Prediction is { } p ? $"{p.ComboBPeakMpa.Mean:0.0}" : "—";
    public string CsPiGpStressUcb => _csCleanGate?.Prediction is { } p ? $"{p.ComboBPeakMpa.Ucb95:0.0}" : "—";
    private static string Interval(CleanPiGpScalarPrediction? p) =>
        p is null ? "—" : $"{p.Lower95:0.##} – {p.Upper95:0.##}  (σ {p.Std:0.00})";
    public string CsPiGpMassInterval => Interval(_csCleanGate?.Prediction?.MassKg);
    public string CsPiGpDeflectionInterval => Interval(_csCleanGate?.Prediction?.Lc2GlobalUyminMm);
    public string CsPiGpStressInterval => Interval(_csCleanGate?.Prediction?.ComboBPeakMpa);
    public string CsPiGpExpertDetails
    {
        get
        {
            static string Value(double v) => double.IsFinite(v) ? v.ToString("0.0000") : "不适用";
            return _csCleanGate is { } g
                ? $"ARD 距离 {Value(g.Decision.MaxArdDistance)}　核相关性 {Value(g.Decision.MaxKernelCorrelation)}　相对不确定度 {Value(g.Decision.RelativePredictionUncertainty)}\n" +
                  $"{g.TrainingPoolSource} · {g.RawStatus}"
                : "等待结构化门控结果";
        }
    }
    public bool CsShowPiGpExpertDetails => IsExpertReviewMode && _csCleanGate is not null;

    private void ApplyCleanGateReadback(CleanPiGpGateReadback? value)
    {
        ++_gateRevision;
        _csCleanGate = value;
        _screenedDesign = value is null ? null : CurrentGateRequest();
        if (value is not null) CsOodGateStatus = value.StatusText;
        foreach (var field in new[] { nameof(CsPiGpHasPrediction), nameof(CsPiGpIsRejected), nameof(CsPiGpStatusText),
            nameof(CsPiGpTrainingPoolText), nameof(CsPiGpPredictionSummary), nameof(CsPiGpExpertDetails),
            nameof(CsPiGpMass), nameof(CsPiGpMassUcb), nameof(CsPiGpDeflection), nameof(CsPiGpDeflectionUcb),
            nameof(CsPiGpStress), nameof(CsPiGpStressUcb), nameof(CsShowPiGpExpertDetails),
            nameof(CsPiGpMassInterval), nameof(CsPiGpDeflectionInterval), nameof(CsPiGpStressInterval) })
            OnPropertyChanged(field);
    }

    private async Task QueueSectionScreeningAsync()
    {
        int revision = ++_gateRevision;
        await Task.Delay(350);
        if (revision == _gateRevision && DesignCanvasStep is 2 or 3 && IsDesignCanvasOpen && !IsCrossSectionBusy)
            await RefreshCleanGateAsync();
    }
}
