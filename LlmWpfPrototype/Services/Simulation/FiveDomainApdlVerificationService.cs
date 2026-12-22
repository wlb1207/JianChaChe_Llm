using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Services.Simulation;

public sealed record FiveDomainVerificationRequest(
    string CaseLabel,
    string SchemeLabel,
    string ScenarioTag,
    FiveDomainParameterTarget TargetParameters,
    CorrosionEnvironmentLevel CorrosionLevel,
    string ResolutionSource,
    bool IncludeModal = false,
    bool RenderContours = true,
    bool ModalPrestressed = true,
    bool IncludeFatigue = true,
    string FatigueWorkClass = "E4",
    string ScenarioMappingNote = "",
    bool IncludeShellContours = true,
    bool BypassFingerprintCache = false,
    bool ForceRecompute = false,
    bool AutoOpenAnsysGuiAfterSolve = false);

public sealed record ShellLc7ZoneAuditResult(
    bool HasShellModel,
    bool DataComplete,
    bool Passed,
    double AllowableMpa,
    double MaxStressMpa,
    double MaxRelDeflMm,
    string ControllingZoneName,
    IReadOnlyList<string> MissingZones,
    IReadOnlyList<string> ExceededZones,
    string VerdictSummary);

public sealed record PostSolveDiagnosisResult(
    string SummaryMarkdown,
    FiveDomainParameterTarget? SuggestedNextTarget,
    string? SuggestedNextLabel,
    string? SuggestedNextActionLabel,
    string DiagnosisSource = "本地物理校核");

public sealed record FiveDomainVerificationReport(
    bool Succeeded,
    string CaseLabel,
    string SchemeLabel,
    string ScenarioTag,
    FiveDomainParameterTarget TargetParameters,
    CorrosionEnvironmentLevel CorrosionLevel,
    long ElapsedMs,
    double MassTotalKg,
    double DeltaMassKg,
    double DeltaMassPct,
    double MassSteelKg,
    double MassPlateKg,
    double Lc1StressMpa,
    double Lc1EtaPct,
    double Lc1DeflectionMm,
    double Lc2StressMpa,
    double Lc2EtaPct,
    double Lc2DeflectionMm,
    double Lc2WindSwayMm,
    double Lc3StressMpa,
    double Lc3DeflectionMm,
    double Lc4StressMpa,
    double Lc4EtaPct,
    double Lc4DeflectionMm,
    double Lc5LiveDeflectionMm,
    double Lc1G1StressMpa,
    double Lc1G2StressMpa,
    double Lc1G2CStressMpa,
    double Lc1G3StressMpa,
    double Lc1G4StressMpa,
    double Lc2G1StressMpa,
    double Lc2G2StressMpa,
    double Lc2G2CStressMpa,
    double Lc2G3StressMpa,
    double Lc2G4StressMpa,
    bool CompliancePassed,
    string ComplianceVerdict,
    IReadOnlyList<string> ComplianceNotes,
    string ErrorMessage = "",
    double MassPortalKg = 0.0,
    double MassGuardrailKg = 0.0,
    double MassVehicleKg = 0.0,
    double PortalStressLc1Mpa = 0.0,
    double PortalStressLc2Mpa = 0.0,
    double PortalStressLc4Mpa = 0.0,
    string CaseDirectory = "",
    string DbFilePath = "",
    string ContourDisplacementSourcePath = "",
    string ContourStressSourcePath = "",
    string ContourModalSourcePath = "",
    IReadOnlyList<double>? ModalFrequenciesHz = null,
    string ModalEffMassSummary = "",
    PostSolveDiagnosisResult? AutoDiagnosis = null,
    string ContourFatigueSourcePath = "",
    string ContourModal2SourcePath = "",
    string ContourModal3SourcePath = "",
    bool ModalPrestressed = false,
    string ModalResonanceSummary = "",
    DualStandardFatigueReport? FatigueReport = null,
    string ScenarioMappingNote = "",
    string ContourShellArchSourcePath = "",
    string ContourWalkwayLc7SourcePath = "",
    int ShellElementCount = 0,
    double ShellMassKg = 0.0,
    double ShellAllowableMpa = 0.0,
    double ShellLc1P35StressMpa = 0.0,
    double ShellLc7P35StressMpa = 0.0,
    double ShellLc7P35WrelMm = 0.0,
    double ShellLc7P17StressMpa = 0.0,
    double ShellLc7P17WrelMm = 0.0,
    double ShellLc7P11StressMpa = 0.0,
    double ShellLc7P18StressMpa = 0.0,
    double ShellLc7P16StressMpa = 0.0,
    bool ShellLc7Passed = true,
    WholeVehicleSafetyAuditResult? SafetyAudit = null,
    double EstimatedVehicleCostRmb = 0.0,
    string TemplateSha256 = "",
    string ParamFingerprint = "",
    string RequestedFatigueWorkClass = "E4",
    bool ModalDataComplete = false,
    bool ModalResonancePassed = false,
    string ContourShellMidZoomSourcePath = "",
    string ContourShellHatchZoomSourcePath = "")
{
    // Local operational status only. Never include paths or storage metadata
    // in the persisted mechanical data or the model's engineering context.
    internal string ArchiveNote { get; init; } = "";
    internal const string CacheTrace = "命中 SQLite 参数指纹缓存";
    public DateTimeOffset? StartedAt { get; init; }
    public DateTimeOffset? CompletedAt { get; init; }
    public bool IsFromCache { get; init; }
    public DateTimeOffset? OriginalRunTimestamp { get; init; }
    public double? PlotLc2UsumMaxMm { get; init; }
    public double? PlotLc2SeqvMaxMpa { get; init; }
    public double? PlotFatigueSeqvMaxMpa { get; init; }
    public double? PlotLc7SeqvMaxMpa { get; init; }

    // PLNSOL SMX and the engineering check can use different result sets and components.
    // For old cases without a plot readback avoid presenting a check value as the legend peak.
    public string DisplacementCaption() => PlotLc2UsumMaxMm is { } u
        ? $"LC2_3D合位移云图（USUM={u:0.00}mm·竖向挠度{Lc2DeflectionMm:0.00}mm）.png"
        : $"LC2_3D合位移云图（USUM·竖向挠度{Lc2DeflectionMm:0.00}mm）.png";

    public string StressCaption()
    {
        const string title = "LC2_3D主桁架等效应力云图";
        if (PlotLc2SeqvMaxMpa is not { } peak) return title + ".png";
        return $"{peak:0.00}" == $"{Lc2StressMpa:0.00}"
            ? $"{title}（{peak:0.00}MPa）.png"
            : $"{title}（峰值{peak:0.00}MPa·主控{Lc2StressMpa:0.00}MPa）.png";
    }

    public FiveDomainSimulationRecord ToPersistedRecord(
        string? contourDisplacementRelPath = null,
        string? contourStressRelPath = null,
        string? contourModalRelPath = null,
        string? contourFatigueRelPath = null,
        string? contourModal2RelPath = null,
        string? contourModal3RelPath = null,
        string? contourShellArchRelPath = null,
        string? contourWalkwayLc7RelPath = null)
    {
        var effectiveTpl = string.IsNullOrWhiteSpace(TemplateSha256)
            ? FiveDomainApdlVerificationService.ReviewedTemplateSha256
            : TemplateSha256.Trim();
        var effectiveFp = string.IsNullOrWhiteSpace(ParamFingerprint)
            ? EngineeringDatabaseService.ComputeParameterFingerprint(TargetParameters, CorrosionLevel, effectiveTpl)
            : ParamFingerprint.Trim();
        var effectiveFatigueClass = FatigueAndModalEvaluationService.NormalizeWorkClass(
            !string.IsNullOrWhiteSpace(FatigueReport?.WorkClass) ? FatigueReport.WorkClass : RequestedFatigueWorkClass);
        var lc7Audit = FiveDomainApdlVerificationService.EvaluateShellLc7(
            ShellElementCount,
            ShellLc7P35StressMpa,
            ShellLc7P17StressMpa,
            ShellLc7P11StressMpa,
            ShellLc7P18StressMpa,
            ShellLc7P16StressMpa,
            ShellAllowableMpa,
            ShellLc7P35WrelMm,
            ShellLc7P17WrelMm,
            requireShellModel: true);
        var effectiveLc7Passed = ShellLc7Passed && lc7Audit.DataComplete && lc7Audit.Passed;
        var modalAudit = FatigueAndModalEvaluationService.EvaluateModalResonance(ModalFrequenciesHz, ModalPrestressed);
        var effectiveModalSummary = !string.IsNullOrWhiteSpace(ModalResonanceSummary)
            ? ModalResonanceSummary
            : modalAudit.Summary;

        return new()
        {
            CaseLabel = CaseLabel,
            SchemeLabel = SchemeLabel,
            ScenarioTag = ScenarioTag,
            ParamFingerprint = effectiveFp,
            TemplateSha256 = effectiveTpl,
            StartedAt = StartedAt, CompletedAt = CompletedAt, IsFromCache = IsFromCache,
            OriginalRunTimestamp = OriginalRunTimestamp,
            ExecutedAt = (OriginalRunTimestamp ?? CompletedAt)?.LocalDateTime ?? DateTime.Now,
            PlotLc2UsumMaxMm = PlotLc2UsumMaxMm, PlotLc2SeqvMaxMpa = PlotLc2SeqvMaxMpa,
            PlotFatigueSeqvMaxMpa = PlotFatigueSeqvMaxMpa, PlotLc7SeqvMaxMpa = PlotLc7SeqvMaxMpa,
            ElapsedMs = ElapsedMs,
            Succeeded = Succeeded,
            Parameters = FiveDomainStateRecord.FromParameterTarget(
                TargetParameters,
                $"ANSYS实算({SchemeLabel})",
                corrosionLevel: CorrosionLevel.ToString(),
                fatigueWorkClass: effectiveFatigueClass),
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
        Lc2FigureHashes = Succeeded ? Lc2ContourSet.Archive(CaseDirectory) : [],
        ContourDisplacementRelativePath = contourDisplacementRelPath ?? string.Empty,
        ContourStressRelativePath = contourStressRelPath ?? string.Empty,
        ContourFatigueRelativePath = contourFatigueRelPath ?? string.Empty,
        ContourModalRelativePath = contourModalRelPath ?? string.Empty,
        ContourModal2RelativePath = contourModal2RelPath ?? string.Empty,
        ContourModal3RelativePath = contourModal3RelPath ?? string.Empty,
        ContourShellArchRelativePath = contourShellArchRelPath ?? string.Empty,
        ContourWalkwayLc7RelativePath = contourWalkwayLc7RelPath ?? string.Empty,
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
        ShellLc7Passed = effectiveLc7Passed,
        OverturningKCase1 = SafetyAudit?.KOverturningCase1 ?? 0.0,
        OverturningKCase2 = SafetyAudit?.KOverturningCase2 ?? 0.0,
        LightRailReactionKn = SafetyAudit?.LightRailReactionKn ?? 0.0,
        LowerChordBucklingEtaPct = SafetyAudit?.LowerChordBucklingEtaPct ?? 0.0,
        WebBucklingEtaPct = SafetyAudit?.WebBucklingEtaPct ?? 0.0,
        WholeVehicleSafetyPassed = SafetyAudit?.OverallHardPassed ?? true,
        EstimatedVehicleCostRmb = EstimatedVehicleCostRmb,
        ModalFrequenciesHz = ModalFrequenciesHz is { Count: > 0 } ? [.. ModalFrequenciesHz] : [],
        ModalDataComplete = modalAudit.HasModalData,
        ModalResonancePassed = modalAudit.ResonancePassed,
        ModalPrestressed = ModalPrestressed,
        ModalEffMassSummary = ModalEffMassSummary,
        ModalResonanceSummary = effectiveModalSummary,
        FatigueWorkClass = effectiveFatigueClass,
        FatigueEvaluatedElementCount = FatigueReport?.EvaluatedElementCount ?? 0,
        FatigueMinSafetyFactorK3 = FatigueReport?.MinSafetyFactorK3 ?? 0.0,
        FatigueMinSafetyFactorK4 = FatigueReport?.MinSafetyFactorK4 ?? 0.0,
        FatigueMaxDeltaSigmaMpa = FatigueReport?.MaxDeltaSigmaMpa ?? 0.0,
        FatigueControllingDomain = FatigueReport?.ControllingDomain is { } cd
            ? (cd.ControllingElementId is int eid ? $"{cd.DomainName} (#{eid})" : cd.DomainName)
            : string.Empty,
        FatiguePassedK3 = FatigueReport?.PassedK3 ?? false,
        FatigueVerdict = FatigueReport?.VerdictSummary ?? string.Empty,
        FatigueDomains = FatigueReport?.Domains.Select(d => new PersistedFatigueDomainRow
        {
            DomainId = d.DomainId,
            DomainName = d.DomainName,
            ControllingElementId = d.ControllingElementId,
            ControllingLocationMm = d.ControllingLocationMm ?? string.Empty,
            SigmaMinMpa = d.SigmaMinMpa,
            SigmaMaxMpa = d.SigmaMaxMpa,
            DeltaSigmaMpa = d.DeltaSigmaMpa,
            StressRatioR = d.StressRatioR,
            AllowableK3Mpa = d.AllowableK3Mpa,
            SafetyFactorK3 = d.SafetyFactorK3,
            AllowableK4Mpa = d.AllowableK4Mpa,
            SafetyFactorK4 = d.SafetyFactorK4,
            LifeTextK4 = d.FormatLifeText(d.EstimatedCyclesK4)
        }).ToList() ?? [],
        AutoDiagnosisSummary = AutoDiagnosis?.SummaryMarkdown ?? string.Empty
        };
    }

    /// <summary>
    /// Formats a disclosure-safe (zero drive paths, zero [E#] tags) engineering receipt for chat UI.
    /// </summary>
    public string ToChatReceiptMarkdown()
    {
        if (!Succeeded)
        {
            return $"本地 ANSYS 整车多工况实算复核未完成（算例编号：`{CaseLabel}`）。\n原因：{SanitizePathFreeMessage(ErrorMessage)}";
        }

        var t = TargetParameters;
        var state = FiveDomainStateRecord.FromParameterTarget(t, SchemeLabel);
        var trussMat = VehicleMaterialCatalogService.GetMaterial(t.TrussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(t.PortalMaterialCode, "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(t.TrussMaterialCode, t.PortalMaterialCode, t.GuardrailMaterialCode, t.EffectivePlateMaterialCode);
        var dmSign = DeltaMassKg >= 0 ? "+" : string.Empty;
        var verdictIcon = CompliancePassed ? "✅" : "⚠️";
        var sb = new StringBuilder();

        sb.AppendLine($"### {verdictIcon} 本地 ANSYS 18.0 整车多工况实算复核回执 · {SchemeLabel}");
        sb.AppendLine();
        if (IsFromCache)
        {
            var original = OriginalRunTimestamp?.ToLocalTime().ToString("yyyy-MM-dd HH:mm:ss") ?? "未记录";
            sb.AppendLine($"**命中经验库历史实算缓存 · 原实算时间 {original}**（本轮未启动求解器）");
        }
        else if (StartedAt is { } start && CompletedAt is { } end)
        {
            var finish = end.ToLocalTime().ToString(start.LocalDateTime.Date == end.LocalDateTime.Date ? "HH:mm:ss" : "yyyy-MM-dd HH:mm:ss");
            sb.AppendLine($"**实时本机新算 · {start.ToLocalTime():yyyy-MM-dd HH:mm:ss} → {finish}（耗时 {ElapsedMs / 1000.0:0.0} s）**");
        }
        sb.AppendLine();
        var scenarioNote = IsFromCache && ScenarioMappingNote.StartsWith(CacheTrace, StringComparison.Ordinal)
            ? ScenarioMappingNote[CacheTrace.Length..].TrimStart() : ScenarioMappingNote;
        if (!string.IsNullOrWhiteSpace(scenarioNote))
            sb.AppendLine($"- {scenarioNote}");
        var stressMarginB = Math.Max(0.0, 100.0 - Lc2EtaPct);
        var deflMarginB = Math.Max(0.0, (matVal.CantileverTotalDeflectionLimitMm - Lc2DeflectionMm) / Math.Max(1.0, matVal.CantileverTotalDeflectionLimitMm) * 100.0);
        var weightPlain = DeltaMassKg < -0.5
            ? $"较平台钢制母型净减重 **{Math.Abs(DeltaMassKg):0.0} kg**（轻了 {Math.Abs(DeltaMassPct):0.0}%）"
            : DeltaMassKg > 0.5
                ? $"较平台钢制母型增重 **{DeltaMassKg:0.0} kg**（重了 {DeltaMassPct:0.0}%）"
                : "与平台钢制母型重量一致";
        var domainPairs = new (string Name, double Stress)[]
        {
            ("G1 上弦主梁", Lc2G1StressMpa),
            ("G2 下弦主梁", Lc2G2StressMpa),
            ("G2C 过渡端柱", Lc2G2CStressMpa),
            ("G3 斜腹杆", Lc2G3StressMpa),
            ("G4 端塔爬梯", Lc2G4StressMpa)
        };
        var tightestDom = domainPairs.OrderByDescending(d => d.Stress).First();
        var slackestDom = domainPairs.Where(d => d.Stress > 0.05).DefaultIfEmpty((Name: "G4 端塔爬梯", Stress: Lc2G4StressMpa)).OrderBy(d => d.Stress).First();
        var windLabel = t.WindPressurePa >= 240.0
            ? $"8级强阵风（{t.WindPressurePa:0} Pa）"
            : t.WindPressurePa >= 160.0
                ? $"7级强风（{t.WindPressurePa:0} Pa）"
                : $"6级风（{t.WindPressurePa:0} Pa）";
        sb.AppendLine($"- 📌 **白话决策速读**：下挂车体重 **{MassTotalKg:0.0} kg**（{weightPlain}）；在最严酷的「单侧偏载+{windLabel}」考验下，主结构{(CompliancePassed ? $"**全部过关**（还剩 **{stressMarginB:0}%** 强度安全余量、**{deflMarginB:0}%** 抗下垂刚度余量）" : "**存在超限项需调整**")}；受力最紧部位为 **{tightestDom.Name}**（{tightestDom.Stress:0.0} MPa），最富余部位为 **{slackestDom.Name}**（仅 {slackestDom.Stress:0.0} MPa）。");
        sb.AppendLine($"- **算例编号**：`{CaseLabel}`（BC3 左固定铰支+右滚动铰支，ESIZE=150 mm）");
        sb.AppendLine($"- **整车实算规格**：{state.CompactSummary} · 额定活载 **{t.RatedLiveLoadKg:0} kg** · 工作风压 **{windLabel}**");
        sb.AppendLine($"- **分部位材料配置**：{VehicleMaterialCatalogService.FormatMaterialProfileCompact(state)}");
        sb.AppendLine($"- **实算悬挂总重**：**{MassTotalKg:0.0} kg**（{(trussMat.IsAluminum ? "铝桁架本体" : "钢结构")} {MassSteelKg:0.0} kg + 走道板 {MassPlateKg:0.0} kg，相对基准 5587.6 kg 变化 **{dmSign}{DeltaMassKg:0.0} kg / {dmSign}{DeltaMassPct:0.00}%**）");
        if (MassVehicleKg > 0.1)
        {
            var vehDelta = MassVehicleKg - 6086.32;
            var vehSign = vehDelta >= 0 ? "+" : string.Empty;
            sb.AppendLine($"- **整车含上部门架与法兰总重**：**{MassVehicleKg:0.0} kg**（相对整车基准 6086.3 kg 变化 **{vehSign}{vehDelta:0.0} kg / {vehSign}{vehDelta / 6086.32 * 100.0:0.00}%**；上部 H150 门架 {MassPortalKg:0.0} kg，{t.GuardrailB:0.#}×{t.GuardrailB:0.#} 护栏 {MassGuardrailKg:0.0} kg）");
        }
        sb.AppendLine();
        var liveLimitTag = trussMat.IsAluminum ? "JT/T 1430 L'/250" : "JT/T 1430 L'/400";
        var totalLimitTag = trussMat.IsAluminum ? "JT/T 1430 铝桁架" : "GB/T 3811";
        sb.AppendLine($"| 受力场景（通俗说明 · 国标工况代号） | 主结构最大应力 (MPa) | 许用上限与已用比例 | 悬臂下垂挠度 (mm) | {windLabel}横向侧摆 / 红线校核 |");
        sb.AppendLine("| :--- | :---: | :---: | :---: | :---: |");
        sb.AppendLine($"| **常规对称满载（LC1 组合A 额定满载）** | {Lc1StressMpa:0.0} | {trussMat.AllowableComboAMpa:0.0} MPa（η={Lc1EtaPct:0.0}%） | **{Lc1DeflectionMm:0.00}** | ≤ {matVal.CantileverTotalDeflectionLimitMm:0.00} mm（{totalLimitTag}） |");
        sb.AppendLine($"| **偏载+横风最不利（LC2 组合B 偏载+{windLabel}）** | {Lc2StressMpa:0.0} | {trussMat.AllowableComboBMpa:0.0} MPa（η={Lc2EtaPct:0.0}%） | **{Lc2DeflectionMm:0.00}** | 侧摆 **{Lc2WindSwayMm:0.00} mm** |");
        sb.AppendLine($"| **超载行走验收（LC3 1.25× 动载试验）** | {Lc3StressMpa:0.0} | {trussMat.AllowableComboBMpa:0.0} MPa | {Lc3DeflectionMm:0.00} | 动载响应平稳 |");
        sb.AppendLine($"| **超载静压验收（LC4 1.50× 静载试验）** | {Lc4StressMpa:0.0} | {trussMat.AllowableComboCMpa:0.0} MPa（η={Lc4EtaPct:0.0}%） | {Lc4DeflectionMm:0.00} | 无屈服失稳 |");
        sb.AppendLine($"| **纯站人新增下垂（LC5 纯额定活载）** | — | — | **{Lc5LiveDeflectionMm:0.00}** | ≤ {matVal.CantileverLiveDeflectionLimitMm:0.00} mm（{liveLimitTag}） |");
        {
            var shAllow = ShellAllowableMpa > 1.0 ? ShellAllowableMpa : VehicleMaterialCatalogService.GetMaterial(t.EffectivePlateMaterialCode, "Q355B").AllowableComboAMpa;
            var lc7Audit = FiveDomainApdlVerificationService.EvaluateShellLc7(
                ShellElementCount,
                ShellLc7P35StressMpa, ShellLc7P17StressMpa, ShellLc7P11StressMpa, ShellLc7P18StressMpa, ShellLc7P16StressMpa,
                shAllow, ShellLc7P35WrelMm, ShellLc7P17WrelMm,
                requireShellModel: true);
            var shEta = lc7Audit.MaxStressMpa / Math.Max(1.0, shAllow) * 100.0;
            var lc7StatusCell = !lc7Audit.DataComplete
                ? $"⚠️ 数据不完整（缺 {string.Join("/", lc7Audit.MissingZones)}）"
                : (ShellLc7Passed && lc7Audit.Passed
                    ? (lc7Audit.MaxRelDeflMm > WalkwayPlateMechanicsService.ComfortDeflectionLimitMm ? "五区强度通过 · 脚感偏软" : "五区强度与脚感双优")
                    : $"⚠️ {lc7Audit.ControllingZoneName} 超限");
            sb.AppendLine($"| **走道踩踏实算（LC7 29块壳板 {t.StandingLoadN / 1000.0:0.#} kN）** | {lc7Audit.MaxStressMpa:0.0}（控制区 {lc7Audit.ControllingZoneName}） | {shAllow:0.0} MPa（η={shEta:0}%） | **{lc7Audit.MaxRelDeflMm:0.00}**（局部相对） | {lc7StatusCell} |");
        }
        sb.AppendLine();
        sb.AppendLine($"- **静力与规范综合合规判定**：**{ComplianceVerdict}**");
        if (SafetyAudit is { } sa)
        {
            sb.AppendLine($"- **整机抗倾覆、防抬轮与压杆屈曲前置核验**：{sa.CompactSummary}。");
        }
        if (EstimatedVehicleCostRmb > 100.0)
        {
            sb.AppendLine($"- **整车材料与制造估算成本**：约 **¥{EstimatedVehicleCostRmb / 10000.0:0.00} 万元**（含型钢/走道板/门架材料、涂装防腐及异材绝缘螺栓工艺估算）。");
        }
        if (ModalFrequenciesHz is { Count: > 0 })
        {
            var modalAuditReceipt = FatigueAndModalEvaluationService.EvaluateModalResonance(ModalFrequenciesHz, ModalPrestressed);
            var modeTag = ModalPrestressed ? "满载预应力模态（PSTRES,ON）" : "空载约束模态";
            var firstRow = string.Join(" / ", ModalFrequenciesHz.Take(6).Select((f, idx) => $"f{idx + 1}={f:0.000} Hz"));
            var modalFlag = modalAuditReceipt.ResonancePassed ? "✅ 避频通过" : "⚠️ 低频风振风险";
            sb.AppendLine($"- **模态动力学分析（{modeTag} · Block Lanczos 前 {ModalFrequenciesHz.Count} 阶 · {modalFlag}）**：`{firstRow}`（一阶基频 **{ModalFrequenciesHz[0]:0.000} Hz**，周期 **{1.0 / Math.Max(0.001, ModalFrequenciesHz[0]):0.00} s**）。");
            var effectiveModalSummary = !string.IsNullOrWhiteSpace(ModalResonanceSummary) ? ModalResonanceSummary : modalAuditReceipt.Summary;
            if (!string.IsNullOrWhiteSpace(effectiveModalSummary))
            {
                sb.AppendLine($"  - {effectiveModalSummary}");
            }
        }
        sb.AppendLine();
        sb.AppendLine(":::expert 展开查看各部位峰值应力、合规逐条核验、高阶模态与全车 6 域疲劳控制点坐标明细");
        sb.AppendLine($"- **主桁架各部位峰值应力（LC1 / LC2，{trussMat.Code}）**：G1 上弦 `{Lc1G1StressMpa:0.0} / {Lc2G1StressMpa:0.0} MPa`，G2 下弦 `{Lc1G2StressMpa:0.0} / {Lc2G2StressMpa:0.0} MPa`，G2C 端柱 `{Lc1G2CStressMpa:0.0} / {Lc2G2CStressMpa:0.0} MPa`，G3 腹杆 `{Lc1G3StressMpa:0.0} / {Lc2G3StressMpa:0.0} MPa`，G4 端塔 `{Lc1G4StressMpa:0.0} / {Lc2G4StressMpa:0.0} MPa`。");
        if (PortalStressLc2Mpa > 0.1)
        {
            sb.AppendLine($"- **上部 H150 门架耦合受力（{portalMat.Code}，LC1 / LC2 含风载 / LC4 1.5×静载）**：`{PortalStressLc1Mpa:0.0} / {PortalStressLc2Mpa:0.0} / {PortalStressLc4Mpa:0.0} MPa`（许用 {portalMat.AllowableComboAMpa:0.0} / {portalMat.AllowableComboBMpa:0.0} / {portalMat.AllowableComboCMpa:0.0} MPa）。");
        }
        if (ModalFrequenciesHz is { Count: > 6 })
        {
            var secondRow = string.Join(" / ", ModalFrequenciesHz.Skip(6).Select((f, idx) => $"f{idx + 7}={f:0.000} Hz"));
            sb.AppendLine($"- **高阶模态（7~{ModalFrequenciesHz.Count} 阶）**：`{secondRow}`");
        }
        if (!string.IsNullOrWhiteSpace(ModalEffMassSummary))
        {
            sb.AppendLine($"- **模态有效质量完备性**：{ModalEffMassSummary}");
        }
        foreach (var note in ComplianceNotes)
        {
            sb.AppendLine($"- {note}");
        }
        if (FatigueReport is not null)
        {
            sb.AppendLine();
            sb.AppendLine(FatigueReport.ToMarkdownTableAndNotes());
        }
        sb.AppendLine(":::");
        if (AutoDiagnosis is not null && !string.IsNullOrWhiteSpace(AutoDiagnosis.SummaryMarkdown))
        {
            sb.AppendLine();
            var isLlmDiag = AutoDiagnosis.DiagnosisSource.Contains("大模型", StringComparison.Ordinal) ||
                            AutoDiagnosis.DiagnosisSource.Contains("LLM", StringComparison.OrdinalIgnoreCase);
            var isOfflineNotice = AutoDiagnosis.DiagnosisSource.Contains("未连接", StringComparison.Ordinal) ||
                                  AutoDiagnosis.DiagnosisSource.Contains("暂不可达", StringComparison.Ordinal);
            var diagHeader = isLlmDiag
                ? $"🤖 **大模型实算深度反思与下一轮调参建议**（{AutoDiagnosis.DiagnosisSource}）"
                : isOfflineNotice
                    ? $"**云端反思状态**（{AutoDiagnosis.DiagnosisSource}）"
                    : "**智能后处理诊断与调参建议**";
            sb.AppendLine($"- {diagHeader}：{AutoDiagnosis.SummaryMarkdown}");
        }
        if (!string.IsNullOrWhiteSpace(ContourDisplacementSourcePath) ||
            !string.IsNullOrWhiteSpace(ContourStressSourcePath) ||
            !string.IsNullOrWhiteSpace(ContourFatigueSourcePath) ||
            !string.IsNullOrWhiteSpace(ContourModalSourcePath))
        {
            var contourKinds = new List<string>();
            if (!string.IsNullOrWhiteSpace(ContourDisplacementSourcePath) || !string.IsNullOrWhiteSpace(ContourStressSourcePath))
                contourKinds.Add("LC2 全彩 3D 位移与等效应力云图");
            if (!string.IsNullOrWhiteSpace(ContourFatigueSourcePath))
                contourKinds.Add("LC5 疲劳工况等效应力云图（LC1−LC6）");
            if (!string.IsNullOrWhiteSpace(ContourModalSourcePath))
                contourKinds.Add(!string.IsNullOrWhiteSpace(ContourModal2SourcePath) ? "前 1~3 阶 3D 模态振型云图" : "第 1 阶 3D 模态振型云图");
            sb.AppendLine();
            sb.AppendLine($"- **真实 3D 有限元云图**：{(IsFromCache ? "复用历史 ANSYS 18.0 云图" : "本机 ANSYS 18.0 已渲染")} · {string.Join("、", contourKinds)}（附于下方，点击可高清缩放预览，导出 Word 计算书时将自动嵌入）。");
        }
        sb.AppendLine();
        if (CompliancePassed)
        {
            sb.Append("本次未修改三维模型。可通过下方按钮同步到 SolidWorks、在 ANSYS GUI 中查看云图，或导出完整 APDL 命令流。");
        }
        else if (AutoDiagnosis?.SuggestedNextTarget is not null)
        {
            sb.Append("由于存在上述规范或局部承载红线提示，系统不建议直接按此参数写入三维模型；可直接点击下方按钮一键实算推荐的合规修正方案。");
        }
        else
        {
            sb.Append("由于存在上述规范或局部承载红线提示，系统不建议直接按此参数写入三维模型；请根据超限项调整参数或让大模型自主多轮寻优后再执行改模。");
        }

        return sb.ToString().TrimEnd();
    }

    private static string ExtractShortSchemePrompt(string schemeLabel)
    {
        var m = Regex.Match(schemeLabel, @"方案[A-F]", RegexOptions.CultureInvariant);
        return m.Success ? m.Value : "该方案";
    }

    private static string SanitizePathFreeMessage(string message)
    {
        if (string.IsNullOrWhiteSpace(message)) return "求解器执行异常，请查看高级调试日志。";
        // Strip Windows drive paths so chat UI never exposes local filesystem locations
        return Regex.Replace(message, @"[A-Za-z]:\\[^\s；;。，,]+", "[本地隔离算例目录]", RegexOptions.CultureInvariant);
    }
}

/// <summary>
/// Stage 3 Module B: Software in-loop real ANSYS 18.0+ 5-domain 4-loadcase verification engine.
/// Uses the hash-pinned, pure-ASCII Stage 2.5 calibrated APDL template via ApdlBatchRunner
/// (zero-warning/zero-error validation + metrics.csv extraction + 4-code compliance check).
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "ANSYS APDL 仿真协同",
    "四维有限元验证",
    "调用本机 ANSYS 执行满载、偏载抗风、动静载、显式走道壳板局部踩踏、循环疲劳与预应力模态全套实算复核，自动回传三维云图、受力与合规结论，也可随时启动本地 APDL 界面。",
    Order = 30)]
public static class FiveDomainApdlVerificationService
{
    public const string ReviewedTemplateRelativePath = @"Templates\jc_gd_ng_5domain_verified.inp";
    public const string ReviewedTemplateSha256 = "5F9BE4ED026D4887E99DAE2EC0BE43E4A4F90CEEF1C979957B9106AE78DE9C1D";

    private const double BaselineMassKg = 5587.65;
    private const double AllowableComboAMpa = 239.9;
    private const double AllowableComboBMpa = 264.9;
    private const double AllowableComboCMpa = 291.0;

    public static readonly IReadOnlyDictionary<string, string> RequiredMetricUnits =
        new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["mass_total"] = "kg",
            ["mass_steel"] = "kg",
            ["mass_plate"] = "kg",
            ["mass_g1"] = "kg",
            ["mass_g2"] = "kg",
            ["mass_g2c"] = "kg",
            ["mass_g3"] = "kg",
            ["mass_g4"] = "kg",
            ["lc1_smain"] = "MPa",
            ["lc1_uytip"] = "mm",
            ["lc1_sg1"] = "MPa",
            ["lc1_sg2"] = "MPa",
            ["lc1_sg2c"] = "MPa",
            ["lc1_sg3"] = "MPa",
            ["lc1_sg4"] = "MPa",
            ["lc2_smain"] = "MPa",
            ["lc2_uytip"] = "mm",
            ["lc2_uzmax"] = "mm",
            ["lc2_sg1"] = "MPa",
            ["lc2_sg2"] = "MPa",
            ["lc2_sg2c"] = "MPa",
            ["lc2_sg3"] = "MPa",
            ["lc2_sg4"] = "MPa",
            ["lc3_smain"] = "MPa",
            ["lc3_uytip"] = "mm",
            ["lc4_smain"] = "MPa",
            ["lc4_uytip"] = "mm",
            ["lc5_uytip"] = "mm",
            ["shell_elems"] = "count",
            ["shell_lc7_p35_mpa"] = "MPa",
            ["shell_lc7_p17_mpa"] = "MPa",
            ["shell_lc7_p11_mpa"] = "MPa",
            ["shell_lc7_p18_mpa"] = "MPa",
            ["shell_lc7_p16_mpa"] = "MPa"
        };

    private static readonly string[] NegativePhrases =
    [
        "不要", "别跑", "别算", "不要算", "不要跑", "先别", "取消", "不用", "不需要", "暂不", "不想"
    ];

    private static readonly string[] PureInfoPhrases =
    [
        "怎么", "如何", "怎样", "为什么", "教程", "语法", "是什么", "什么意思", "脚本", "代码", "只是问", "问问", "吗", "?", "？"
    ];

    private static readonly string[] SolverCuePhrases =
    [
        "ansys", "apdl", "有限元", "四工况", "4工况", "五工况", "5工况", "本地仿真", "仿真复核", "仿真校核", "仿真验证", "实算",
        "模态分析", "固有频率", "自振频率", "前6阶", "前六阶", "前12阶", "前十二阶", "12阶", "十二阶", "预应力模态",
        "疲劳", "寿命", "应力幅", "四维", "全套仿真", "全套实算"
    ];

    private static readonly string[] ModalCuePhrases =
    [
        "模态", "固有频率", "自振频率", "振型", "前6阶", "前六阶", "前12阶", "前十二阶", "12阶", "十二阶", "共振",
        "预应力模态", "四维", "全套仿真", "全套实算"
    ];

    private static readonly string[] ExecuteVerbPhrases =
    [
        "实算", "复核", "校核", "验证", "验算", "算一下", "算一算", "跑一下", "跑一遍", "跑个", "运行", "执行", "求解", "测一下", "重算",
        "模态分析", "做模态", "看前6阶", "看前六阶", "看前12阶", "看前十二阶", "算固有频率", "算自振频率",
        "做疲劳", "算疲劳", "查疲劳", "做四维", "四维全套", "全套实算", "全套仿真"
    ];

    private static readonly Regex FatigueWorkClassRegex = new(
        @"(?<![A-Za-z0-9])(?<cls>E[1-8])(?![A-Za-z0-9])",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex SchemeLetterRegex = new(
        @"(?:方案\s*(?<letter>[A-Fa-f])(?![A-Za-z])|(?<![A-Za-z])(?<letter>[A-Fa-f])\s*方案)",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex SchemeIndexRegex = new(
        @"(?:方案\s*(?<num>[1-3])(?![0-9])|第\s*(?<num>[1-3])\s*(?:套|个)?方案|(?<![0-9])(?<num>[1-3])\s*号方案)",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex ScenarioCodeRegex = new(
        @"\b(?<code>S0[1-8])\b",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex UpperSpecRegex = new(
        @"(?:上弦杆?|G1)[^0-9\r\n]{0,8}(?<b>\d{2,3})\s*[xX×*]\s*(?<h>\d{2,3})\s*[xX×*]\s*(?<t>\d(?:\.\d+)?)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex LowerSpecRegex = new(
        @"(?:下弦杆?|G2(?!C))[^0-9\r\n]{0,8}(?<b>\d{2,3})\s*[xX×*]\s*(?<h>\d{2,3})\s*[xX×*]\s*(?<t>\d(?:\.\d+)?)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex WebThickRegex = new(
        @"(?:腹杆|G3)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex TowerThickRegex = new(
        @"(?:端塔|端部塔架|塔架|桁架3|G4)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex Col70ThickRegex = new(
        @"(?:端柱|过渡柱|G2C)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PlateThickRegex = new(
        @"(?:走道板|花纹板|踏板|铺板|铝板|G6)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PlateMidThickRegex = new(
        @"(?:中部水平主平台板|中跨主平台板|中跨走道(?:花纹)?板|中部走道(?:花纹)?板|主平台(?:走道|花纹)?板|中跨(?:花纹)?板(?:厚)?|平段(?:走道|花纹)?板)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PlateIncThickRegex = new(
        @"(?:两侧斜坡踏步板|斜坡踏步板|斜坡走道(?:花纹)?板|斜坡(?:花纹)?板(?:厚)?|斜段走道(?:花纹)?板|斜段(?:花纹)?板(?:厚)?|踏步板(?:厚)?)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PlateKickThickRegex = new(
        @"(?:防坠踢脚板|侧边踢脚板|踢脚板|挡脚板)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PortalTfRegex = new(
        @"(?:门架[^0-9\r\n]{0,10})?(?:翼缘|t_?f)[^0-9\r\n]{0,8}(?<t>\d{1,2}(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex PortalTwRegex = new(
        @"(?:门架[^0-9\r\n]{0,10})?(?:腹板|t_?w)[^0-9\r\n]{0,8}(?<t>\d{1,2}(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex GuardSectionRegex = new(
        @"(?:护栏|扶手|栏杆|G7)[^0-9\r\n]{0,10}(?<b>\d{2})\s*[xX×*]\s*(?<h>\d{2})\s*[xX×*]\s*(?<t>\d(?:\.\d+)?)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex GuardOuterRegex = new(
        @"(?:护栏|扶手|栏杆|G7)(?:外廓|边长)[^0-9\r\n]{0,8}(?<b>\d{2}(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex GuardThickRegex = new(
        @"(?:护栏|扶手|栏杆|G7)[^0-9\r\n]{0,12}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex WindPaRegex = new(
        @"(?:风压|风载|工作风压|WIND_Q_PA)[^0-9\r\n]{0,8}(?<q>\d{2,3}(?:\.\d+)?)\s*(?:Pa|帕)?|(?<q>\d{2,3})\s*Pa",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex WindGradeRegex = new(
        @"(?<g>[678])\s*级(?:常规|强|阵)?风",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex FlangeThickRegex = new(
        @"(?:法兰板|对接法兰|拼接法兰|G8)[^0-9\r\n]{0,12}(?<t>\d{1,2}(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex LoadTonRegex = new(
        @"(?<v>\d+(?:\.\d+)?)\s*(?:t|吨)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex LoadKgRegex = new(
        @"(?<v>\d{4})\s*(?:kg|公斤|千克)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    public static string ResolveReviewedTemplatePath()
    {
        var baseCandidate = Path.Combine(AppPaths.BaseDirectory, ReviewedTemplateRelativePath);
        if (File.Exists(baseCandidate))
        {
            return baseCandidate;
        }

        var asmDir = Path.GetDirectoryName(typeof(FiveDomainApdlVerificationService).Assembly.Location);
        if (!string.IsNullOrWhiteSpace(asmDir))
        {
            var asmCandidate = Path.Combine(asmDir, ReviewedTemplateRelativePath);
            if (File.Exists(asmCandidate))
            {
                return asmCandidate;
            }
        }

        return Path.Combine(AppPaths.ProjectRoot, ReviewedTemplateRelativePath);
    }

    private static readonly Regex TemplateParamTokenRegex = new(
        @"@@PARAM:[A-Z][A-Z0-9_]{0,63}@@",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Lazy<(string ExactLine, Regex? TokenLineRegex)[]?> CachedReviewedTemplateSkeleton =
        new(() => BuildReviewedSkeleton(false));
    private static readonly Lazy<(string ExactLine, Regex? TokenLineRegex)[]?> CachedRuntimeSkeleton =
        new(() => BuildReviewedSkeleton(true));

    private static (string ExactLine, Regex? TokenLineRegex)[]? BuildReviewedSkeleton(bool runtime)
    {
        try
        {
            var tplPath = ResolveReviewedTemplatePath();
            if (!File.Exists(tplPath)) return null;
            var bytes = File.ReadAllBytes(tplPath);
            var actualHash = Convert.ToHexString(SHA256.HashData(bytes));
            if (!string.Equals(actualHash, ReviewedTemplateSha256, StringComparison.OrdinalIgnoreCase))
            {
                return null;
            }

            var source = Encoding.Latin1.GetString(bytes);
            if (runtime) source = FiveDomainRuntimeDeck.Apply(source);
            var lines = source.Replace("\r\n", "\n", StringComparison.Ordinal).Split('\n');
            var skeleton = new (string ExactLine, Regex? TokenLineRegex)[lines.Length];
            for (var i = 0; i < lines.Length; i++)
            {
                var line = lines[i];
                if (!line.Contains("@@PARAM:", StringComparison.Ordinal))
                {
                    skeleton[i] = (line, null);
                }
                else
                {
                    var sb = new StringBuilder("^");
                    var lastIdx = 0;
                    foreach (Match m in TemplateParamTokenRegex.Matches(line))
                    {
                        if (m.Index > lastIdx)
                        {
                            sb.Append(Regex.Escape(line[lastIdx..m.Index]));
                        }
                        sb.Append(@"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?");
                        lastIdx = m.Index + m.Length;
                    }
                    if (lastIdx < line.Length)
                    {
                        sb.Append(Regex.Escape(line[lastIdx..]));
                    }
                    sb.Append('$');
                    skeleton[i] = (line, new Regex(sb.ToString(), RegexOptions.Compiled | RegexOptions.CultureInvariant));
                }
            }
            return skeleton;
        }
        catch
        {
            return null;
        }
    }

    /// <summary>
    /// Accept either the historical or current complete skeleton of the sealed template.
    /// Only numeric parameter bindings can vary within either version.
    /// </summary>
    public static bool TryVerifyCaseDirectoryMatchesReviewedTemplate(
        string? caseDirectory,
        out string? verifiedTemplateSha256)
    {
        verifiedTemplateSha256 = null;
        if (string.IsNullOrWhiteSpace(caseDirectory) || !Directory.Exists(caseDirectory))
        {
            return false;
        }

        var modelPath = Path.Combine(caseDirectory, "model.dat");
        if (!File.Exists(modelPath))
        {
            return false;
        }

        var skeleton = CachedReviewedTemplateSkeleton.Value;
        if (skeleton is null || skeleton.Length == 0)
        {
            return false;
        }

        try
        {
            var info = new FileInfo(modelPath);
            if (info.Length <= 0 || info.Length > 5 * 1024 * 1024)
            {
                return false;
            }

            var actualLines = Encoding.Latin1.GetString(File.ReadAllBytes(modelPath))
                .Replace("\r\n", "\n", StringComparison.Ordinal)
                .Split('\n');
            if (actualLines.Length != skeleton.Length)
            {
                skeleton = CachedRuntimeSkeleton.Value;
                if (skeleton is null || actualLines.Length != skeleton.Length) return false;
            }

            for (var i = 0; i < skeleton.Length; i++)
            {
                var (exact, rx) = skeleton[i];
                if (rx is null)
                {
                    if (!string.Equals(actualLines[i], exact, StringComparison.Ordinal))
                    {
                        return false;
                    }
                }
                else if (!rx.IsMatch(actualLines[i]))
                {
                    return false;
                }
            }

            verifiedTemplateSha256 = ReviewedTemplateSha256;
            return true;
        }
        catch
        {
            return false;
        }
    }

    /// <summary>
    /// The E: workspace is required. Never fall back to a profile, F: or another disk.
    /// </summary>
    public static string ResolveIsolatedRunRoot(IEnumerable<string>? protectedPaths = null)
    {
        var protectedFull = (protectedPaths ?? [])
            .Where(p => !string.IsNullOrWhiteSpace(p) && Path.IsPathFullyQualified(p))
            .Select(p => Path.TrimEndingDirectorySeparator(Path.GetFullPath(p)))
            .ToArray();
        var candidate = SolverResultArchive.RequireLocal(Path.Combine(SolverResultArchive.RunsRoot, "app_inloop"));
        if (OverlapsAny(candidate, protectedFull))
            throw new InvalidOperationException("E 盘仿真目录与受保护目录重叠，已停止写入。");
        return candidate;
    }

    private static readonly string[] ForceLiveAnsysMarkers =
    [
        "强制现场",
        "现场实算",
        "现场重算",
        "重新实算",
        "跳过缓存",
        "不用缓存",
        "不走缓存",
        "无缓存",
        "强制重算",
        "强制实算",
        "真跑"
    ];

    public static bool ShouldBypassFingerprintCache(string? userInput) =>
        !string.IsNullOrWhiteSpace(userInput) &&
        ForceLiveAnsysMarkers.Any(m => userInput.Contains(m, StringComparison.OrdinalIgnoreCase));

    private const string SolveAndOpenPattern =
        @"(?:实算|求解|重算|仿真)(?:完成)?[\s，,、]*(?:并且?|后|再|然后|并在完成后|结束后)?\s*(?:自动)?(?:打开|启动|拉起)\s*(?:ANSYS\s*)?(?:APDL|ANSYS|GUI)(?:\s*(?:GUI|界面))?";

    public static bool RequestsGuiAfterSolve(string text) =>
        !Regex.IsMatch(text, @"不要|不必|不需要|不用打开|别打开|取消|如何|怎么|能否|[?？]|吗\s*$") &&
        Regex.IsMatch(text, SolveAndOpenPattern, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    internal static bool IsSimpleSolveAndOpenCommand(string text) =>
        Regex.IsMatch(text, @"^(?:请|帮我|直接|本机|本地|\s)*" + SolveAndOpenPattern + @"[。！!\s]*$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    public static bool TryParseVerificationRequest(
        string? userInput,
        DesignProjectRecord? activeProject,
        FiveDomainDesignOption? lastRecommendedOption,
        out FiveDomainVerificationRequest? request,
        IReadOnlyList<FiveDomainDesignOption>? lastPresentedOptions = null)
    {
        request = null;
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var text = userInput.Trim();
        if (NegativePhrases.Any(p => text.Contains(p, StringComparison.OrdinalIgnoreCase)) ||
            PureInfoPhrases.Any(p => text.Contains(p, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        // Plain GUI launcher commands ("打开 APDL", "启动 ANSYS") belong to launcher handler, not batch solve.
        var normalized = text.Replace(" ", string.Empty, StringComparison.Ordinal).ToLowerInvariant();
        if ((normalized.Contains("打开apdl") || normalized.Contains("打开ansys") || normalized.Contains("启动apdl") || normalized.Contains("启动ansys")) &&
            !ExecuteVerbPhrases.Any(v => text.Contains(v, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        // Do not hijack CAD apply commands ("按方案 B 修改 SolidWorks 模型")
        if ((text.Contains("SolidWorks", StringComparison.OrdinalIgnoreCase) || text.Contains("改模", StringComparison.Ordinal) || text.Contains("写入模型", StringComparison.Ordinal)) &&
            !SolverCuePhrases.Any(c => text.Contains(c, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        var hasSolverCue = SolverCuePhrases.Any(c => text.Contains(c, StringComparison.OrdinalIgnoreCase));
        var hasExecuteVerb = ExecuteVerbPhrases.Any(v => text.Contains(v, StringComparison.OrdinalIgnoreCase));
        var wantsModal = ModalCuePhrases.Any(m => text.Contains(m, StringComparison.OrdinalIgnoreCase));
        var wantsFatigue = text.Contains("疲劳", StringComparison.Ordinal) ||
                           text.Contains("寿命", StringComparison.Ordinal) ||
                           text.Contains("应力幅", StringComparison.Ordinal);
        var modalPrestressed = !(text.Contains("空载模态", StringComparison.Ordinal) ||
                                 text.Contains("无预应力", StringComparison.Ordinal));
        var projectSavedState = activeProject?.FiveDomainState;
        var workClassMatch = FatigueWorkClassRegex.Match(text);
        var colloquialScene = EngineeringGlossaryAndScenarioService.InferScenarioOverrides(text);
        var fatigueWorkClass = workClassMatch.Success
            ? FatigueAndModalEvaluationService.NormalizeWorkClass(workClassMatch.Groups["cls"].Value)
            : (colloquialScene.InferredFatigueWorkClass ??
               (string.IsNullOrWhiteSpace(projectSavedState?.FatigueWorkClass)
                   ? "E4"
                   : FatigueAndModalEvaluationService.NormalizeWorkClass(projectSavedState.FatigueWorkClass)));
        var wantsColloquialSceneSim = colloquialScene.HasColloquialOverride &&
                                      (hasExecuteVerb || text.Contains("实算", StringComparison.Ordinal) || text.Contains("仿真", StringComparison.Ordinal) || text.Contains("校核", StringComparison.Ordinal) || text.Contains("复核", StringComparison.Ordinal));
        var autoOpen = RequestsGuiAfterSolve(text);
        var bypassFingerprintCache = autoOpen || ShouldBypassFingerprintCache(text);
        FiveDomainVerificationRequest ApplyFourDimFlags(FiveDomainVerificationRequest r) =>
            r with
            {
                ModalPrestressed = modalPrestressed,
                IncludeFatigue = true,
                FatigueWorkClass = fatigueWorkClass,
                ScenarioMappingNote = colloquialScene.MappingNoteMarkdown,
                BypassFingerprintCache = bypassFingerprintCache,
                ForceRecompute = bypassFingerprintCache,
                AutoOpenAnsysGuiAfterSolve = autoOpen
            };

        var hasSchemeRef = SchemeLetterRegex.IsMatch(text) || SchemeIndexRegex.IsMatch(text) || ScenarioCodeRegex.IsMatch(text) ||
                           text.Contains("推荐方案", StringComparison.Ordinal) ||
                           text.Contains("刚才的方案", StringComparison.Ordinal) ||
                           text.Contains("刚推荐", StringComparison.Ordinal) ||
                           text.Contains("刚同步", StringComparison.Ordinal) ||
                           text.Contains("当前模型", StringComparison.Ordinal) ||
                           text.Contains("当前5域", StringComparison.OrdinalIgnoreCase) ||
                           text.Contains("基准车", StringComparison.Ordinal);

        if (!autoOpen && !(hasSolverCue && hasExecuteVerb) &&
            !wantsColloquialSceneSim &&
            !(wantsModal && (hasExecuteVerb || text.Contains("分析", StringComparison.Ordinal) || text.Contains("计算", StringComparison.Ordinal) || text.Contains("当前", StringComparison.Ordinal))) &&
            !(wantsFatigue && (hasExecuteVerb || text.Contains("分析", StringComparison.Ordinal) || text.Contains("计算", StringComparison.Ordinal) || text.Contains("校核", StringComparison.Ordinal) || text.Contains("当前", StringComparison.Ordinal))) &&
            !(hasExecuteVerb && hasSchemeRef && (text.Contains("仿真", StringComparison.Ordinal) || text.Contains("实算", StringComparison.Ordinal) || text.Contains("工况", StringComparison.Ordinal) || text.Contains("复核", StringComparison.Ordinal) || text.Contains("校核", StringComparison.Ordinal))))
        {
            return false;
        }

        // Do not hijack standalone APDL export / open GUI / auto-diagnosis chip commands
        if (text.Contains("导出", StringComparison.Ordinal) ||
            (!autoOpen && text.Contains("GUI", StringComparison.OrdinalIgnoreCase)) ||
            text.Contains("自动修正", StringComparison.Ordinal) ||
            text.Contains("下一轮减重", StringComparison.Ordinal) ||
            text.Contains("智能调参建议", StringComparison.Ordinal))
        {
            return false;
        }

        var corrosion = text.Contains("重腐蚀", StringComparison.Ordinal) || text.Contains("强腐蚀", StringComparison.Ordinal) || text.Contains("重度腐蚀", StringComparison.Ordinal) || text.Contains("跨海重度", StringComparison.Ordinal) || text.Contains("沿海高湿", StringComparison.Ordinal)
            ? CorrosionEnvironmentLevel.Severe
            : text.Contains("轻腐蚀", StringComparison.Ordinal) || text.Contains("轻度腐蚀", StringComparison.Ordinal)
                ? CorrosionEnvironmentLevel.Mild
                : text.Contains("中腐蚀", StringComparison.Ordinal) || text.Contains("中度腐蚀", StringComparison.Ordinal)
                    ? CorrosionEnvironmentLevel.Moderate
                    : (colloquialScene.InferredCorrosion ?? projectSavedState?.CorrosionLevelEnum ?? CorrosionEnvironmentLevel.Moderate);

        // 0. Contextual numbered scheme (方案1 / 方案2 / 方案3) from the table just presented to the user
        var indexMatch = SchemeIndexRegex.Match(text);
        if (indexMatch.Success && int.TryParse(indexMatch.Groups["num"].Value, out var optNum) && optNum is >= 1 and <= 3)
        {
            if (lastPresentedOptions is not null && optNum <= lastPresentedOptions.Count)
            {
                var chosen = lastPresentedOptions[optNum - 1];
                request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(chosen.ScenarioTag)}",
                    SchemeLabel: $"方案{optNum}（{chosen.Title}）",
                    ScenarioTag: chosen.ScenarioTag,
                    TargetParameters: chosen.TargetParameters,
                    CorrosionLevel: string.Equals(chosen.ScenarioTag, "S08_OURS_SEVERE_CORR_T6", StringComparison.OrdinalIgnoreCase)
                        ? CorrosionEnvironmentLevel.Severe
                        : corrosion,
                    ResolutionSource: $"presented_option_{optNum}",
                    IncludeModal: wantsModal));
                return true;
            }

            var fallbackLetter = optNum switch { 1 => "B", 2 => "A", _ => "C" };
            if (TryResolvePresetByLetter(fallbackLetter, out var fbTag, out var fbLabel, out var fbTarget, out var fbCorr))
            {
                request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(fbTag)}",
                    SchemeLabel: $"方案{optNum}（{fbLabel}）",
                    ScenarioTag: fbTag,
                    TargetParameters: fbTarget,
                    CorrosionLevel: fbCorr,
                    ResolutionSource: $"default_option_{optNum}",
                    IncludeModal: wantsModal));
                return true;
            }
        }

        // 1. Explicit scheme letter (方案A..F) or scenario code (S01..S08)
        var letterMatch = SchemeLetterRegex.Match(text);
        if (letterMatch.Success)
        {
            var letter = letterMatch.Groups["letter"].Value.ToUpperInvariant();
            if (TryResolvePresetByLetter(letter, out var tag, out var label, out var target, out var presetCorr))
            {
                request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{tag.ToLowerInvariant()[..Math.Min(18, tag.Length)]}",
                    SchemeLabel: label,
                    ScenarioTag: tag,
                    TargetParameters: target,
                    CorrosionLevel: letter == "F" ? CorrosionEnvironmentLevel.Severe : corrosion == CorrosionEnvironmentLevel.Moderate ? presetCorr : corrosion,
                    ResolutionSource: $"explicit_scheme_{letter}",
                    IncludeModal: wantsModal));
                return true;
            }
        }

        var codeMatch = ScenarioCodeRegex.Match(text);
        if (codeMatch.Success)
        {
            var code = codeMatch.Groups["code"].Value.ToUpperInvariant();
            if (TryResolvePresetByCode(code, out var tag, out var label, out var target, out var presetCorr))
            {
                request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{code.ToLowerInvariant()}",
                    SchemeLabel: label,
                    ScenarioTag: tag,
                    TargetParameters: target,
                    CorrosionLevel: code == "S08" ? CorrosionEnvironmentLevel.Severe : corrosion == CorrosionEnvironmentLevel.Moderate ? presetCorr : corrosion,
                    ResolutionSource: $"explicit_code_{code}",
                    IncludeModal: wantsModal));
                return true;
            }
        }

        // 2. Custom inline 5-domain parameters specified in the prompt
        if (TryParseCustomTarget(text, activeProject, out var customTarget, out var matchedExplicitGeometry))
        {
            request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                CaseLabel: "verify_custom_5domain",
                SchemeLabel: matchedExplicitGeometry ? "自定义整车多域参数组合" : "自定义工况目标校核",
                ScenarioTag: "CUSTOM_5DOMAIN",
                TargetParameters: customTarget,
                CorrosionLevel: corrosion,
                ResolutionSource: matchedExplicitGeometry ? "inline_custom_params" : "inline_goal_boundary",
                IncludeModal: wantsModal));
            return true;
        }

        // 3. Explicit baseline / traditional comparison
        if (text.Contains("基准", StringComparison.Ordinal) || text.Contains("原车", StringComparison.Ordinal) || text.Contains("母型", StringComparison.Ordinal))
        {
            var load = ParseOptionalLiveLoadKg(text) ?? 1600.0;
            var baseTarget = new FiveDomainParameterTarget(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m, 1.0, load);
            request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                CaseLabel: load > 1650 ? "verify_base_2400kg" : "verify_baseline",
                SchemeLabel: load > 1650 ? $"平台钢制基准（{load:0} kg 活载）" : "平台钢制母型基准（70×70×5）",
                ScenarioTag: load > 1650 ? "S06_BASE_LOAD_2400KG" : "S00_BASELINE",
                TargetParameters: baseTarget,
                CorrosionLevel: corrosion,
                ResolutionSource: "explicit_baseline",
                IncludeModal: wantsModal));
            return true;
        }

        // 4. Context reference to last recommended option or active project's last recommended scenario
        if ((text.Contains("推荐", StringComparison.Ordinal) || text.Contains("刚才", StringComparison.Ordinal) || text.Contains("这个方案", StringComparison.Ordinal) || text.Contains("该方案", StringComparison.Ordinal)) &&
            !text.Contains("刚同步", StringComparison.Ordinal) &&
            (lastRecommendedOption is not null || !string.IsNullOrWhiteSpace(activeProject?.LastRecommendedScenarioTag)))
        {
            if (lastRecommendedOption is not null)
            {
                request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(lastRecommendedOption.ScenarioTag)}",
                    SchemeLabel: lastRecommendedOption.Title,
                    ScenarioTag: lastRecommendedOption.ScenarioTag,
                    TargetParameters: lastRecommendedOption.TargetParameters,
                    CorrosionLevel: string.Equals(lastRecommendedOption.ScenarioTag, "S08_OURS_SEVERE_CORR_T6", StringComparison.OrdinalIgnoreCase)
                        ? CorrosionEnvironmentLevel.Severe
                        : corrosion,
                    ResolutionSource: "last_recommended_option",
                    IncludeModal: wantsModal));
                return true;
            }

            if (TryResolvePresetByTag(activeProject!.LastRecommendedScenarioTag!, out var pLabel, out var pTarget, out var pCorr))
            {
                request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                    CaseLabel: $"verify_{SanitizeCaseSlug(activeProject.LastRecommendedScenarioTag!)}",
                    SchemeLabel: pLabel,
                    ScenarioTag: activeProject.LastRecommendedScenarioTag!,
                    TargetParameters: pTarget,
                    CorrosionLevel: pCorr,
                    ResolutionSource: "project_last_recommended_tag",
                    IncludeModal: wantsModal));
                return true;
            }
        }

        // 4.5 Natural descriptive preset phrase (avoids forcing users to remember internal letters)
        var descriptiveLetter = ResolveDescriptivePresetLetter(text);
        if (!string.IsNullOrWhiteSpace(descriptiveLetter) &&
            !text.Contains("刚同步", StringComparison.Ordinal) &&
            TryResolvePresetByLetter(descriptiveLetter, out var dTag, out var dLabel, out var dTarget, out var dCorr))
        {
            request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
                CaseLabel: $"verify_{SanitizeCaseSlug(dTag)}",
                SchemeLabel: dLabel,
                ScenarioTag: dTag,
                TargetParameters: dTarget,
                CorrosionLevel: descriptiveLetter == "F" ? CorrosionEnvironmentLevel.Severe : corrosion == CorrosionEnvironmentLevel.Moderate ? dCorr : corrosion,
                ResolutionSource: $"descriptive_preset_{descriptiveLetter}",
                IncludeModal: wantsModal));
            return true;
        }

        // 5. Fallback: verify current active project's synced state
        var currentState = BuildSyncedProjectState(activeProject);
        request = ApplyFourDimFlags(new FiveDomainVerificationRequest(
            CaseLabel: wantsModal ? "verify_current_modal" : "verify_current_model",
            SchemeLabel: activeProject is { CurrentVersionNumber: > 0 }
                ? $"当前同步模型 {activeProject.VersionTag}"
                : "当前项目母型基准模型",
            ScenarioTag: "CURRENT_PROJECT_STATE",
            TargetParameters: currentState.ToParameterTarget(),
            CorrosionLevel: corrosion,
            ResolutionSource: "active_project_state",
            IncludeModal: wantsModal));
        return true;
    }

    public static async Task<FiveDomainVerificationReport> VerifyAsync(
        FiveDomainVerificationRequest request,
        string solverExecutablePath,
        IReadOnlyList<string> protectedPaths,
        Func<ApdlBatchRequest, CancellationToken, Task<ApdlBatchRunResult>>? customRunner = null,
        CancellationToken cancellationToken = default,
        bool includeDeterministicPostDiagnosis = true,
        EngineeringDatabaseService? experienceDb = null,
        bool allowFingerprintCache = false,
        string databaseSourceKind = "ansys_live",
        string projectId = "",
        Action<string>? onProgress = null)
    {
        ArgumentNullException.ThrowIfNull(request);

        // Fail-closed material validation at the solver boundary: reject unregistered or illegal material grades
        // before launching ANSYS or silently falling back to Q355B steel.
        var preMatCheck = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            request.TargetParameters.TrussMaterialCode,
            request.TargetParameters.PortalMaterialCode,
            string.IsNullOrWhiteSpace(request.TargetParameters.GuardrailMaterialCode)
                ? request.TargetParameters.TrussMaterialCode
                : request.TargetParameters.GuardrailMaterialCode,
            request.TargetParameters.EffectivePlateMaterialCode);
        if (!preMatCheck.IsValid)
        {
            var errMsg = $"APDL 求解前材料校验拦截（禁止静默回退 Q355B）：{string.Join("；", preMatCheck.Errors)}";
            return new FiveDomainVerificationReport(
                Succeeded: false,
                CaseLabel: request.CaseLabel,
                SchemeLabel: request.SchemeLabel,
                ScenarioTag: request.ScenarioTag,
                TargetParameters: request.TargetParameters,
                CorrosionLevel: request.CorrosionLevel,
                ElapsedMs: 0,
                MassTotalKg: 0, DeltaMassKg: 0, DeltaMassPct: 0, MassSteelKg: 0, MassPlateKg: 0,
                Lc1StressMpa: 0, Lc1EtaPct: 0, Lc1DeflectionMm: 0,
                Lc2StressMpa: 0, Lc2EtaPct: 0, Lc2DeflectionMm: 0, Lc2WindSwayMm: 0,
                Lc3StressMpa: 0, Lc3DeflectionMm: 0,
                Lc4StressMpa: 0, Lc4EtaPct: 0, Lc4DeflectionMm: 0,
                Lc5LiveDeflectionMm: 0,
                Lc1G1StressMpa: 0, Lc1G2StressMpa: 0, Lc1G2CStressMpa: 0, Lc1G3StressMpa: 0, Lc1G4StressMpa: 0,
                Lc2G1StressMpa: 0, Lc2G2StressMpa: 0, Lc2G2CStressMpa: 0, Lc2G3StressMpa: 0, Lc2G4StressMpa: 0,
                CompliancePassed: false,
                ComplianceVerdict: "材料校验拦截",
                ComplianceNotes: preMatCheck.Errors,
                ErrorMessage: errMsg);
        }

        // Canonicalize valid engineering temper aliases (e.g., 5083-H111 -> 5083-H116, 3003-H24 -> 3003)
        // so cache fingerprints, APDL reports, and SQLite fea_samples never persist stale alias codes.
        var normTruss = VehicleMaterialCatalogService.GetMaterial(request.TargetParameters.TrussMaterialCode, "Q355B");
        var normPortal = VehicleMaterialCatalogService.GetMaterial(request.TargetParameters.PortalMaterialCode, "Q355B");
        var normGuard = VehicleMaterialCatalogService.GetMaterial(
            string.IsNullOrWhiteSpace(request.TargetParameters.GuardrailMaterialCode)
                ? normTruss.Code
                : request.TargetParameters.GuardrailMaterialCode,
            normTruss.Code);
        var normPlate = VehicleMaterialCatalogService.GetMaterial(
            request.TargetParameters.EffectivePlateMaterialCode,
            request.TargetParameters.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var normFatigueClass = FatigueAndModalEvaluationService.NormalizeWorkClass(request.FatigueWorkClass);
        request = request with
        {
            FatigueWorkClass = normFatigueClass,
            TargetParameters = request.TargetParameters with
            {
                TrussMaterialCode = normTruss.Code,
                PortalMaterialCode = normPortal.Code,
                GuardrailMaterialCode = normGuard.Code,
                PlateMaterialCode = normPlate.Code,
                PlateMatRatio = normPlate.DensityRatioVsSteel
            }
        };

        var activeDb = experienceDb ?? (customRunner is null ? TryResolveDefaultDb() : null);
        int expectedPngCount = Lc2ContourSet.Names.Length + (request.IncludeFatigue ? 1 : 0)
            + (request.IncludeShellContours ? 4 : 0) + (request.IncludeModal ? 3 : 0);

        // Loop 1 (Fast Path): Optional deterministic SHA-256 parameter-fingerprint cache hit
        // Enforces 5-zone SHELL181 LC7 completeness AND exact/re-evaluated FatigueWorkClass parity!
        if (allowFingerprintCache && !request.BypassFingerprintCache && !request.ForceRecompute && !request.AutoOpenAnsysGuiAfterSolve && activeDb is not null)
        {
            var cached = activeDb.TryFindCachedSample(
                request.TargetParameters,
                request.CorrosionLevel,
                ReviewedTemplateSha256,
                requireModal: request.IncludeModal,
                requireShellLc7: true,
                recordHitIfFound: false);
            // Recheck the current drawing limits even for a sample evaluated with the old rounded span.
            if (cached is not null &&
                (!cached.CompliancePassed ||
                    (Math.Max(cached.Lc1DeflectionMm, cached.Lc2DeflectionMm) <= preMatCheck.CantileverTotalDeflectionLimitMm &&
                     cached.Lc5LiveDeflectionMm <= preMatCheck.CantileverLiveDeflectionLimitMm)) &&
                (!request.RenderContours || Lc2ContourSet.Complete(cached.CaseDirectory, expectedPngCount)))
            {
                var cachedLc7 = EvaluateShellLc7(cached, normPlate.AllowableComboAMpa, requireShellModel: true);
                DualStandardFatigueReport? cachedFatigue = null;
                var fatigueReady = !request.IncludeFatigue;
                if (request.IncludeFatigue)
                {
                    var cachedMetricMap = BuildMetricMapFromCachedSample(cached);
                    cachedFatigue = FatigueAndModalEvaluationService.EvaluateFromVerificationOutputs(
                        cached.CaseDirectory,
                        cachedMetricMap,
                        normFatigueClass,
                        normTruss.Code,
                        normPortal.Code);
                    if (cachedFatigue is not null)
                    {
                        fatigueReady = true;
                    }
                    else if (string.Equals(
                                 FatigueAndModalEvaluationService.NormalizeWorkClass(cached.FatigueWorkClass),
                                 normFatigueClass,
                                 StringComparison.OrdinalIgnoreCase) &&
                             cached.FatigueMinK3 > 0)
                    {
                        fatigueReady = true;
                    }
                }

                if (cachedLc7.DataComplete && fatigueReady)
                {
                    _ = activeDb.TryFindCachedSample(
                        request.TargetParameters,
                        request.CorrosionLevel,
                        ReviewedTemplateSha256,
                        requireModal: request.IncludeModal,
                        requireShellLc7: true,
                        recordHitIfFound: true);
                    onProgress?.Invoke("命中经验库历史实算缓存，正在核对云图与原实算时间。");
                    return BuildReportFromCachedSample(request, cached, cachedFatigue);
                }
            }
        }

        // Capture pre-solve surrogate prediction for continuous accuracy / MAPE audit
        FiveDomainSurrogatePrediction? preSolveSurrogate = null;
        var trainingCountBefore = 0;
        if (activeDb is not null)
        {
            try
            {
                trainingCountBefore = activeDb.GetSummary().TotalSamples;
                preSolveSurrogate = FiveDomainSurrogateModelService.Predict(
                    request.TargetParameters,
                    request.CorrosionLevel,
                    historicalRecords: null,
                    experienceDb: activeDb,
                    useExperienceDb: true);
            }
            catch
            {
                preSolveSurrogate = null;
            }
        }

        var stopwatch = Stopwatch.StartNew();
        var bindings = request.TargetParameters.ToApdlNumericBindings(
            includeModal: request.IncludeModal,
            renderContours: request.RenderContours,
            modalPrestressed: request.ModalPrestressed,
            includeFatigue: request.IncludeFatigue,
            fatigueWorkClass: request.FatigueWorkClass,
            renderShellContours: request.RenderContours && request.IncludeShellContours);
        var batchRequest = new ApdlBatchRequest(
            CaseLabel: request.CaseLabel,
            NumericBindings: bindings,
            RequiredMetrics: RequiredMetricUnits.Keys.ToHashSet(StringComparer.OrdinalIgnoreCase))
        {
            RequiredMetricUnits = RequiredMetricUnits
        };

        ApdlBatchRunResult runResult;
        if (customRunner is not null)
        {
            runResult = await customRunner(batchRequest, cancellationToken);
        }
        else
        {
            var templatePath = ResolveReviewedTemplatePath();
            var runRoot = ResolveIsolatedRunRoot(protectedPaths);
            var runner = new ApdlBatchRunner(new ApdlBatchRunnerOptions(
                MechanicalApdlExecutablePath: solverExecutablePath,
                ReviewedTemplatePath: templatePath,
                ReviewedTemplateSha256: ReviewedTemplateSha256,
                RunRootPath: runRoot,
                Timeout: TimeSpan.FromMinutes(3))
            {
                ProtectedPaths = protectedPaths
            });

            runResult = await runner.RunAsync(batchRequest, cancellationToken, onProgress);
        }

        stopwatch.Stop();
        var verificationMs = runResult.StartedAt is { } start && runResult.CompletedAt is { } end
            ? Math.Max(0L, (long)(end - start).TotalMilliseconds)
            : Math.Max(0L, stopwatch.ElapsedMilliseconds - runResult.ArchiveElapsedMs);
        FiveDomainVerificationReport Failure(string message) => CreateFailedReport(request, verificationMs, message)
            with { StartedAt = runResult.StartedAt, CompletedAt = runResult.CompletedAt };

        if (!runResult.Succeeded)
        {
            return Failure(runResult.Message);
        }

        var map = runResult.Metrics.ToDictionary(m => m.Name, m => m.Value, StringComparer.OrdinalIgnoreCase);
        double Get(string key) => map.TryGetValue(key, out var v) ? v : 0.0;

        var massTotal = Get("mass_total");
        var deltaMass = massTotal - BaselineMassKg;
        var deltaMassPct = BaselineMassKg > 0 ? deltaMass / BaselineMassKg * 100.0 : 0.0;

        var lc1S = Get("lc1_smain");
        var lc1U = Get("lc1_uytip");
        var lc2S = Get("lc2_smain");
        var lc2U = Get("lc2_uytip");
        var lc2Uz = Get("lc2_uzmax");
        var lc3S = Get("lc3_smain");
        var lc3U = Get("lc3_uytip");
        var lc4S = Get("lc4_smain");
        var lc4U = Get("lc4_uytip");
        var lc5U = Get("lc5_uytip");
        var massPortal = Get("mass_portal");
        var massGuard = Get("mass_guard");
        var massVehicle = Get("mass_vehicle");
        var portalS1 = Get("portal_s_lc1");
        var portalS2 = Get("portal_s_lc2");
        var portalS4 = Get("portal_s_lc4");
        var lc2Sg1 = Get("lc2_sg1");
        var lc2Sg2 = Get("lc2_sg2");
        var lc2Sg2c = Get("lc2_sg2c");
        var lc2Sg3 = Get("lc2_sg3");
        var lc2Sg4 = Get("lc2_sg4");

        // Extract optional explicit SHELL181 walkway & LC7 3.5 kN standing metrics (29-plate unified template)
        var shellElems = (int)Math.Round(Get("shell_elems"));
        var shellMassKg = Get("shell_mass_kg");
        var shellAllowMpa = Get("shell_allow_mpa");
        var shellLc1P35 = Get("shell_lc1_p35_mpa");
        var shellLc7P35 = Get("shell_lc7_p35_mpa");
        var shellLc7P35W = Get("shell_lc7_p35_wrel_mm");
        var shellLc7P17 = Get("shell_lc7_p17_mpa");
        var shellLc7P17W = Get("shell_lc7_p17_wrel_mm");
        var shellLc7P11 = Get("shell_lc7_p11_mpa");
        var shellLc7P18 = Get("shell_lc7_p18_mpa");
        var shellLc7P16 = Get("shell_lc7_p16_mpa");
        var plateMatForShell = VehicleMaterialCatalogService.GetMaterial(
            request.TargetParameters.EffectivePlateMaterialCode,
            request.TargetParameters.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var effectiveShellAllow = shellAllowMpa > 1.0 ? shellAllowMpa : plateMatForShell.AllowableComboAMpa;
        var shellLc7Audit = EvaluateShellLc7(
            shellElems,
            shellLc7P35, shellLc7P17, shellLc7P11, shellLc7P18, shellLc7P16,
            effectiveShellAllow,
            shellLc7P35W, shellLc7P17W,
            requireShellModel: true);
        var shellLc7Passed = shellLc7Audit.DataComplete && shellLc7Audit.Passed;

        // Front-loaded whole-vehicle physics safety audit (anti-lift, overturning K1/K2, compression buckling phi)
        var safetyAudit = WholeVehicleSafetyAuditService.Evaluate(
            request.TargetParameters,
            suspendedMassKg: massTotal,
            vehicleMassKg: massVehicle,
            lc2G2StressMpa: lc2Sg2,
            lc2G3StressMpa: lc2Sg3);

        var costEstimate = VehicleMaterialCatalogService.EstimateVehicleCost(
            request.TargetParameters,
            massSteelInclGuardKg: Get("mass_steel"),
            massGuardrailKg: massGuard,
            massPlateKg: Get("mass_plate"),
            massPortalKg: massPortal,
            massTotalSuspendedKg: massTotal);

        var (passed, verdict, notes) = EvaluateCompliance(
            request.TargetParameters,
            request.CorrosionLevel,
            lc1S, lc1U, lc2S, lc2U, lc4S, lc5U,
            portalS1, portalS2, portalS4,
            shellLc7Audit,
            safetyAudit);

        // Extract up to 12 modal natural frequencies & effective mass participation when present
        var modalFreqs = new List<double>();
        for (var i = 1; i <= 12; i++)
        {
            var f = Get($"f_mode{i}");
            if (f > 1e-4) modalFreqs.Add(f);
        }

        var caseDir = runResult.CaseDirectory ?? string.Empty;
        var fatigueReport = request.IncludeFatigue
            ? FatigueAndModalEvaluationService.EvaluateFromVerificationOutputs(
                caseDir,
                map,
                request.FatigueWorkClass,
                request.TargetParameters.TrussMaterialCode,
                request.TargetParameters.PortalMaterialCode)
            : null;

        var dbPath = !string.IsNullOrWhiteSpace(caseDir) && File.Exists(Path.Combine(caseDir, "truss_case.db"))
            ? Path.Combine(caseDir, "truss_case.db")
            : string.Empty;
        string ProbePng(int index)
        {
            if (string.IsNullOrWhiteSpace(caseDir)) return string.Empty;
            var p = Path.Combine(caseDir, $"truss_case{index:000}.png");
            return File.Exists(p) ? p : string.Empty;
        }

        var dispPng = ProbePng(0);
        var stressPng = ProbePng(1);
        var fatiguePng = string.Empty;
        var shellArchPng = string.Empty;
        var shellMidZoomPng = string.Empty;
        var shellHatchZoomPng = string.Empty;
        var walkwayLc7Png = string.Empty;
        var modalPng = string.Empty;
        var modal2Png = string.Empty;
        var modal3Png = string.Empty;

        // LC2_GALLERY_V2 adds five views after 000/001, before optional fatigue, LC7 and modes.
        if (request.RenderContours && Lc2ContourSet.IsCurrent(caseDir))
        {
            if (!Lc2ContourSet.Complete(caseDir, expectedPngCount))
                return Failure("云图序列缺失或数量异常，已阻止图片错位。");
            int index = Lc2ContourSet.Names.Length;
            if (request.IncludeFatigue) fatiguePng = ProbePng(index++);
            if (request.IncludeShellContours)
            {
                shellArchPng = ProbePng(index++);
                shellMidZoomPng = ProbePng(index++);
                shellHatchZoomPng = ProbePng(index++);
                walkwayLc7Png = ProbePng(index++);
            }
            if (request.IncludeModal)
            {
                modalPng = ProbePng(index++);
                modal2Png = ProbePng(index++);
                modal3Png = ProbePng(index);
            }
        }
        else if (request.RenderContours && customRunner is null)
            return Failure("当前求解未写入云图版本标识，已阻止混用历史图片。");
        // Legacy test fixtures and imported runs only.
        // Dynamic deterministic PNG indexing:
        // - Unified 29-plate runs (shell_elems > 0 & IncludeShellContours):
        //     * 4-plot APDL standard: 000=Disp, 001=Stress, [Fatigue], [FullMesh, MidZoom, HatchZoom, WalkwayLC7], [Mode1, Mode2, Mode3]
        //     * 2-plot legacy mock:   000=Disp, 001=Stress, [Fatigue], [FullMesh, WalkwayLC7], [Mode1, Mode2, Mode3]
        // - Legacy / fake-runner fixtures (shell_elems == 0): preserve exact 000..005 legacy mapping for 100% backward compatibility!
        else if (shellElems > 0 && request.IncludeShellContours && request.RenderContours)
        {
            var nextIdx = 2;
            if (request.IncludeFatigue)
            {
                var candidate = ProbePng(nextIdx);
                if (!string.IsNullOrEmpty(candidate))
                {
                    fatiguePng = candidate;
                    nextIdx++;
                }
            }

            var remainingCount = 0;
            while (!string.IsNullOrEmpty(ProbePng(nextIdx + remainingCount)) && remainingCount < 16)
            {
                remainingCount++;
            }

            var has4ShellPlots = modalFreqs.Count > 0 ? remainingCount >= 7 : remainingCount >= 4;
            if (has4ShellPlots)
            {
                shellArchPng = ProbePng(nextIdx);
                shellMidZoomPng = ProbePng(nextIdx + 1);
                shellHatchZoomPng = ProbePng(nextIdx + 2);
                walkwayLc7Png = ProbePng(nextIdx + 3);
                nextIdx += 4;
            }
            else if (remainingCount >= 1)
            {
                shellArchPng = ProbePng(nextIdx);
                nextIdx++;
                if (remainingCount >= 2)
                {
                    walkwayLc7Png = ProbePng(nextIdx);
                    nextIdx++;
                }
            }

            if (modalFreqs.Count > 0)
            {
                modalPng = ProbePng(nextIdx);
                modal2Png = ProbePng(nextIdx + 1);
                modal3Png = ProbePng(nextIdx + 2);
            }
        }
        else
        {
            var png002 = ProbePng(2);
            var png003 = ProbePng(3);
            var png004 = ProbePng(4);
            var png005 = ProbePng(5);
            if (!string.IsNullOrWhiteSpace(png003))
            {
                fatiguePng = png002;
                modalPng = png003;
                modal2Png = png004;
                modal3Png = png005;
            }
            else if (fatigueReport is not null && modalFreqs.Count == 0 && !string.IsNullOrWhiteSpace(png002))
            {
                fatiguePng = png002;
            }
            else if (modalFreqs.Count > 0 && !string.IsNullOrWhiteSpace(png002))
            {
                modalPng = png002;
            }
        }

        var modalEffSummary = modalFreqs.Count > 0 && !string.IsNullOrWhiteSpace(caseDir)
            ? TryParseModalEffectiveMassSummary(Path.Combine(caseDir, "solver.out"), modalFreqs.Count)
            : string.Empty;
        var modalAudit = FatigueAndModalEvaluationService.EvaluateModalResonance(modalFreqs, request.ModalPrestressed);
        var modalResonanceSummary = modalAudit.Summary;

        var diagnosis = includeDeterministicPostDiagnosis
            ? DiagnoseAndRecommendNextStep(
                request.TargetParameters,
                request.CorrosionLevel,
                passed,
                lc1S, lc1U, lc2S, lc2U, lc2Uz, lc4S, lc5U,
                lc2Sg1, lc2Sg2, lc2Sg2c, lc2Sg3, lc2Sg4,
                portalS2, massTotal, Get("mass_plate"),
                fatigueReport)
            : null;

        var trussMatSpec = VehicleMaterialCatalogService.GetMaterial(request.TargetParameters.TrussMaterialCode, "Q355B");
        var report = new FiveDomainVerificationReport(
            Succeeded: true,
            CaseLabel: request.CaseLabel,
            SchemeLabel: request.SchemeLabel,
            ScenarioTag: request.ScenarioTag,
            TargetParameters: request.TargetParameters,
            CorrosionLevel: request.CorrosionLevel,
            ElapsedMs: verificationMs,
            MassTotalKg: massTotal,
            DeltaMassKg: deltaMass,
            DeltaMassPct: deltaMassPct,
            MassSteelKg: Get("mass_steel"),
            MassPlateKg: Get("mass_plate"),
            Lc1StressMpa: lc1S,
            Lc1EtaPct: lc1S / Math.Max(1.0, trussMatSpec.AllowableComboAMpa) * 100.0,
            Lc1DeflectionMm: lc1U,
            Lc2StressMpa: lc2S,
            Lc2EtaPct: lc2S / Math.Max(1.0, trussMatSpec.AllowableComboBMpa) * 100.0,
            Lc2DeflectionMm: lc2U,
            Lc2WindSwayMm: lc2Uz,
            Lc3StressMpa: lc3S,
            Lc3DeflectionMm: lc3U,
            Lc4StressMpa: lc4S,
            Lc4EtaPct: lc4S / Math.Max(1.0, trussMatSpec.AllowableComboCMpa) * 100.0,
            Lc4DeflectionMm: lc4U,
            Lc5LiveDeflectionMm: lc5U,
            Lc1G1StressMpa: Get("lc1_sg1"),
            Lc1G2StressMpa: Get("lc1_sg2"),
            Lc1G2CStressMpa: Get("lc1_sg2c"),
            Lc1G3StressMpa: Get("lc1_sg3"),
            Lc1G4StressMpa: Get("lc1_sg4"),
            Lc2G1StressMpa: lc2Sg1,
            Lc2G2StressMpa: lc2Sg2,
            Lc2G2CStressMpa: lc2Sg2c,
            Lc2G3StressMpa: lc2Sg3,
            Lc2G4StressMpa: lc2Sg4,
            CompliancePassed: passed,
            ComplianceVerdict: verdict,
            ComplianceNotes: notes,
            ErrorMessage: string.Empty,
            MassPortalKg: massPortal,
            MassGuardrailKg: massGuard,
            MassVehicleKg: massVehicle,
            PortalStressLc1Mpa: portalS1,
            PortalStressLc2Mpa: portalS2,
            PortalStressLc4Mpa: portalS4,
            CaseDirectory: caseDir,
            DbFilePath: dbPath,
            ContourDisplacementSourcePath: dispPng,
            ContourStressSourcePath: stressPng,
            ContourModalSourcePath: modalPng,
            ModalFrequenciesHz: modalFreqs,
            ModalEffMassSummary: modalEffSummary,
            AutoDiagnosis: diagnosis,
            ContourFatigueSourcePath: fatiguePng,
            ContourModal2SourcePath: modal2Png,
            ContourModal3SourcePath: modal3Png,
            ModalPrestressed: request.ModalPrestressed,
            ModalResonanceSummary: modalResonanceSummary,
            FatigueReport: fatigueReport,
            ScenarioMappingNote: request.ScenarioMappingNote,
            ContourShellArchSourcePath: shellArchPng,
            ContourWalkwayLc7SourcePath: walkwayLc7Png,
            ShellElementCount: shellElems,
            ShellMassKg: shellMassKg,
            ShellAllowableMpa: effectiveShellAllow,
            ShellLc1P35StressMpa: shellLc1P35,
            ShellLc7P35StressMpa: shellLc7P35,
            ShellLc7P35WrelMm: shellLc7P35W,
            ShellLc7P17StressMpa: shellLc7P17,
            ShellLc7P17WrelMm: shellLc7P17W,
            ShellLc7P11StressMpa: shellLc7P11,
            ShellLc7P18StressMpa: shellLc7P18,
            ShellLc7P16StressMpa: shellLc7P16,
            ShellLc7Passed: shellLc7Passed,
            SafetyAudit: safetyAudit,
            EstimatedVehicleCostRmb: costEstimate.TotalEstimatedCostRmb,
            TemplateSha256: ReviewedTemplateSha256,
            ParamFingerprint: EngineeringDatabaseService.ComputeParameterFingerprint(request.TargetParameters, request.CorrosionLevel, ReviewedTemplateSha256),
            RequestedFatigueWorkClass: request.FatigueWorkClass,
            ModalDataComplete: modalAudit.HasModalData,
            ModalResonancePassed: modalAudit.ResonancePassed,
            ContourShellMidZoomSourcePath: shellMidZoomPng,
            ContourShellHatchZoomSourcePath: shellHatchZoomPng)
        {
            StartedAt = runResult.StartedAt,
            CompletedAt = runResult.CompletedAt,
            ArchiveNote = runResult.ArchiveNote
        };

        if (request.RenderContours) report = FiveDomainRuntimeDeck.WithPlotPeaks(report);

        // Loop 1 + 2: Automatically ingest real solve into SQLite experience bank + surrogate MAPE log
        if (activeDb is not null)
        {
            try
            {
                activeDb.RecordVerificationReport(
                    report,
                    sourceKind: databaseSourceKind,
                    projectId: projectId,
                    preSolveSurrogatePrediction: preSolveSurrogate,
                    trainingSampleCountBefore: trainingCountBefore);
            }
            catch
            {
                // Non-fatal: never fail an engineering FEA report because of auxiliary experience logging
            }
        }

        return report;
    }

    private static EngineeringDatabaseService? TryResolveDefaultDb()
    {
        try
        {
            return EngineeringDatabaseService.Default;
        }
        catch
        {
            return null;
        }
    }

    private static Dictionary<string, double> BuildMetricMapFromCachedSample(FeaSampleRecord s) =>
        new(StringComparer.OrdinalIgnoreCase)
        {
            ["lc1_sg1"] = s.Lc1G1StressMpa,
            ["lc1_sg2"] = s.Lc1G2StressMpa,
            ["lc1_sg2c"] = s.Lc1G2CStressMpa,
            ["lc1_sg3"] = s.Lc1G3StressMpa,
            ["lc1_sg4"] = s.Lc1G4StressMpa,
            ["lc2_sg1"] = s.Lc2G1StressMpa,
            ["lc2_sg2"] = s.Lc2G2StressMpa,
            ["lc2_sg2c"] = s.Lc2G2CStressMpa,
            ["lc2_sg3"] = s.Lc2G3StressMpa,
            ["lc2_sg4"] = s.Lc2G4StressMpa,
            ["portal_s_lc1"] = s.PortalStressLc1Mpa,
            ["portal_s_lc2"] = s.PortalStressLc2Mpa,
            ["portal_s_lc4"] = s.PortalStressLc4Mpa
        };

    private static FiveDomainVerificationReport BuildReportFromCachedSample(
        FiveDomainVerificationRequest request,
        FeaSampleRecord s,
        DualStandardFatigueReport? reevaluatedFatigue = null)
    {
        var safety = WholeVehicleSafetyAuditService.Evaluate(
            request.TargetParameters,
            s.MassTotalKg,
            s.MassVehicleKg > 100 ? s.MassVehicleKg : s.MassTotalKg + s.MassPortalKg,
            s.Lc2G2StressMpa > 1 ? s.Lc2G2StressMpa : s.Lc2StressMpa * 0.72,
            s.Lc2G3StressMpa > 1 ? s.Lc2G3StressMpa : s.Lc2StressMpa);

        var modals = new List<double>();
        if (request.IncludeModal)
        {
            if (s.ModalF1Hz > 0.01) modals.Add(s.ModalF1Hz);
            if (s.ModalF2Hz > 0.01) modals.Add(s.ModalF2Hz);
            if (s.ModalF3Hz > 0.01) modals.Add(s.ModalF3Hz);
        }
        var modalAudit = FatigueAndModalEvaluationService.EvaluateModalResonance(modals, request.ModalPrestressed);
        var effectiveTpl = string.IsNullOrWhiteSpace(s.TemplateSha256) ? ReviewedTemplateSha256 : s.TemplateSha256.Trim();
        var effectiveFp = string.IsNullOrWhiteSpace(s.ParamFingerprint)
            ? EngineeringDatabaseService.ComputeParameterFingerprint(request.TargetParameters, request.CorrosionLevel, effectiveTpl)
            : s.ParamFingerprint.Trim();
        var plateMat = VehicleMaterialCatalogService.GetMaterial(
            request.TargetParameters.EffectivePlateMaterialCode,
            request.TargetParameters.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var lc7Audit = EvaluateShellLc7(s, plateMat.AllowableComboAMpa, requireShellModel: true);
        var effectiveLc7Passed = s.ShellLc7Passed && lc7Audit.DataComplete && lc7Audit.Passed;

        var fatigueNote = reevaluatedFatigue is not null
            ? $"（已按目标疲劳等级 {reevaluatedFatigue.WorkClass} 重新执行疲劳后处理）"
            : string.Empty;
        var cacheNote = $"{FiveDomainVerificationReport.CacheTrace}\n历史样本 `#{s.Id}`{fatigueNote}。" +
                        (string.IsNullOrWhiteSpace(request.ScenarioMappingNote) ? string.Empty : " " + request.ScenarioMappingNote);

        var completed = s.CreatedAtUtc == default ? (DateTimeOffset?)null :
            new DateTimeOffset(DateTime.SpecifyKind(s.CreatedAtUtc, DateTimeKind.Utc)).ToLocalTime();
        // Complete() above verified the current gallery version and exact frame count.
        string Png(int index) => request.RenderContours ? Lc2ContourSet.Original(s.CaseDirectory, index) : string.Empty;
        int fatigueIndex = Lc2ContourSet.Names.Length;
        int shellIndex = fatigueIndex + (request.IncludeFatigue ? 1 : 0);
        int modalIndex = shellIndex + (request.IncludeShellContours ? 4 : 0);
        var dbPath = Path.Combine(s.CaseDirectory, "truss_case.db");
        var cachedReport = new FiveDomainVerificationReport(
            Succeeded: true,
            CaseLabel: string.IsNullOrWhiteSpace(s.CaseLabel) ? request.CaseLabel : s.CaseLabel,
            SchemeLabel: request.SchemeLabel,
            ScenarioTag: request.ScenarioTag,
            TargetParameters: request.TargetParameters,
            CorrosionLevel: request.CorrosionLevel,
            ElapsedMs: s.ElapsedMs,
            MassTotalKg: s.MassTotalKg,
            DeltaMassKg: s.DeltaMassKg,
            DeltaMassPct: s.DeltaMassPct,
            MassSteelKg: s.MassSteelKg,
            MassPlateKg: s.MassPlateKg,
            Lc1StressMpa: s.Lc1StressMpa,
            Lc1EtaPct: s.Lc1EtaPct,
            Lc1DeflectionMm: s.Lc1DeflectionMm,
            Lc2StressMpa: s.Lc2StressMpa,
            Lc2EtaPct: s.Lc2EtaPct,
            Lc2DeflectionMm: s.Lc2DeflectionMm,
            Lc2WindSwayMm: s.Lc2WindSwayMm,
            Lc3StressMpa: s.Lc3StressMpa,
            Lc3DeflectionMm: s.Lc3DeflectionMm,
            Lc4StressMpa: s.Lc4StressMpa,
            Lc4EtaPct: s.Lc4EtaPct,
            Lc4DeflectionMm: s.Lc4DeflectionMm,
            Lc5LiveDeflectionMm: s.Lc5LiveDeflectionMm,
            Lc1G1StressMpa: s.Lc1G1StressMpa,
            Lc1G2StressMpa: s.Lc1G2StressMpa,
            Lc1G2CStressMpa: s.Lc1G2CStressMpa,
            Lc1G3StressMpa: s.Lc1G3StressMpa,
            Lc1G4StressMpa: s.Lc1G4StressMpa,
            Lc2G1StressMpa: s.Lc2G1StressMpa,
            Lc2G2StressMpa: s.Lc2G2StressMpa,
            Lc2G2CStressMpa: s.Lc2G2CStressMpa,
            Lc2G3StressMpa: s.Lc2G3StressMpa,
            Lc2G4StressMpa: s.Lc2G4StressMpa,
            CompliancePassed: s.CompliancePassed && effectiveLc7Passed,
            ComplianceVerdict: effectiveLc7Passed ? s.ComplianceVerdict : $"LC7 五区壳板未通过（{lc7Audit.VerdictSummary}）",
            ComplianceNotes: ["参数指纹 100% 匹配本地 SQLite 经验库已验证样本（含相同模板哈希与荷载/材料边界）。"],
            ErrorMessage: string.Empty,
            MassPortalKg: s.MassPortalKg,
            MassGuardrailKg: s.MassGuardrailKg,
            MassVehicleKg: s.MassVehicleKg,
            PortalStressLc1Mpa: s.PortalStressLc1Mpa,
            PortalStressLc2Mpa: s.PortalStressLc2Mpa,
            PortalStressLc4Mpa: s.PortalStressLc4Mpa,
            CaseDirectory: s.CaseDirectory,
            DbFilePath: File.Exists(dbPath) ? dbPath : string.Empty,
            ContourDisplacementSourcePath: Png(0),
            ContourStressSourcePath: Png(1),
            ContourFatigueSourcePath: request.IncludeFatigue ? Png(fatigueIndex) : string.Empty,
            ContourShellArchSourcePath: request.IncludeShellContours ? Png(shellIndex) : string.Empty,
            ContourShellMidZoomSourcePath: request.IncludeShellContours ? Png(shellIndex + 1) : string.Empty,
            ContourShellHatchZoomSourcePath: request.IncludeShellContours ? Png(shellIndex + 2) : string.Empty,
            ContourModalSourcePath: request.IncludeModal ? Png(modalIndex) : string.Empty,
            ContourModal2SourcePath: request.IncludeModal ? Png(modalIndex + 1) : string.Empty,
            ContourModal3SourcePath: request.IncludeModal ? Png(modalIndex + 2) : string.Empty,
            ModalFrequenciesHz: modals,
            ModalPrestressed: request.ModalPrestressed,
            ModalResonanceSummary: modalAudit.Summary,
            FatigueReport: reevaluatedFatigue,
            ScenarioMappingNote: cacheNote,
            ContourWalkwayLc7SourcePath: request.IncludeShellContours ? Png(shellIndex + 3) : string.Empty,
            ShellElementCount: s.ShellElementCount,
            ShellMassKg: s.ShellMassKg,
            ShellAllowableMpa: s.ShellAllowableMpa,
            ShellLc1P35StressMpa: s.ShellLc1P35StressMpa,
            ShellLc7P35StressMpa: s.ShellLc7P35StressMpa,
            ShellLc7P35WrelMm: s.ShellLc7P35WrelMm,
            ShellLc7P17StressMpa: s.ShellLc7P17StressMpa,
            ShellLc7P17WrelMm: s.ShellLc7P17WrelMm,
            ShellLc7P11StressMpa: s.ShellLc7P11StressMpa,
            ShellLc7P18StressMpa: s.ShellLc7P18StressMpa,
            ShellLc7P16StressMpa: s.ShellLc7P16StressMpa,
            ShellLc7Passed: effectiveLc7Passed,
            SafetyAudit: safety,
            EstimatedVehicleCostRmb: s.EstimatedVehicleCostRmb,
            TemplateSha256: effectiveTpl,
            ParamFingerprint: effectiveFp,
            RequestedFatigueWorkClass: FatigueAndModalEvaluationService.NormalizeWorkClass(request.FatigueWorkClass),
            ModalDataComplete: modalAudit.HasModalData,
            ModalResonancePassed: modalAudit.ResonancePassed)
        {
            IsFromCache = true,
            OriginalRunTimestamp = completed,
            StartedAt = s.ElapsedMs > 0 ? completed?.AddMilliseconds(-s.ElapsedMs) : null,
            CompletedAt = completed
        };
        return request.RenderContours ? FiveDomainRuntimeDeck.WithPlotPeaks(cachedReport) : cachedReport;
    }

    /// <summary>
    /// Deterministic neuro-symbolic post-solve diagnosis (Static + Multi-Material + Dual-Standard Fatigue):
    /// - Uses dynamic per-material limits (fixing legacy Q355B hardcoding for 6061-T6 / stainless / high-strength steels).
    /// - Automatically prescribes targeted domain thickening &amp; K3 weld grinding when fatigue safety factor nf &lt; 1.0.
    /// - Identifies governing bottleneck &amp; largest lightweighting headroom in dual plain+expert language.
    /// </summary>
    public static PostSolveDiagnosisResult DiagnoseAndRecommendNextStep(
        FiveDomainParameterTarget t,
        CorrosionEnvironmentLevel corrosion,
        bool compliancePassed,
        double lc1S, double lc1U, double lc2S, double lc2U, double lc2Uz, double lc4S, double lc5U,
        double lc2Sg1, double lc2Sg2, double lc2Sg2c, double lc2Sg3, double lc2Sg4,
        double portalS2, double massTotalKg, double massPlateKg,
        DualStandardFatigueReport? fatigueReport = null)
    {
        var diagTrussMat = VehicleMaterialCatalogService.GetMaterial(t.TrussMaterialCode, "Q355B");
        var diagPortalMat = VehicleMaterialCatalogService.GetMaterial(t.PortalMaterialCode, "Q355B");
        var diagPlateMat = VehicleMaterialCatalogService.GetMaterial(t.EffectivePlateMaterialCode, t.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var diagMatVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            t.TrussMaterialCode, t.PortalMaterialCode, t.GuardrailMaterialCode, t.EffectivePlateMaterialCode);

        var requiredMinWall = corrosion switch
        {
            CorrosionEnvironmentLevel.Severe => diagTrussMat.MinWallSevereMm,
            CorrosionEnvironmentLevel.Mild => diagTrussMat.MinWallMildMm,
            _ => diagTrussMat.MinWallModerateMm
        };

        var activeAllowA = diagTrussMat.AllowableComboAMpa;
        var activeAllowB = diagTrussMat.AllowableComboBMpa;
        var activeAllowC = diagTrussMat.AllowableComboCMpa;
        var activeTotalDeflLim = diagMatVal.CantileverTotalDeflectionLimitMm;
        var activeLiveDeflLim = diagMatVal.CantileverLiveDeflectionLimitMm;
        var isAluminumPlate = diagPlateMat.IsAluminum || t.PlateMatRatio < 0.6;
        var minPlateReq = isAluminumPlate ? Math.Max(5.0m, diagPlateMat.MinWalkwayPlateMm) : diagPlateMat.MinWalkwayPlateMm;
        var hasFatigueDeficit = fatigueReport is { PassedK4: false };

        if (!compliancePassed || hasFatigueDeficit)
        {
            var next = t;
            var fixReasons = new List<string>();

            if (t.UpperT < requiredMinWall) { next = next with { UpperT = requiredMinWall }; fixReasons.Add($"上弦主梁壁厚补齐至 {requiredMinWall:0.#} mm（防锈下限）"); }
            if (t.LowerT < requiredMinWall) { next = next with { LowerT = requiredMinWall }; fixReasons.Add($"下弦主梁壁厚补齐至 {requiredMinWall:0.#} mm（防锈下限）"); }
            if (t.Col70T < requiredMinWall) { next = next with { Col70T = requiredMinWall }; fixReasons.Add($"端框立柱壁厚补齐至 {requiredMinWall:0.#} mm"); }
            if (t.WebT < requiredMinWall) { next = next with { WebT = requiredMinWall }; fixReasons.Add($"斜腹杆壁厚补齐至 {requiredMinWall:0.#} mm"); }
            if (t.TowerT < requiredMinWall) { next = next with { TowerT = requiredMinWall }; fixReasons.Add($"端塔爬梯壁厚补齐至 {requiredMinWall:0.#} mm"); }

            if (!isAluminumPlate && (t.PlateMidT < minPlateReq || t.PlateIncT < minPlateReq))
            {
                next = next with { PlateMidT = Math.Max(minPlateReq, next.PlateMidT), PlateIncT = Math.Max(minPlateReq, next.PlateIncT) };
                fixReasons.Add($"{diagPlateMat.Code} 钢走道板恢复至 ≥{minPlateReq:0.#} mm 以通过 3.5 kN 局部踩踏校核");
            }
            else if (isAluminumPlate && (t.PlateMidT < minPlateReq || t.PlateIncT < minPlateReq))
            {
                next = next with { PlateMidT = Math.Max(minPlateReq, next.PlateMidT), PlateIncT = Math.Max(minPlateReq, next.PlateIncT) };
                fixReasons.Add($"{diagPlateMat.Code} 铝走道板恢复至 ≥{minPlateReq:0.#} mm");
            }

            if (lc1U > activeTotalDeflLim || lc2U > activeTotalDeflLim || lc5U > activeLiveDeflLim)
            {
                var targetB = next.UpperB < 80m ? 80m : Math.Min(90m, next.UpperB + 10m);
                var targetT = Math.Max(requiredMinWall, next.UpperB < 80m ? 5.0m : Math.Min(6.5m, next.UpperT + 1.0m));
                next = next with
                {
                    UpperB = targetB, UpperH = targetB, UpperT = targetT,
                    LowerB = targetB, LowerH = targetB, LowerT = Math.Max(targetT, next.LowerT)
                };
                fixReasons.Add($"悬臂下垂超出 {diagTrussMat.Code} 限值（总下垂限 {activeTotalDeflLim:0.00} mm / 活载下垂限 {activeLiveDeflLim:0.00} mm），按最高降挠效率比将上/下弦主梁扩至 {targetB:0.#}×{targetB:0.#}×{targetT:0.#} mm");
            }

            if (lc1S > activeAllowA || lc2S > activeAllowB || lc4S > activeAllowC)
            {
                if (lc2Sg3 >= Math.Max(lc2Sg1, lc2Sg2))
                {
                    next = next with { WebT = Math.Min(7.0m, Math.Max(next.WebT + 1.0m, 5.0m)) };
                    fixReasons.Add($"峰值应力集中于 G3 斜腹杆（{lc2Sg3:0.0} > {activeAllowB:0.0} MPa），定向加厚腹杆壁厚至 {next.WebT:0.#} mm");
                }
                else
                {
                    next = next with
                    {
                        UpperT = Math.Min(7.0m, Math.Max(next.UpperT + 1.0m, 5.0m)),
                        LowerT = Math.Min(7.0m, Math.Max(next.LowerT + 1.0m, 5.0m))
                    };
                    fixReasons.Add($"主弦杆应力超 {diagTrussMat.Code} 许用上限（{activeAllowB:0.0} MPa），定向加厚上/下弦壁厚至 {next.UpperT:0.#}/{next.LowerT:0.#} mm");
                }
            }

            if (portalS2 > diagPortalMat.AllowableComboBMpa)
            {
                next = next with { PortalTf = Math.Min(8.5m, next.PortalTf + 1.0m), PortalTw = Math.Min(10.0m, next.PortalTw + 1.0m) };
                fixReasons.Add($"上部 H150 门架偏载风载应力超 {diagPortalMat.Code} 限值（{diagPortalMat.AllowableComboBMpa:0.0} MPa），提升至翼缘 {next.PortalTf:0.#} / 腹板 {next.PortalTw:0.#} mm");
            }

            if (hasFatigueDeficit && fatigueReport is not null)
            {
                var ctrlDomId = fatigueReport.ControllingDomain.DomainId;
                var elemHint = fatigueReport.ControllingDomain.ControllingElementId is int eid ? $"（单元 #{eid}）" : string.Empty;
                switch (ctrlDomId)
                {
                    case "G3":
                        if (next.WebT < 7.0m) next = next with { WebT = Math.Min(7.0m, next.WebT + 1.0m) };
                        fixReasons.Add($"焊缝疲劳短板位于 G3 斜腹杆{elemHint}（{fatigueReport.WorkClass} 级 K4 nf={fatigueReport.MinSafetyFactorK4:0.00} < 1.0），定向将腹杆加厚至 {next.WebT:0.#} mm 并建议关键节点按 K3 打磨焊缝验收");
                        break;
                    case "G1":
                        if (next.UpperT < 7.0m) next = next with { UpperT = Math.Min(7.0m, next.UpperT + 1.0m) };
                        fixReasons.Add($"焊缝疲劳短板位于 G1 上弦主梁{elemHint}（K4 nf={fatigueReport.MinSafetyFactorK4:0.00} < 1.0），定向加厚上弦壁厚至 {next.UpperT:0.#} mm 并配 K3 焊缝打磨");
                        break;
                    case "G2":
                        if (next.LowerT < 7.0m) next = next with { LowerT = Math.Min(7.0m, next.LowerT + 1.0m) };
                        fixReasons.Add($"焊缝疲劳短板位于 G2 下弦主梁{elemHint}（K4 nf={fatigueReport.MinSafetyFactorK4:0.00} < 1.0），定向加厚下弦壁厚至 {next.LowerT:0.#} mm 并配 K3 焊缝打磨");
                        break;
                    case "G2C":
                        if (next.Col70T < 7.0m) next = next with { Col70T = Math.Min(7.0m, next.Col70T + 1.0m) };
                        fixReasons.Add($"焊缝疲劳短板位于 G2C 过渡端柱{elemHint}（K4 nf={fatigueReport.MinSafetyFactorK4:0.00} < 1.0），定向加厚端柱壁厚至 {next.Col70T:0.#} mm");
                        break;
                    case "G4":
                        if (next.TowerT < 7.0m) next = next with { TowerT = Math.Min(7.0m, next.TowerT + 1.0m) };
                        fixReasons.Add($"焊缝疲劳短板位于 G4 端塔{elemHint}（K4 nf={fatigueReport.MinSafetyFactorK4:0.00} < 1.0），定向加厚端塔壁厚至 {next.TowerT:0.#} mm");
                        break;
                    case "G5":
                        if (next.PortalTf < 8.5m) next = next with { PortalTf = Math.Min(8.5m, next.PortalTf + 1.0m) };
                        fixReasons.Add($"焊缝疲劳短板位于 G5 上部门架（K4 nf={fatigueReport.MinSafetyFactorK4:0.00} < 1.0），定向加厚门架翼缘至 {next.PortalTf:0.#} mm");
                        break;
                }
            }

            var changed = next != t;
            var prefixTag = !compliancePassed ? "检测到静力/刚度或壁厚红线超限" : $"静力虽已过关，但 {fatigueReport!.WorkClass} 级焊缝疲劳安全裕度不足";
            var summary = changed
                ? $"{prefixTag}，系统按 {diagTrussMat.Code} 规范机理自动开出最小代价修正处方：{string.Join("；", fixReasons)}。可直接点击下方「一键实算自动修正方案」闭环验证。"
                : $"{prefixTag}：建议优先将该控制部位焊缝按 K3（S.Q）圆滑打磨与 100% 探伤验收，或重新调整截面外廓后复核。";
            return new PostSolveDiagnosisResult(
                summary,
                changed ? next : null,
                changed ? "系统自动反推最小代价合规修正方案" : null,
                changed ? "🛠️ 一键实算自动修正方案" : null);
        }

        // Compliant case: diagnose domain redundancy & propose next-round lightweighting when headroom exists
        var etaG4 = lc2Sg4 / activeAllowB * 100.0;
        var etaPortal = portalS2 > 0.1 ? portalS2 / diagPortalMat.AllowableComboBMpa * 100.0 : 0.0;
        var plateSharePct = massTotalKg > 1.0 ? massPlateKg / massTotalKg * 100.0 : 0.0;
        var deflMarginPct = (activeTotalDeflLim - lc2U) / activeTotalDeflLim * 100.0;

        if (corrosion != CorrosionEnvironmentLevel.Severe &&
            !diagTrussMat.IsAluminum &&
            deflMarginPct >= 14.0 &&
            (t.TowerT > 4.0m || t.WebT > 4.0m || t.UpperT > 4.0m || t.LowerT > 4.0m || (!(t.PlateMatRatio < 0.6) && t.PlateMidT > 3.5m) || t.PortalTf > 6.0m || t.FlangeT > 16.0m))
        {
            var nextLw = t with
            {
                UpperT = Math.Max(requiredMinWall, Math.Min(t.UpperT, 4.0m)),
                LowerT = Math.Max(requiredMinWall, Math.Min(t.LowerT, 4.0m)),
                Col70T = Math.Max(requiredMinWall, Math.Min(t.Col70T, 4.0m)),
                WebT = Math.Max(requiredMinWall, Math.Min(t.WebT, 4.0m)),
                TowerT = Math.Max(requiredMinWall, Math.Min(t.TowerT, 4.0m)),
                PlateMidT = t.PlateMatRatio < 0.6 ? t.PlateMidT : Math.Min(t.PlateMidT, 3.5m),
                PlateIncT = t.PlateMatRatio < 0.6 ? t.PlateIncT : Math.Min(t.PlateIncT, 3.5m),
                PortalTf = Math.Min(t.PortalTf, 6.0m),
                PortalTw = Math.Min(t.PortalTw, 8.0m),
                FlangeT = Math.Min(t.FlangeT, 16.0m)
            };
            if (nextLw != t)
            {
                var summary = $"当前实算全部达标且刚度余量充足（LC2 挠度余量 {deflMarginPct:0.0}%，G4 端塔应力利用率仅 {etaG4:0.0}%{(etaPortal > 0.1 ? $"，上部 H150 门架利用率仅 {etaPortal:0.0}%" : "")}，走道板占悬挂质量 {plateSharePct:0.0}%）。建议下一轮锁定外廓，将上述高冗余域壁厚协同收敛至 4.0 mm / 门架 6+8 mm / 钢走道板 3.5 mm / 法兰 16 mm 释放整车轻量化潜力。";
                return new PostSolveDiagnosisResult(
                    summary,
                    nextLw,
                    "智能反推下一轮整车纯钢零干涉减重方案",
                    "⚡ 一键实算下一轮减重建议");
            }
        }

        if (corrosion != CorrosionEnvironmentLevel.Severe &&
            t.PlateMatRatio >= 0.6 &&
            deflMarginPct >= 8.0 &&
            plateSharePct >= 16.0)
        {
            var nextAl = t with { PlateMidT = 5.0m, PlateIncT = 5.0m, PlateMatRatio = 0.34395, PlateMaterialCode = "5052-H32" };
            var summary = $"纯钢闭口管已逼近中腐蚀 4.0 mm 下限，当前剩余最大质量大户为走道花纹板（占悬挂总重 {plateSharePct:0.0}%）；若允许跨材升级，可将走道板切换为 5.0 mm 5052 铝花纹板，预计可进一步净减重约 500 kg 且同步降低悬臂挠度与风摆。";
            return new PostSolveDiagnosisResult(
                summary,
                nextAl,
                "智能反推 5.0 mm 铝花纹板跨材深度减重方案",
                "⚡ 一键实算 5 mm 铝板深度减重");
        }

        return new PostSolveDiagnosisResult(
            $"各结构域应力分布均衡（{diagTrussMat.Code} 最大应力利用率 LC2 η={lc2S / activeAllowB * 100.0:0.0}%，悬臂挠度余量 {deflMarginPct:0.0}%，6 级风侧摆 {lc2Uz:0.00} mm），已处于当前约束条件下的 Pareto 高效前沿，可直接用于三维改模或定型发布交付包。",
            null, null, null);
    }

    public static string TryParseModalEffectiveMassSummary(string solverOutPath, int modeCount = 6)
    {
        if (string.IsNullOrWhiteSpace(solverOutPath) || !File.Exists(solverOutPath))
        {
            return string.Empty;
        }

        try
        {
            var text = File.ReadAllText(solverOutPath);
            var ratios = new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase);
            foreach (var axis in new[] { "X", "Y", "Z" })
            {
                var pattern = $@"PARTICIPATION FACTOR CALCULATION \*+\s+{axis}\s+DIRECTION[\s\S]*?sum\s+[0-9E.+\-]+\s+([0-9E.+\-]+)";
                var m = Regex.Match(text, pattern, RegexOptions.CultureInvariant);
                if (m.Success && double.TryParse(m.Groups[1].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var ratio))
                {
                    ratios[axis] = ratio * 100.0;
                }
            }

            if (ratios.Count == 0)
            {
                return string.Empty;
            }

            var parts = ratios.Select(kv => $"{kv.Key}向 {kv.Value:0.0}%");
            var maxPct = ratios.Values.Max();
            var effectiveModes = modeCount > 0 ? modeCount : 6;
            var suffix = maxPct < 85.0
                ? $"（前 {effectiveModes} 阶主要捕捉双悬臂低阶弯曲、扭转与侧摆主振型；若需开展多向地震反应谱分析需继续扩阶使各主向累积有效质量参与比 ≥ 85%）"
                : "（满足有效质量参与比 ≥ 85% 动力学完备性要求）";
            return $"前 {effectiveModes} 阶累积有效质量参与比：{string.Join("、", parts)}{suffix}。";
        }
        catch
        {
            return string.Empty;
        }
    }

    /// <summary>
    /// Launches local ANSYS Mechanical APDL GUI directly inside the solved case directory
    /// with <c>start180.ans</c> / <c>resume_view.mac</c> pre-populated so the 3D database (<c>truss_case.db</c>)
    /// and solid rainbow contour load automatically for interactive inspection.
    /// </summary>
    public static bool LaunchAnsysGuiWithDatabase(
        string solverExecutablePath,
        string caseDirectory,
        bool isModalRun,
        out string message,
        bool preferFatigueContour = false)
    {
        if (string.IsNullOrWhiteSpace(caseDirectory) || !Directory.Exists(caseDirectory))
        {
            message = "当前还没有可供查看的本机 ANSYS 实算数据库（.db）。请先执行一次本机 ANSYS 实算复核。";
            return false;
        }

        var dbPath = Path.Combine(caseDirectory, "truss_case.db");
        if (!File.Exists(dbPath))
        {
            message = "该次实算未生成交互数据库文件（truss_case.db），请重新执行一次本机 ANSYS 实算复核。";
            return false;
        }

        // A stale-looking lock can still belong to a running solver or a viewer.
        // Do not touch macros or try to recreate a disconnected WLB result.
        var lockPath = Path.Combine(caseDirectory, "truss_case.lock");
        if (File.Exists(lockPath))
        {
            message = "算例存在 truss_case.lock，请先确认求解或查看进程是否仍在运行。已保留锁文件和原始结果。";
            return false;
        }
        try
        {
            using var result = File.OpenRead(Path.Combine(caseDirectory, "truss_case.rst"));
            if (result.ReadByte() < 0)
            {
                message = "该算例的 truss_case.rst 为空，请核对求解日志和归档记录。";
                return false;
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            message = "无法读取 truss_case.rst。若已归档，请将 WLB 接回 F 盘后重试。也可在“归档记录”中核验原路径。";
            return false;
        }

        if (string.IsNullOrWhiteSpace(solverExecutablePath) || !File.Exists(solverExecutablePath))
        {
            message = "未找到本机 ANSYS Mechanical APDL 可执行程序，无法直接拉起 GUI。";
            return false;
        }

        try
        {
            caseDirectory = SolverResultArchive.RequireLocal(caseDirectory);
            var binDir = Path.GetDirectoryName(solverExecutablePath)!;
            var wrapper = ApdlBatchRunner.ResolveVersionedBatchWrapper(binDir, FileVersionInfo.GetVersionInfo(solverExecutablePath).FileVersion)
                          ?? solverExecutablePath;

            var titleText = isModalRun
                ? "JC-GD-NG Mode-1 3D Vibration Shape"
                : "JC-GD-NG LC2 3D Displacement USUM (mm)";

            static string BuildPlotMacro(string setLine, string title, bool plotStress) => string.Join("\r\n",
            [
                "/POST1",
                "ALLSEL,ALL",
                "FILE,truss_case,rst",
                setLine,
                "/GRAPHICS,POWER",
                "/ESHAPE,1",
                "/PLOPTS,DATE,1",
                "/PLOPTS,DATE,2",
                "/TYPE,1,3",
                "/SHADE,1,1",
                "/GLINE,1,0",
                "/RGB,INDEX,100,100,100,0",
                "/RGB,INDEX,80,80,80,13",
                "/RGB,INDEX,60,60,60,14",
                "/RGB,INDEX,0,0,0,15",
                "/VIEW,1,1.0,0.55,1.25",
                "/VUP,1,Y",
                "/AUTO,1",
                "/DIST,1,1.12,1",
                "/DSCALE,1,AUTO",
                $"/TITLE,{title}",
                plotStress
                    ? "CMSEL,S,DOM_G1_UPPER\r\nCMSEL,A,DOM_G2_LOWER\r\nCMSEL,A,DOM_G2_COL70\r\nCMSEL,A,DOM_G3_WEB50\r\nCMSEL,A,DOM_G3_FIXED\r\nCMSEL,A,DOM_G4_TOWER50"
                    : "ESEL,S,TYPE,,1\r\nESEL,A,TYPE,,3",
                "NSLE,S",
                plotStress ? "PLNSOL,S,EQV,0" : "PLNSOL,U,SUM,0"
            ]);

            var mesh3dMacro = string.Join("\r\n",
            [
                "/POST1",
                "ALLSEL,ALL",
                "/GRAPHICS,POWER",
                "/ESHAPE,1",
                "/PLOPTS,DATE,1",
                "/PLOPTS,DATE,2",
                "/TYPE,1,3",
                "/SHADE,1,1",
                "/PNUM,TYPE,0",
                "/NUM,0",
                "/GLINE,1,0",
                "/RGB,INDEX,100,100,100,0",
                "/RGB,INDEX,80,80,80,13",
                "/RGB,INDEX,60,60,60,14",
                "/RGB,INDEX,0,0,0,15",
                "/VIEW,1,1.0,0.48,1.25",
                "/VUP,1,Y",
                "/DSCALE,1,OFF",
                "ESEL,S,TYPE,,1",
                "ESEL,A,TYPE,,3",
                "NSLE,S",
                "/AUTO,1",
                "/TITLE,JC-GD-NG Full 3D Vehicle (BEAM188 Frame + 29 SHELL181 Plates)",
                "EPLOT"
            ]);

            var lc7DeckMacro = string.Join("\r\n",
            [
                "/POST1",
                "ALLSEL,ALL",
                "FILE,truss_case,rst",
                "SET,7,1",
                "SHELL,BOT",
                "/GRAPHICS,POWER",
                "/ESHAPE,1",
                "/PLOPTS,DATE,1",
                "/PLOPTS,DATE,2",
                "/TYPE,1,3",
                "/SHADE,1,1",
                "/GLINE,1,0",
                "/RGB,INDEX,100,100,100,0",
                "/RGB,INDEX,80,80,80,13",
                "/RGB,INDEX,60,60,60,14",
                "/RGB,INDEX,0,0,0,15",
                "/VIEW,1,0.65,0.80,1.15",
                "/VUP,1,Y",
                "/DSCALE,1,AUTO",
                "CMSEL,S,EL_DK_P35",
                "CMSEL,A,EL_DK_P17",
                "NSLE,S",
                "/AUTO,1",
                "/TITLE,LC7 JT/T 1430 3.5kN Standing Load - SHELL181 Von Mises Stress (MPa)",
                "PLNSOL,S,EQV,0"
            ]);

            var isoMacro = string.Join("\r\n",
            [
                "/VIEW,1,1.0,0.55,1.25",
                "/VUP,1,Y",
                "/AUTO,1",
                "/DIST,1,1.12,1",
                "/REPLOT"
            ]);

            File.WriteAllText(Path.Combine(caseDirectory, "view_lc2_disp.mac"),
                BuildPlotMacro(isModalRun ? "SET,1,1" : "SET,2,1", titleText, plotStress: false), Encoding.ASCII);
            File.WriteAllText(Path.Combine(caseDirectory, "view_lc2_stress.mac"),
                BuildPlotMacro(isModalRun ? "SET,1,2" : "SET,2,1",
                    isModalRun ? "JC-GD-NG Mode-2 3D Vibration Shape" : "JC-GD-NG LC2 3D Primary Steel Stress SEQV (MPa)",
                    plotStress: !isModalRun), Encoding.ASCII);
            File.WriteAllText(Path.Combine(caseDirectory, "view_lc1_disp.mac"),
                BuildPlotMacro(isModalRun ? "SET,1,3" : "SET,1,1",
                    isModalRun ? "JC-GD-NG Mode-3 3D Vibration Shape" : "JC-GD-NG LC1 3D Displacement USUM (mm)",
                    plotStress: false), Encoding.ASCII);
            if (!isModalRun)
            {
                File.WriteAllText(Path.Combine(caseDirectory, "view_fat_ds.mac"),
                    BuildPlotMacro("SET,5,1", "JC-GD-NG 3D Fatigue Stress Range Delta-Sigma (MPa)", plotStress: true),
                    Encoding.ASCII);
                File.WriteAllText(Path.Combine(caseDirectory, "view_lc7_deck.mac"), lc7DeckMacro, Encoding.ASCII);
            }
            File.WriteAllText(Path.Combine(caseDirectory, "view_mesh_3d.mac"), mesh3dMacro, Encoding.ASCII);
            File.WriteAllText(Path.Combine(caseDirectory, "view_iso.mac"), isoMacro, Encoding.ASCII);
            File.WriteAllText(Path.Combine(caseDirectory, "resume_view.mac"),
                "RESUME,truss_case,db\r\n" + BuildPlotMacro(isModalRun ? "SET,1,1" : "SET,2,1", titleText, plotStress: false),
                Encoding.ASCII);

            // ANSYS 16.0 ~ 2025 R1+ reads "start.ans" when launched with "-s read".
            // CRITICAL ORDER:
            //   1) RESUME,truss_case,db FIRST (otherwise RESUME overwrites toolbar abbreviations back to DB defaults!)
            //   2) Register comma-free *ABBR macro bindings (commas truncate *ABBR field 2 in APDL!)
            //   3) Activate /SHOW,WIN32 and load LC2 / Mode-1 results + plot settings.
            var startAns = string.Join("\r\n",
            [
                "! Auto-generated startup script for JC-GD-NG interactive GUI inspection",
                "RESUME,truss_case,db",
                isModalRun
                    ? "*ABBR,MODE_1,view_lc2_disp\r\n*ABBR,MODE_2,view_lc2_stress\r\n*ABBR,MODE_3,view_lc1_disp\r\n*ABBR,MESH_3D,view_mesh_3d"
                    : "*ABBR,LC2_DISP,view_lc2_disp\r\n*ABBR,LC2_STRS,view_lc2_stress\r\n*ABBR,LC7_DECK,view_lc7_deck\r\n*ABBR,FAT_DS,view_fat_ds\r\n*ABBR,MESH_3D,view_mesh_3d\r\n*ABBR,LC1_DISP,view_lc1_disp",
                "*ABBR,ISO_VIEW,view_iso",
                "/SHOW,WIN32",
                (!isModalRun && preferFatigueContour) ? "/INPUT,view_fat_ds,mac" : "/INPUT,view_lc2_disp,mac",
                ""
            ]);
            File.WriteAllText(Path.Combine(caseDirectory, "start.ans"), startAns, Encoding.ASCII);

            var psi = new ProcessStartInfo
            {
                FileName = wrapper,
                WorkingDirectory = caseDirectory,
                UseShellExecute = false
            };
            SolverResultArchive.UseLocalScratch(psi, caseDirectory);
            psi.ArgumentList.Add("-g");
            psi.ArgumentList.Add("-s");
            psi.ArgumentList.Add("read");
            psi.ArgumentList.Add("-d");
            psi.ArgumentList.Add("win32");
            psi.ArgumentList.Add("-j");
            psi.ArgumentList.Add("truss_case");
            psi.ArgumentList.Add("-dir");
            psi.ArgumentList.Add(caseDirectory);
            foreach (var key in psi.Environment.Keys.ToArray())
            {
                if (key.EndsWith("_API_KEY", StringComparison.OrdinalIgnoreCase) ||
                    key.EndsWith("_TOKEN", StringComparison.OrdinalIgnoreCase) ||
                    key.Contains("SECRET", StringComparison.OrdinalIgnoreCase))
                {
                    psi.Environment.Remove(key);
                }
            }

            using var proc = Process.Start(psi);
            if (proc is null)
            {
                message = "未能启动 ANSYS Mechanical APDL GUI 进程。";
                return false;
            }

            message = isModalRun
                ? "已拉起本机 ANSYS Mechanical APDL 交互界面，并自动载入 `truss_case.db` 三维数据库与 12 阶模态结果；顶部工具栏已注册 **`MODE_1` / `MODE_2` / `MODE_3` / `MESH_3D`（整车统一青色梁-壳网格）/ `ISO_VIEW`** 一键切图按钮。"
                : "已拉起本机 ANSYS Mechanical APDL 交互界面，并自动载入 `truss_case.db` 三维数据库与多工况/走道板/疲劳结果；顶部工具栏已注册 **`LC2_DISP`（LC2 位移）/ `LC2_STRS`（LC2 等效应力）/ `LC7_DECK`（走道板踩踏应力）/ `FAT_DS`（疲劳应力幅）/ `MESH_3D`（整车统一青色网格）/ `LC1_DISP` / `ISO_VIEW`** 一键切图按钮。";
            return true;
        }
        catch (Exception ex)
        {
            message = $"启动 ANSYS GUI 失败：{Regex.Replace(ex.Message, @"[A-Za-z]:\\[^\s；;。，,]+", "[本地算例目录]")}";
            return false;
        }
    }

    public static bool TryResolvePresetByLetter(
        string letter,
        out string scenarioTag,
        out string schemeLabel,
        out FiveDomainParameterTarget target,
        out CorrosionEnvironmentLevel defaultCorrosion)
    {
        defaultCorrosion = CorrosionEnvironmentLevel.Moderate;
        switch (letter.Trim().ToUpperInvariant())
        {
            case "A":
                scenarioTag = "S02_OURS_TIP_G4T4_P35";
                schemeLabel = "方案A（悬臂端死重优先零干涉减重）";
                target = new(70, 70, 5, 70, 70, 5, 5, 5, 4, 3.5m, 3.5m, PortalTf: 7.0m, PortalTw: 10.0m, GuardrailT: 3.0m, FlangeT: 20.0m);
                return true;
            case "B":
                scenarioTag = "S03_OURS_MOD_LW_T4_P35";
                schemeLabel = "方案B（中腐蚀整车协同零干涉纯钢减重）";
                target = new(70, 70, 4, 70, 70, 4, 4, 4, 4, 3.5m, 3.5m, PortalTf: 6.0m, PortalTw: 8.0m, GuardrailT: 3.0m, FlangeT: 16.0m);
                return true;
            case "C":
                scenarioTag = "S04_OURS_MOD_LW_AL5MM";
                schemeLabel = "方案C（中腐蚀整车减重 + 5 mm 铝花纹走道板）";
                target = new(70, 70, 4, 70, 70, 4, 4, 4, 4, 5.0m, 5.0m, PlateMatRatio: 0.34395, PortalTf: 6.0m, PortalTw: 8.0m, GuardrailT: 3.0m, FlangeT: 16.0m);
                return true;
            case "D":
                scenarioTag = "S05_OURS_STIFF_LIGHT";
                schemeLabel = "方案D（悬臂刚度/抗风增强 + 净减重协同方案）";
                target = new(80, 80, 5, 80, 80, 5, 5, 5, 4, 3.5m, 3.5m, PortalTf: 6.5m, PortalTw: 8.5m, GuardrailT: 3.0m, FlangeT: 18.0m);
                return true;
            case "E":
                scenarioTag = "S07_OURS_LOAD_2400KG_OPT";
                schemeLabel = "方案E（+50% 载重升级 2400 kg 整车协同方案）";
                target = new(80, 80, 5, 80, 80, 6, 5, 5, 4, 4.0m, 3.5m, RatedLiveLoadKg: 2400.0, PortalTf: 8.0m, PortalTw: 10.0m, GuardrailT: 3.5m, FlangeT: 22.0m);
                return true;
            case "F":
                scenarioTag = "S08_OURS_SEVERE_CORR_T6";
                schemeLabel = "方案F（沿海强腐蚀合规 t≥6.0 mm 整车方案）";
                target = new(70, 70, 6, 70, 70, 6, 6, 6, 6, 4.0m, 4.0m, PortalTf: 8.0m, PortalTw: 10.0m, GuardrailT: 4.0m, FlangeT: 20.0m);
                defaultCorrosion = CorrosionEnvironmentLevel.Severe;
                return true;
            default:
                scenarioTag = string.Empty;
                schemeLabel = string.Empty;
                target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m);
                return false;
        }
    }

    public static bool TryResolvePresetByTag(
        string scenarioTag,
        out string schemeLabel,
        out FiveDomainParameterTarget target,
        out CorrosionEnvironmentLevel defaultCorrosion)
    {
        var mapLetter = scenarioTag.ToUpperInvariant() switch
        {
            "S02_OURS_TIP_G4T4_P35" => "A",
            "S03_OURS_MOD_LW_T4_P35" => "B",
            "S04_OURS_MOD_LW_AL5MM" => "C",
            "S05_OURS_STIFF_LIGHT" => "D",
            "S07_OURS_LOAD_2400KG_OPT" => "E",
            "S08_OURS_SEVERE_CORR_T6" => "F",
            _ => string.Empty
        };

        if (!string.IsNullOrEmpty(mapLetter))
        {
            return TryResolvePresetByLetter(mapLetter, out _, out schemeLabel, out target, out defaultCorrosion);
        }

        defaultCorrosion = CorrosionEnvironmentLevel.Moderate;
        if (string.Equals(scenarioTag, "S01_TRAD_V2_CHORD_60x4", StringComparison.OrdinalIgnoreCase))
        {
            schemeLabel = "传统单域优化对照（60×60×4 弦杆）";
            target = new(60, 60, 4, 60, 60, 4, 5, 5, 5, 4.0m, 4.0m);
            return true;
        }

        if (string.Equals(scenarioTag, "S06_BASE_LOAD_2400KG", StringComparison.OrdinalIgnoreCase))
        {
            schemeLabel = "基准车直载 2400 kg 对比";
            target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m, RatedLiveLoadKg: 2400.0);
            return true;
        }

        schemeLabel = string.Empty;
        target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m);
        return false;
    }

    private static string? ResolveDescriptivePresetLetter(string text)
    {
        if (text.Contains("强腐蚀", StringComparison.Ordinal))
        {
            return "F";
        }

        if (text.Contains("2.4吨", StringComparison.Ordinal) || text.Contains("2.4 吨", StringComparison.Ordinal) ||
            text.Contains("2400", StringComparison.Ordinal) || text.Contains("提载", StringComparison.Ordinal))
        {
            return "E";
        }

        if (text.Contains("铝花纹板", StringComparison.Ordinal) || text.Contains("铝板", StringComparison.Ordinal) ||
            text.Contains("铝走道", StringComparison.Ordinal) || text.Contains("跨材", StringComparison.Ordinal))
        {
            return "C";
        }

        if (text.Contains("抗风", StringComparison.Ordinal) || text.Contains("提刚", StringComparison.Ordinal))
        {
            return "D";
        }

        if (text.Contains("越轻越刚", StringComparison.Ordinal) || text.Contains("刚度不降", StringComparison.Ordinal) ||
            text.Contains("保守减重", StringComparison.Ordinal))
        {
            return "A";
        }

        if (text.Contains("纯钢", StringComparison.Ordinal) &&
            (text.Contains("5域", StringComparison.Ordinal) || text.Contains("5 域", StringComparison.Ordinal) ||
             text.Contains("五域", StringComparison.Ordinal) || text.Contains("整车", StringComparison.Ordinal) ||
             text.Contains("轻量化", StringComparison.Ordinal) || text.Contains("减重", StringComparison.Ordinal)))
        {
            return "B";
        }

        if ((text.Contains("5域轻量化", StringComparison.Ordinal) || text.Contains("5 域轻量化", StringComparison.Ordinal) ||
             text.Contains("五域轻量化", StringComparison.Ordinal) || text.Contains("整车轻量化", StringComparison.Ordinal)) &&
            !text.Contains("当前", StringComparison.Ordinal))
        {
            return "B";
        }

        return null;
    }

    private static bool TryResolvePresetByCode(
        string code,
        out string scenarioTag,
        out string schemeLabel,
        out FiveDomainParameterTarget target,
        out CorrosionEnvironmentLevel defaultCorrosion)
    {
        var fullTag = code.ToUpperInvariant() switch
        {
            "S01" => "S01_TRAD_V2_CHORD_60x4",
            "S02" => "S02_OURS_TIP_G4T4_P35",
            "S03" => "S03_OURS_MOD_LW_T4_P35",
            "S04" => "S04_OURS_MOD_LW_AL5MM",
            "S05" => "S05_OURS_STIFF_LIGHT",
            "S06" => "S06_BASE_LOAD_2400KG",
            "S07" => "S07_OURS_LOAD_2400KG_OPT",
            "S08" => "S08_OURS_SEVERE_CORR_T6",
            _ => string.Empty
        };

        scenarioTag = fullTag;
        if (string.IsNullOrEmpty(fullTag))
        {
            schemeLabel = string.Empty;
            target = new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m);
            defaultCorrosion = CorrosionEnvironmentLevel.Moderate;
            return false;
        }

        return TryResolvePresetByTag(fullTag, out schemeLabel, out target, out defaultCorrosion);
    }

    private static bool TryParseCustomTarget(
        string text,
        DesignProjectRecord? activeProject,
        out FiveDomainParameterTarget target,
        out bool matchedExplicitGeometry)
    {
        var baseState = BuildSyncedProjectState(activeProject);
        var upperB = baseState.UpperB;
        var upperH = baseState.UpperH;
        var upperT = baseState.UpperT;
        var lowerB = baseState.LowerB;
        var lowerH = baseState.LowerH;
        var lowerT = baseState.LowerT;
        var col70T = baseState.Col70T;
        var webT = baseState.WebT;
        var towerT = baseState.TowerT;
        var plateMidT = baseState.PlateMidT;
        var plateIncT = baseState.PlateIncT;
        var plateKickT = baseState.EffectivePlateKickT;
        var plateMatRatio = baseState.PlateMatRatio;
        var loadKg = baseState.RatedLiveLoadKg;
        var portalTf = baseState.PortalTf;
        var portalTw = baseState.PortalTw;
        var guardrailB = baseState.GuardrailB > 0m ? baseState.GuardrailB : 30.0m;
        var guardrailT = baseState.GuardrailT;
        var flangeT = baseState.FlangeT;
        var windPa = baseState.WindPressurePa > 0.0 ? baseState.WindPressurePa : 125.0;

        var matchedAny = false;
        var matchedBoundaryOnly = false;

        var um = UpperSpecRegex.Match(text);
        if (um.Success &&
            TryParseDec(um.Groups["b"].Value, out var ub) &&
            TryParseDec(um.Groups["h"].Value, out var uh) &&
            TryParseDec(um.Groups["t"].Value, out var ut))
        {
            upperB = ub; upperH = uh; upperT = ut;
            matchedAny = true;
        }

        var lm = LowerSpecRegex.Match(text);
        if (lm.Success &&
            TryParseDec(lm.Groups["b"].Value, out var lb) &&
            TryParseDec(lm.Groups["h"].Value, out var lh) &&
            TryParseDec(lm.Groups["t"].Value, out var lt))
        {
            lowerB = lb; lowerH = lh; lowerT = lt;
            matchedAny = true;
        }

        var wm = WebThickRegex.Match(text);
        if (wm.Success && TryParseDec(wm.Groups["t"].Value, out var wt) && wt is >= 2m and <= 12m)
        {
            webT = wt;
            matchedAny = true;
        }

        var tm = TowerThickRegex.Match(text);
        if (tm.Success && TryParseDec(tm.Groups["t"].Value, out var tt) && tt is >= 2m and <= 12m)
        {
            towerT = tt;
            matchedAny = true;
        }

        var cm = Col70ThickRegex.Match(text);
        if (cm.Success && TryParseDec(cm.Groups["t"].Value, out var ct) && ct is >= 2m and <= 12m)
        {
            col70T = ct;
            matchedAny = true;
        }

        var pMidM = PlateMidThickRegex.Match(text);
        var pIncM = PlateIncThickRegex.Match(text);
        var pKickM = PlateKickThickRegex.Match(text);
        if (pMidM.Success || pIncM.Success || pKickM.Success)
        {
            if (pMidM.Success && TryParseDec(pMidM.Groups["t"].Value, out var pmt) && pmt is >= 2m and <= 10m)
            {
                plateMidT = pmt;
                matchedAny = true;
            }
            if (pIncM.Success && TryParseDec(pIncM.Groups["t"].Value, out var pit) && pit is >= 2m and <= 10m)
            {
                plateIncT = pit;
                matchedAny = true;
            }
            if (pKickM.Success && TryParseDec(pKickM.Groups["t"].Value, out var pkt) && pkt is >= 2m and <= 8m)
            {
                plateKickT = pkt;
                matchedAny = true;
            }
            if (text.Contains("铝花纹", StringComparison.Ordinal) || text.Contains("铝板", StringComparison.Ordinal))
            {
                plateMatRatio = 0.34395;
            }
        }
        else
        {
            var pm = PlateThickRegex.Match(text);
            if (pm.Success && TryParseDec(pm.Groups["t"].Value, out var pt) && pt is >= 2m and <= 10m)
            {
                plateMidT = pt;
                plateIncT = pt;
                if (pm.Value.Contains("铝", StringComparison.Ordinal) || text.Contains("铝花纹", StringComparison.Ordinal) || text.Contains("铝板", StringComparison.Ordinal))
                {
                    plateMatRatio = 0.34395;
                }
                matchedAny = true;
            }
        }

        var pfm = PortalTfRegex.Match(text);
        if (pfm.Success && TryParseDec(pfm.Groups["t"].Value, out var ptf) && ptf is >= 4m and <= 14m)
        {
            portalTf = ptf;
            matchedAny = true;
        }

        var pwm = PortalTwRegex.Match(text);
        if (pwm.Success && TryParseDec(pwm.Groups["t"].Value, out var ptw) && ptw is >= 5m and <= 16m)
        {
            portalTw = ptw;
            matchedAny = true;
        }

        var gsm = GuardSectionRegex.Match(text);
        if (gsm.Success &&
            TryParseDec(gsm.Groups["b"].Value, out var gsb) &&
            TryParseDec(gsm.Groups["t"].Value, out var gst) &&
            gsb is >= 25m and <= 50m && gst is >= 2m and <= 6m)
        {
            guardrailB = gsb;
            guardrailT = gst;
            matchedAny = true;
        }
        else
        {
            var gom = GuardOuterRegex.Match(text);
            if (gom.Success && TryParseDec(gom.Groups["b"].Value, out var gob) && gob is >= 25m and <= 50m)
            {
                guardrailB = gob;
                matchedAny = true;
            }

            var gm = GuardThickRegex.Match(text);
            if (gm.Success && TryParseDec(gm.Groups["t"].Value, out var gt) && gt is >= 2m and <= 6m)
            {
                guardrailT = gt;
                matchedAny = true;
            }
        }

        var fm = FlangeThickRegex.Match(text);
        if (fm.Success && TryParseDec(fm.Groups["t"].Value, out var ft) && ft is >= 12m and <= 30m)
        {
            flangeT = ft;
            matchedAny = true;
        }

        var parsedLoad = ParseOptionalLiveLoadKg(text);
        if (parsedLoad.HasValue)
        {
            loadKg = parsedLoad.Value;
            matchedBoundaryOnly = true;
        }

        var wpm = WindPaRegex.Match(text);
        if (wpm.Success && double.TryParse(wpm.Groups["q"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsedWindPa) && parsedWindPa is >= 80.0 and <= 400.0)
        {
            windPa = parsedWindPa;
            matchedBoundaryOnly = true;
        }
        else
        {
            var wgm = WindGradeRegex.Match(text);
            if (wgm.Success)
            {
                windPa = wgm.Groups["g"].Value switch
                {
                    "7" => 195.0,
                    "8" => 280.0,
                    _ => 125.0
                };
                matchedBoundaryOnly = true;
            }
        }

        var plateMatCode = plateMatRatio < 0.6
            ? (baseState.IsAluminumDeck ? baseState.EffectivePlateMaterialCode : "5052-H32")
            : (baseState.IsAluminumDeck ? "Q355B" : baseState.EffectivePlateMaterialCode);
        target = new FiveDomainParameterTarget(
            upperB, upperH, upperT,
            lowerB, lowerH, lowerT,
            col70T, webT, towerT,
            plateMidT, plateIncT,
            plateMatRatio, loadKg,
            portalTf, portalTw, guardrailT, flangeT,
            baseState.TrussMaterialCode, baseState.PortalMaterialCode, baseState.GuardrailMaterialCode, plateMatCode,
            guardrailB, windPa, plateKickT, baseState.StandingLoadN);
        matchedExplicitGeometry = matchedAny;
        return matchedAny || matchedBoundaryOnly;
    }

    private static double? ParseOptionalLiveLoadKg(string text)
    {
        if (!text.Contains("载", StringComparison.Ordinal) && !text.Contains("吨", StringComparison.Ordinal) && !text.Contains("kg", StringComparison.OrdinalIgnoreCase))
        {
            return null;
        }

        var tm = LoadTonRegex.Matches(text);
        if (tm.Count > 0 && double.TryParse(tm[^1].Groups["v"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var tons) && tons is >= 0.5 and <= 10.0)
        {
            return Math.Round(tons * 1000.0, 0);
        }

        var km = LoadKgRegex.Matches(text);
        if (km.Count > 0 && double.TryParse(km[^1].Groups["v"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var kg) && kg is >= 500 and <= 10000)
        {
            return kg;
        }

        return null;
    }

    private static FiveDomainStateRecord BuildSyncedProjectState(DesignProjectRecord? project)
    {
        if (project is null)
        {
            return FiveDomainStateRecord.CreateBaseline();
        }

        var s = project.FiveDomainState?.Clone() ?? FiveDomainStateRecord.CreateBaseline();
        s.UpperB = project.UpperChord.WidthMm;
        s.UpperH = project.UpperChord.HeightMm;
        s.UpperT = project.UpperChord.ThicknessMm;
        s.LowerB = project.LowerChord.WidthMm;
        s.LowerH = project.LowerChord.HeightMm;
        s.LowerT = project.LowerChord.ThicknessMm;
        return s;
    }

    /// <summary>
    /// Single source of truth for LC7 29-plate SHELL181 standing check across ALL FIVE load-bearing walkway zones:
    /// 35# midspan deck, 17# inclined treads, 11# top deck, 18# mid transition deck, and 16# end tower inspection deck.
    /// Flags BOTH allowable-stress exceedances AND incomplete/missing zone outputs.
    /// </summary>
    public static ShellLc7ZoneAuditResult EvaluateShellLc7(
        int shellElementCount,
        double p35Mpa,
        double p17Mpa,
        double p11Mpa,
        double p18Mpa,
        double p16Mpa,
        double allowableMpa,
        double p35WrelMm = 0.0,
        double p17WrelMm = 0.0,
        bool requireShellModel = true)
    {
        var hasShell = shellElementCount > 0;
        var effAllow = allowableMpa > 1.0 ? allowableMpa : 239.9;
        var maxWrel = Math.Max(p35WrelMm, p17WrelMm);
        if (!hasShell)
        {
            if (requireShellModel)
            {
                return new ShellLc7ZoneAuditResult(
                    HasShellModel: true,
                    DataComplete: false,
                    Passed: false,
                    AllowableMpa: effAllow,
                    MaxStressMpa: 0.0,
                    MaxRelDeflMm: 0.0,
                    ControllingZoneName: "缺失(shell_elems)",
                    MissingZones:
                    [
                        "壳板单元数(shell_elems)",
                        "35#中跨主平台",
                        "17#斜坡折弯踏步",
                        "11#顶层折弯平台",
                        "18#中部折弯过渡",
                        "16#端部塔顶平台"
                    ],
                    ExceededZones: [],
                    VerdictSummary: "数据不完整（缺少 shell_elems 或壳单元数为 0，当前梁壳模板要求显式壳板及五区 LC7 完整）");
            }

            return new ShellLc7ZoneAuditResult(
                HasShellModel: false,
                DataComplete: false,
                Passed: true,
                AllowableMpa: effAllow,
                MaxStressMpa: 0.0,
                MaxRelDeflMm: 0.0,
                ControllingZoneName: "—",
                MissingZones: [],
                ExceededZones: [],
                VerdictSummary: "未启用显式壳板网格");
        }

        var zones = new (string Name, double Stress)[]
        {
            ("35#中跨主平台", p35Mpa),
            ("17#斜坡折弯踏步", p17Mpa),
            ("11#顶层折弯平台", p11Mpa),
            ("18#中部折弯过渡", p18Mpa),
            ("16#端部塔顶平台", p16Mpa)
        };

        var missing = zones.Where(z => double.IsNaN(z.Stress) || double.IsInfinity(z.Stress) || z.Stress <= 0.1).Select(z => z.Name).ToList();
        var validZones = zones.Where(z => !double.IsNaN(z.Stress) && !double.IsInfinity(z.Stress) && z.Stress > 0.1).ToList();
        var exceeded = validZones.Where(z => z.Stress > effAllow + 0.5).Select(z => $"{z.Name}({z.Stress:0.0}>{effAllow:0.0}MPa)").ToList();

        var governing = validZones.Count > 0
            ? validZones.OrderByDescending(z => z.Stress).First()
            : (Name: "无有效数据", Stress: 0.0);
        var dataComplete = missing.Count == 0;
        var passed = dataComplete && exceeded.Count == 0;

        string summary;
        if (exceeded.Count > 0 && !dataComplete)
        {
            summary = $"超限且数据不完整（超限：{string.Join("、", exceeded)}；缺失：{string.Join("、", missing)}）";
        }
        else if (exceeded.Count > 0)
        {
            summary = $"超限（控制区 {governing.Name} {governing.Stress:0.0} > {effAllow:0.0} MPa；超限分区：{string.Join("、", exceeded)}）";
        }
        else if (!dataComplete)
        {
            summary = $"数据不完整（缺失：{string.Join("、", missing)}；已提取峰值 {governing.Name} {governing.Stress:0.0} MPa）";
        }
        else
        {
            summary = $"五区全合格（控制区 {governing.Name} {governing.Stress:0.0} ≤ {effAllow:0.0} MPa，w_rel={maxWrel:0.00} mm）";
        }

        return new ShellLc7ZoneAuditResult(
            HasShellModel: true,
            DataComplete: dataComplete,
            Passed: passed,
            AllowableMpa: effAllow,
            MaxStressMpa: governing.Stress,
            MaxRelDeflMm: maxWrel,
            ControllingZoneName: governing.Name,
            MissingZones: missing,
            ExceededZones: exceeded,
            VerdictSummary: summary);
    }

    public static ShellLc7ZoneAuditResult EvaluateShellLc7(
        FiveDomainSimulationRecord record,
        double fallbackAllowableMpa = 239.9,
        bool requireShellModel = true)
    {
        var allow = record.ShellAllowableMpa > 1.0 ? record.ShellAllowableMpa : fallbackAllowableMpa;
        return EvaluateShellLc7(
            record.ShellElementCount,
            record.ShellLc7P35StressMpa,
            record.ShellLc7P17StressMpa,
            record.ShellLc7P11StressMpa,
            record.ShellLc7P18StressMpa,
            record.ShellLc7P16StressMpa,
            allow,
            record.ShellLc7P35WrelMm,
            record.ShellLc7P17WrelMm,
            requireShellModel);
    }

    public static ShellLc7ZoneAuditResult EvaluateShellLc7(
        FeaSampleRecord record,
        double fallbackAllowableMpa = 239.9,
        bool requireShellModel = true)
    {
        var allow = record.ShellAllowableMpa > 1.0 ? record.ShellAllowableMpa : fallbackAllowableMpa;
        return EvaluateShellLc7(
            record.ShellElementCount,
            record.ShellLc7P35StressMpa,
            record.ShellLc7P17StressMpa,
            record.ShellLc7P11StressMpa,
            record.ShellLc7P18StressMpa,
            record.ShellLc7P16StressMpa,
            allow,
            record.ShellLc7P35WrelMm,
            record.ShellLc7P17WrelMm,
            requireShellModel);
    }

    public static (bool Passed, string Verdict, List<string> Notes) EvaluateCompliance(
        FiveDomainParameterTarget t,
        CorrosionEnvironmentLevel corrosion,
        double lc1S, double lc1U, double lc2S, double lc2U, double lc4S, double lc5U,
        double portalS1 = 0.0, double portalS2 = 0.0, double portalS4 = 0.0,
        ShellLc7ZoneAuditResult? shellLc7Audit = null,
        WholeVehicleSafetyAuditResult? safetyAudit = null)
    {
        var notes = new List<string>();
        var hardFail = false;

        var trussMat = VehicleMaterialCatalogService.GetMaterial(t.TrussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(t.PortalMaterialCode, "Q355B");
        var plateMat = VehicleMaterialCatalogService.GetMaterial(t.EffectivePlateMaterialCode, t.PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var matVal = VehicleMaterialCatalogService.ValidateAndResolveLimits(
            t.TrussMaterialCode, t.PortalMaterialCode, t.GuardrailMaterialCode, t.EffectivePlateMaterialCode);

        if (!matVal.IsValid)
        {
            hardFail = true;
            foreach (var err in matVal.Errors)
            {
                notes.Add($"[不通过] 分域选材冲突：{err}");
            }
        }

        var allowA = trussMat.AllowableComboAMpa;
        var allowB = trussMat.AllowableComboBMpa;
        var allowC = trussMat.AllowableComboCMpa;
        var strengthRef = trussMat.IsAluminum
            ? $"GB 50429 / {trussMat.Code} 焊态 HAZ 折减"
            : $"GB/T 3811 表 22 {trussMat.Code}";

        if (lc1S <= allowA && lc2S <= allowB && lc4S <= allowC)
        {
            notes.Add($"强度校核通过：LC1 {lc1S:0.0} ≤ {allowA:0.0} MPa、LC2 {lc2S:0.0} ≤ {allowB:0.0} MPa、LC4 {lc4S:0.0} ≤ {allowC:0.0} MPa（{strengthRef}）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 强度超限（{trussMat.Code}）：LC1={lc1S:0.0}/{allowA:0.0} MPa，LC2={lc2S:0.0}/{allowB:0.0} MPa，LC4={lc4S:0.0}/{allowC:0.0} MPa。");
        }

        if (portalS2 > 0.1)
        {
            if (portalS1 <= portalMat.AllowableComboAMpa && portalS2 <= portalMat.AllowableComboBMpa && portalS4 <= portalMat.AllowableComboCMpa)
            {
                notes.Add($"上部 H150 门架耦合校核通过（{portalMat.Code}）：LC1 {portalS1:0.0} MPa、LC2（含风载）{portalS2:0.0} MPa、LC4 {portalS4:0.0} MPa（翼缘 {t.PortalTf:0.#} mm / 腹板 {t.PortalTw:0.#} mm，充裕安全）。");
            }
            else
            {
                hardFail = true;
                notes.Add($"[不通过] 上部 H150 门架应力超限（{portalMat.Code}）：LC1={portalS1:0.0}/{portalMat.AllowableComboAMpa:0.0} / LC2={portalS2:0.0}/{portalMat.AllowableComboBMpa:0.0} / LC4={portalS4:0.0}/{portalMat.AllowableComboCMpa:0.0} MPa。");
            }
        }

        var totalDeflLim = matVal.CantileverTotalDeflectionLimitMm;
        var liveDeflLim = matVal.CantileverLiveDeflectionLimitMm;
        var liveRuleTag = trussMat.IsAluminum ? "JT/T 1430 L'/250" : "JT/T 1430 L'/400";
        var totalRuleTag = trussMat.IsAluminum ? "JT/T 1430 铝桁架" : "GB/T 3811";
        if (lc1U <= totalDeflLim && lc2U <= totalDeflLim && lc5U <= liveDeflLim)
        {
            notes.Add($"刚度校核通过：满载总挠度 {lc1U:0.00} mm、偏载+风载 {lc2U:0.00} mm（≤ {totalDeflLim:0.00} mm，{totalRuleTag}），纯活载挠度 {lc5U:0.00} mm（≤ {liveDeflLim:0.00} mm，{liveRuleTag}）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 刚度超限（{trussMat.Code}）：LC1={lc1U:0.00} mm / LC2={lc2U:0.00} mm（限 {totalDeflLim:0.00} mm），LC5={lc5U:0.00} mm（限 {liveDeflLim:0.00} mm，{liveRuleTag}）。");
        }

        var minTubeWall = new[] { t.UpperT, t.LowerT, t.Col70T, t.WebT, t.TowerT }.Min();
        var requiredMinWall = corrosion switch
        {
            CorrosionEnvironmentLevel.Severe => trussMat.MinWallSevereMm,
            CorrosionEnvironmentLevel.Mild => trussMat.MinWallMildMm,
            _ => trussMat.MinWallModerateMm
        };
        if (minTubeWall >= requiredMinWall)
        {
            notes.Add($"腐蚀壁厚合规：全部闭口管最小壁厚 {minTubeWall:0.#} mm ≥ {requiredMinWall:0.#} mm（{(trussMat.IsAluminum ? "铝型材焊接下限" : "GB/T 3811 表 34")}）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 闭口管最小壁厚 {minTubeWall:0.#} mm 低于当前环境强制下限 {requiredMinWall:0.#} mm。");
        }

        var isAluminumPlate = plateMat.IsAluminum || t.PlateMatRatio < 0.6;
        var minPlateReq = isAluminumPlate ? Math.Max(5.0m, plateMat.MinWalkwayPlateMm) : plateMat.MinWalkwayPlateMm;
        var plateAnalytics = WalkwayPlateMechanicsService.Evaluate(t);
        var standingKn = (t.StandingLoadN > 100.0 ? t.StandingLoadN : 3500.0) / 1000.0;
        if (shellLc7Audit is { HasShellModel: true })
        {
            if (shellLc7Audit.Passed)
            {
                var comfortNote = shellLc7Audit.MaxRelDeflMm > WalkwayPlateMechanicsService.ComfortDeflectionLimitMm
                    ? $"（提醒：局部相对挠度 {shellLc7Audit.MaxRelDeflMm:0.00} mm > 10.0 mm 脚感偏软，建议加厚至 ≥{plateAnalytics.RecommendedComfortMidMm:0.#} mm）"
                    : "（五区强度与脚感舒适度均优良）";
                notes.Add($"走道壳板 LC7 {standingKn:0.#} kN 实算通过（29 块显式 SHELL181，{plateMat.Code} 许用 {shellLc7Audit.AllowableMpa:0.0} MPa）：{shellLc7Audit.VerdictSummary}{comfortNote}。");
            }
            else if (!shellLc7Audit.DataComplete && shellLc7Audit.ExceededZones.Count == 0)
            {
                hardFail = true;
                notes.Add($"[不通过] 走道壳板 LC7 {standingKn:0.#} kN 五大承人板分区数据不完整（缺失：{string.Join("、", shellLc7Audit.MissingZones)}），禁止按部分分区放行。");
            }
            else
            {
                hardFail = true;
                notes.Add($"[不通过] 走道壳板 LC7 {standingKn:0.#} kN 局部踩踏应力超限（{plateMat.Code} 许用 {shellLc7Audit.AllowableMpa:0.0} MPa）：{shellLc7Audit.VerdictSummary}；建议按本牌号增厚至 ≥{plateAnalytics.MinStrengthSafeMidMm:0.#} mm。");
            }
        }
        else if (!isAluminumPlate && Math.Min(t.PlateMidT, t.PlateIncT) < minPlateReq)
        {
            hardFail = true;
            notes.Add($"[不通过] {plateMat.Code} 钢走道板厚度 {Math.Min(t.PlateMidT, t.PlateIncT):0.#} mm < {minPlateReq:0.#} mm，未通过 JT/T 1430 {standingKn:0.#} kN 局部踩踏弯曲校核。");
        }
        else if (isAluminumPlate && Math.Min(t.PlateMidT, t.PlateIncT) < minPlateReq)
        {
            hardFail = true;
            notes.Add($"[不通过] {plateMat.Code} 铝花纹走道板厚度 {Math.Min(t.PlateMidT, t.PlateIncT):0.#} mm < {minPlateReq:0.#} mm，局部踩踏刚度不足。");
        }
        else
        {
            var softWarn = !plateAnalytics.PassedStrength
                ? $"（提示：{plateMat.Code} 许用 {plateMat.AllowableComboAMpa:0.0} MPa，按 {standingKn:0.#} kN 壳板实算标定预估需 ≥{plateAnalytics.MinStrengthSafeMidMm:0.#} mm，请以真实 LC7 实算为准）"
                : string.Empty;
            notes.Add(isAluminumPlate
                ? $"走道板局部踩踏合规：{Math.Min(t.PlateMidT, t.PlateIncT):0.#} mm {plateMat.Code} 铝花纹板（≥ {minPlateReq:0.#} mm）；{(matVal.RequiresGalvanicIsolation ? "钢/铝接触面须全覆盖防电偶绝缘垫片。" : "同铝系匹配良好。")}{softWarn}"
                : $"走道板局部踩踏合规：{plateMat.Code} 钢花纹板 t ≥ {minPlateReq:0.#} mm（{standingKn:0.#} kN 局部应力满足 JT/T 1430）。{softWarn}");
        }

        if (safetyAudit is not null)
        {
            if (safetyAudit.OverallHardPassed)
            {
                notes.Add($"整机抗倾覆、防抬轮与压杆稳定前置校核通过：{safetyAudit.CompactSummary}。");
            }
            else
            {
                hardFail = true;
                foreach (var v in safetyAudit.HardViolations)
                {
                    notes.Add($"[不通过] {v}");
                }
            }

            foreach (var adv in safetyAudit.Advisories)
            {
                notes.Add($"[工程提醒] {adv}");
            }
        }

        // Channel clear width check for upper chord outer expansion
        var redTubeLen = 1280m + (70m - t.UpperB);
        var clearWidth = redTubeLen - 10m;
        if (clearWidth >= 800m)
        {
            notes.Add($"通道净宽与红管联动合规：上弦外宽 {t.UpperB:0.#} mm → 联动红管 {redTubeLen:0.#} mm，通道净宽约 {clearWidth:0.#} mm（≫ 800 mm，JT/T 1430 表 2）。");
        }
        else
        {
            hardFail = true;
            notes.Add($"[不通过] 上弦过宽导致通道净宽 {clearWidth:0.#} mm < 800 mm（JT/T 1430 表 2）。");
        }

        return (!hardFail, hardFail ? "未通过全部工程合规红线（见下方明细）" : "全部通过（强度 / 刚度 / 防风 / 腐蚀壁厚 / 壳板LC7踩踏 / 抗倾覆与压杆稳定 / 通道净宽）", notes);
    }

    private static FiveDomainVerificationReport CreateFailedReport(
        FiveDomainVerificationRequest request,
        long elapsedMs,
        string errorMessage) => new(
        Succeeded: false,
        CaseLabel: request.CaseLabel,
        SchemeLabel: request.SchemeLabel,
        ScenarioTag: request.ScenarioTag,
        TargetParameters: request.TargetParameters,
        CorrosionLevel: request.CorrosionLevel,
        ElapsedMs: elapsedMs,
        MassTotalKg: 0, DeltaMassKg: 0, DeltaMassPct: 0, MassSteelKg: 0, MassPlateKg: 0,
        Lc1StressMpa: 0, Lc1EtaPct: 0, Lc1DeflectionMm: 0,
        Lc2StressMpa: 0, Lc2EtaPct: 0, Lc2DeflectionMm: 0, Lc2WindSwayMm: 0,
        Lc3StressMpa: 0, Lc3DeflectionMm: 0,
        Lc4StressMpa: 0, Lc4EtaPct: 0, Lc4DeflectionMm: 0,
        Lc5LiveDeflectionMm: 0,
        Lc1G1StressMpa: 0, Lc1G2StressMpa: 0, Lc1G2CStressMpa: 0, Lc1G3StressMpa: 0, Lc1G4StressMpa: 0,
        Lc2G1StressMpa: 0, Lc2G2StressMpa: 0, Lc2G2CStressMpa: 0, Lc2G3StressMpa: 0, Lc2G4StressMpa: 0,
        CompliancePassed: false,
        ComplianceVerdict: "求解失败",
        ComplianceNotes: [],
        ErrorMessage: errorMessage);

    private static string SanitizeCaseSlug(string tag)
    {
        var cleaned = Regex.Replace(tag.ToLowerInvariant(), @"[^a-z0-9_]", "_");
        return cleaned.Length > 26 ? cleaned[..26] : cleaned;
    }

    private static bool TryParseDec(string s, out decimal v) =>
        decimal.TryParse(s, NumberStyles.Float, CultureInfo.InvariantCulture, out v);

    private static bool OverlapsAny(string candidate, IReadOnlyList<string> protectedPaths)
    {
        var norm = Path.TrimEndingDirectorySeparator(Path.GetFullPath(candidate));
        foreach (var p in protectedPaths)
        {
            if (string.Equals(norm, p, StringComparison.OrdinalIgnoreCase) ||
                norm.StartsWith(p + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) ||
                p.StartsWith(norm + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }

        return false;
    }
}
