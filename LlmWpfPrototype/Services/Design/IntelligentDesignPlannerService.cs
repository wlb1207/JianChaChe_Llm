using System.Globalization;
using System.Text;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Database;

namespace LlmWpfPrototype.Services.Design;

public enum DesignDemandPerspective
{
    None = 0,
    Lightweighting = 1,
    StiffnessAndWind = 2,
    StrengthAndLoadUpgrade = 3,
    CorrosionCompliance = 4,
    MaterialSynergy = 5,
    FailureOrRedundancyDiagnosis = 6
}

public enum CorrosionEnvironmentLevel
{
    Mild = 0,
    Moderate = 1,
    Severe = 2
}

/// <summary>
/// Concrete numeric parameter target for both Module B (ANSYS 18.0 ApdlBatchRunner)
/// and Module C (SolidWorks Full-Vehicle 8-Domain / 74-Part Parametric Transactional Actuator).
/// </summary>
public sealed record FiveDomainParameterTarget(
    decimal UpperB,
    decimal UpperH,
    decimal UpperT,
    decimal LowerB,
    decimal LowerH,
    decimal LowerT,
    decimal Col70T,
    decimal WebT,
    decimal TowerT,
    decimal PlateMidT,
    decimal PlateIncT,
    double PlateMatRatio = 1.0,
    double RatedLiveLoadKg = 1600.0,
    decimal PortalTf = 7.0m,
    decimal PortalTw = 10.0m,
    decimal GuardrailT = 3.0m,
    decimal FlangeT = 20.0m,
    string TrussMaterialCode = "Q355B",
    string PortalMaterialCode = "Q355B",
    string GuardrailMaterialCode = "Q355B",
    string PlateMaterialCode = "",
    decimal GuardrailB = 30.0m,
    double WindPressurePa = 125.0,
    decimal PlateKickT = 0.0m,
    double StandingLoadN = 3500.0)
{
    public string EffectivePlateMaterialCode =>
        !string.IsNullOrWhiteSpace(PlateMaterialCode)
            ? PlateMaterialCode
            : (PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");

    public decimal EffectivePlateKickT => PlateKickT > 0.1m ? PlateKickT : PlateIncT;

    public IReadOnlyDictionary<string, double> ToApdlNumericBindings(
        bool includeModal = false,
        bool renderContours = false,
        bool modalPrestressed = true,
        bool includeFatigue = true,
        string fatigueWorkClass = "E4",
        bool? renderShellContours = null)
    {
        var trussMat = VehicleMaterialCatalogService.GetMaterial(TrussMaterialCode, "Q355B");
        var portalMat = VehicleMaterialCatalogService.GetMaterial(PortalMaterialCode, "Q355B");
        var guardMat = VehicleMaterialCatalogService.GetMaterial(
            string.IsNullOrWhiteSpace(GuardrailMaterialCode) ? trussMat.Code : GuardrailMaterialCode,
            trussMat.Code);
        var plateMat = VehicleMaterialCatalogService.GetMaterial(EffectivePlateMaterialCode, PlateMatRatio < 0.6 ? "5052-H32" : "Q355B");
        var effectivePlateRatio = !string.IsNullOrWhiteSpace(PlateMaterialCode)
            ? plateMat.DensityRatioVsSteel
            : PlateMatRatio;
        var effectiveGuardB = Math.Clamp((double)GuardrailB, 30.0, 40.0);
        var effectiveWindPa = Math.Clamp(WindPressurePa <= 0.0 ? 125.0 : WindPressurePa, 80.0, 400.0);
        var effectiveStandN = Math.Clamp(StandingLoadN <= 100.0 ? 3500.0 : StandingLoadN, 1500.0, 8000.0);
        var emitShellPng = renderContours && (renderShellContours ?? true);

        return new Dictionary<string, double>(StringComparer.OrdinalIgnoreCase)
        {
            ["UPPER_B"] = (double)UpperB,
            ["UPPER_H"] = (double)UpperH,
            ["UPPER_T"] = (double)UpperT,
            ["LOWER_B"] = (double)LowerB,
            ["LOWER_H"] = (double)LowerH,
            ["LOWER_T"] = (double)LowerT,
            ["COL70_T"] = (double)Col70T,
            ["WEB_T"] = (double)WebT,
            ["TOWER_T"] = (double)TowerT,
            ["T_PLATE_MID"] = (double)PlateMidT,
            ["T_PLATE_INC"] = (double)PlateIncT,
            ["T_PLATE_KICK"] = (double)EffectivePlateKickT,
            ["PLATE_MAT_RATIO"] = effectivePlateRatio,
            ["LIVE_MID_N"] = Math.Round(RatedLiveLoadKg * 0.5 * 9.80665, 2),
            ["LIVE_END_N"] = Math.Round(RatedLiveLoadKg * 0.25 * 9.80665, 2),
            ["WIND_Q_PA"] = effectiveWindPa,
            ["PORTAL_TF"] = (double)PortalTf,
            ["PORTAL_TW"] = (double)PortalTw,
            ["GUARD_B"] = effectiveGuardB,
            ["GUARD_T"] = (double)GuardrailT,
            ["FLANGE_T"] = (double)FlangeT,
            ["TRUSS_E"] = trussMat.ElasticModulusMpa,
            ["TRUSS_NU"] = trussMat.PoissonRatio,
            ["TRUSS_RHO"] = trussMat.DensityTonnePerMm3,
            ["GUARD_E"] = guardMat.ElasticModulusMpa,
            ["GUARD_NU"] = guardMat.PoissonRatio,
            ["GUARD_RHO"] = guardMat.DensityTonnePerMm3,
            ["PORTAL_RHO"] = portalMat.DensityTonnePerMm3,
            ["DO_MODAL"] = includeModal ? 1.0 : 0.0,
            ["MODAL_PRESTRESS"] = modalPrestressed ? 1.0 : 0.0,
            ["DO_FATIGUE"] = includeFatigue ? 1.0 : 0.0,
            ["DO_PNG"] = renderContours ? 1.0 : 0.0,
            ["DO_SHELL_PNG"] = emitShellPng ? 1.0 : 0.0,
            ["FAT_WORK_CLASS"] = Simulation.FatigueAndModalEvaluationService.WorkClassToIndex(fatigueWorkClass),
            ["FAT_SIGMA_B"] = Simulation.FatigueAndModalEvaluationService.ResolveSteelFatigueSigmaBMpa(trussMat),
            ["PORTAL_SIGMA_B"] = Simulation.FatigueAndModalEvaluationService.ResolveSteelFatigueSigmaBMpa(portalMat),
            ["F_STAND_N"] = effectiveStandN,
            ["DK_EX_OVR"] = plateMat.ElasticModulusMpa,
            ["DK_NU_OVR"] = plateMat.PoissonRatio,
            ["DK_ALLOW_OVR"] = plateMat.AllowableComboAMpa
        };
    }
}

public sealed record ParsedEngineeringDemand(
    bool IsDemandDrivenDesignIntent,
    DesignDemandPerspective PrimaryPerspective,
    IReadOnlyList<DesignDemandPerspective> ActivePerspectives,
    CorrosionEnvironmentLevel CorrosionLevel,
    bool CorrosionExplicitlySpecified,
    double TargetRatedLiveLoadKg,
    bool PreferNoWeightIncrease,
    bool PreferNoStiffnessLoss,
    bool PreferZeroInterferenceOnly,
    bool MentionsPortalHBeam,
    bool ProbesThinSteelWalkwayPlate,
    decimal? ProbedPlateThicknessMm,
    bool ProbesThinClosedTubeWall,
    decimal? ProbedTubeWallMm,
    bool ProbesWebOrTowerOuterChange,
    bool ProbesGuardrailOuterChange = false);

public sealed record FiveDomainDesignOption(
    string OptionCode,
    string ScenarioTag,
    string Title,
    string SpecSummary,
    FiveDomainParameterTarget TargetParameters,
    string CadTierBadge,
    bool IsFullyAutoCadExecutable,
    bool RequiresMaterialChangeNote,
    double MassTotalKg,
    double DeltaMassKg,
    double DeltaMassPct,
    double Lc1StressMpa,
    double Lc1EtaPct,
    double Lc1DeflectionMm,
    double Lc2StressMpa,
    double Lc2EtaPct,
    double Lc2DeflectionMm,
    double Lc2WindSwayMm,
    double Lc4StaticStressMpa,
    double Lc4EtaPct,
    string RationaleSummary);

public sealed record CounterfactualExclusionItem(
    string RejectedAlternative,
    string QuantitativeEvidence,
    string EngineeringReason);

public sealed record GuardrailAlertItem(
    string Code,
    string Severity,
    string Title,
    string Detail);

public sealed record IntelligentDesignPlanResult(
    ParsedEngineeringDemand Demand,
    IReadOnlyList<DomainHealthCalibrationItem> DomainHealthProfile,
    IReadOnlyList<FiveDomainDesignOption> RecommendedOptions,
    CalibratedScenarioItem? TraditionalV2Comparison,
    IReadOnlyList<CounterfactualExclusionItem> CounterfactualExclusions,
    IReadOnlyList<GuardrailAlertItem> GuardrailAlerts,
    FiveDomainCalibrationProfile Calibration,
    IReadOnlyList<CbrCaseMatch>? SimilarHistoricalCases = null)
{
    /// <summary>
    /// Formats a deterministic, privacy-safe (zero drive paths), disclosure-safe (zero [E#] tags)
    /// neuro-symbolic decision brief for injection into the unified design advisor LLM prompt.
    /// </summary>
    public string ToPromptBlock()
    {
        var sb = new StringBuilder();
        var b = Calibration.Baseline;
        var m = Calibration.MassCalibration;

        sb.AppendLine("【阶段2.5实算校准的整车8域需求驱动智能设计推理简报（全部数据来自本地ANSYS 18.0 BC3 实算与SolidWorks 714实例总装零干涉实测，覆盖88.66%整车Q355B钢材/71个独立零件/435个装配实例）】");
        sb.AppendLine("【强制呈现规范（让用户清晰感受到透明的工程智能推理，绝不跳步、绝不先抛未知代号、不堆砌晦涩内部术语）】：");
        sb.AppendLine("  1) 严禁一上来直接说“方案B最划算”等未解释代号！必须严格按以下 4 个小节使用 Markdown 标题、列表与横向对比表格组织回复：");
        sb.AppendLine("     - `### 一、需求拆解与工程约束`：把用户口语翻译为量化目标权重 + 强度/刚度/腐蚀壁厚/走道踩踏/总装零干涉硬约束；");
        sb.AppendLine("     - `### 二、整车结构受力诊断与优化机理`：结合下方各结构部位健康画像，用 2~3 条精准洞察讲清“主桁架弦杆、腹杆、端部塔架与爬梯、上部固定/活动门架、走道板、安全护栏及拼接法兰的受力瓶颈与高杠杆冗余区在哪、为什么优先动这些部位”；");
        sb.AppendLine("     - `### 三、为您生成的 3 套整车梯度方案横向对比`：必须先用 Markdown 表格并列展示全部 3 套候选方案（统一按 `方案1` / `方案2` / `方案3` 顺序命名，并在最优项标出 `★ 首选推荐`），每行必须包含：方案定位、核心改动部位（含上部H150门架/法兰/护栏协同说明）、总重/减重、满载应力/挠度、偏载+6级风挠度/侧摆、核心取舍；表格后再用 1~2 句话说明推荐理由；");
        sb.AppendLine("     - `### 四、为什么不采用常见误区（反事实排除）与下一步`：根据本轮约束与参数解释方案取舍，未进行实算时只说明预检结果，并告知用户可直接点击回复下方的快捷按钮一键执行本机 ANSYS 实算复核或预演三维联动改模，或直接说出新的权重偏好。");
        sb.AppendLine("  2) 回复中的所有方案编号请统一称呼为 `方案1`、`方案2`、`方案3`（不要混用未交代过的“方案A/方案B”内部代号），数值严格引用下方实算数据，严禁编造新数值；下方实算方案为物理参考锚点（Reference Anchors），若用户提出了非标定制活载或特殊组合权重（如 2.0 吨 / 2.2 吨等），请充分结合 8 域力学机理给出针对性定制推理，并提示用户可一键启动「大模型 ReAct 自主多轮实算寻优」让大模型直接定制参数并闭环调用 ANSYS 18.0 求解验证。");
        sb.AppendLine($"- 已识别用户工程需求视角：主视角={FormatPerspective(Demand.PrimaryPerspective)}" +
                      (Demand.ActivePerspectives.Count > 1
                          ? $"；兼顾视角={string.Join("、", Demand.ActivePerspectives.Skip(1).Select(FormatPerspective))}"
                          : string.Empty) +
                      $"；腐蚀环境约束={FormatCorrosion(Demand.CorrosionLevel)}" +
                      (Demand.CorrosionExplicitlySpecified ? "（用户指定）" : "（室外桥梁常态默认，GB/T 3811 闭口管壁厚≥4.0 mm）") +
                      $"；目标额定活载={Demand.TargetRatedLiveLoadKg:0} kg" +
                      (Demand.PreferNoWeightIncrease ? "；偏好不增重/净减重" : string.Empty) +
                      (Demand.PreferNoStiffnessLoss ? "；重点偏好不牺牲悬臂刚度" : string.Empty) +
                      "。");

        sb.AppendLine($"- 母型校准参考（仅用于比较，不能表述为当前项目已实算）：本车5域基准健康画像（ANSYS 18.0 BC3简支滚动约束，ESIZE=150mm 误差<0.12%，一阶模态 {Calibration.ModalFrequenciesHz.F1:0.000} Hz，悬挂总重 {b.MassTotalKg:0.0} kg，较SW标定误差 {m.CalibrationDeltaPct:+0.00;-0.00}%；基准 LC1={b.Lc1StressMpa:0.00} MPa/{b.Lc1DeflectionMm:0.00} mm，LC2偏载+6级风={b.Lc2StressMpa:0.00} MPa/{b.Lc2DeflectionMm:0.00} mm/侧摆 {b.Lc2WindSwayMm:0.00} mm，LC5纯活载挠度={b.Lc5LiveDeflectionMm:0.00} mm << L'/400={b.CantileverLiveDeflectionLimitJtt1430Mm:0.00} mm）：");
        foreach (var d in DomainHealthProfile)
        {
            if (string.Equals(d.DomainId, "G6_PLATE", StringComparison.OrdinalIgnoreCase))
            {
                sb.AppendLine($"  * {d.DomainId} {d.Name}（{d.BaselineSpec}）：{d.ApdlMassKg:0.0} kg（占 {d.MassSharePct:0.0}%），走道铺板，局部踩踏单独校核。");
            }
            else
            {
                sb.AppendLine($"  * {d.DomainId} {d.Name}（{d.BaselineSpec}）：{d.ApdlMassKg:0.0} kg（占 {d.MassSharePct:0.0}%），LC1={d.Lc1StressMpa:0.0} MPa（η={d.EtaLc1Pct:0.0}%），LC2={d.Lc2StressMpa:0.0} MPa（η={d.EtaLc2Pct:0.0}%），最大长细比 λ={d.MaxSlenderness:0.0}（截面 {d.SectionClass}），CAD模式={d.CadMode}。");
            }
        }

        if (GuardrailAlerts.Count > 0)
        {
            sb.AppendLine("- 【确定性规范与干涉拦截/红线预警（回答时必须首屏向用户明确指出）】");
            foreach (var alert in GuardrailAlerts)
            {
                sb.AppendLine($"  * [{alert.Severity}] {alert.Title}：{alert.Detail}");
            }
        }

        if (RecommendedOptions.Count > 0)
        {
            sb.AppendLine("- 【按需求自动生成的 Pareto 排序候选方案（请在第三节全部列出横向对比表格，统一使用 方案1 / 方案2 / 方案3 编号）】");
            foreach (var opt in RecommendedOptions)
            {
                var dmSign = opt.DeltaMassKg >= 0 ? "+" : string.Empty;
                sb.AppendLine(
                    $"  * 【{opt.OptionCode}】{StripLegacyLetterPrefix(opt.Title)}（{opt.CadTierBadge}）" +
                    $"\n    - 5域规格：{opt.SpecSummary}" +
                    $"\n    - 方案校准参考：总重 {opt.MassTotalKg:0.0} kg（{dmSign}{opt.DeltaMassKg:0.0} kg / {dmSign}{opt.DeltaMassPct:0.00}%）；LC1满载 {opt.Lc1StressMpa:0.0} MPa（η={opt.Lc1EtaPct:0.0}%）/ 悬臂挠度 {opt.Lc1DeflectionMm:0.00} mm；LC2偏载+6级风 {opt.Lc2StressMpa:0.0} MPa（η={opt.Lc2EtaPct:0.0}%）/ 挠度 {opt.Lc2DeflectionMm:0.00} mm / 侧摆 {opt.Lc2WindSwayMm:0.00} mm；LC4 1.5倍静载 {opt.Lc4StaticStressMpa:0.0} MPa（η={opt.Lc4EtaPct:0.0}%）。" +
                    $"\n    - 推荐依据：{opt.RationaleSummary}");
            }
        }

        if (CounterfactualExclusions.Count > 0)
        {
            sb.AppendLine("- 【定量反事实排除解释（在第四节用精炼条目向用户讲清“为什么不改其他部位/不采用常见误区”）】");
            foreach (var cf in CounterfactualExclusions)
            {
                sb.AppendLine($"  * 排除项「{cf.RejectedAlternative}」：参数依据={cf.QuantitativeEvidence}；工程机理={cf.EngineeringReason}");
            }
        }

        sb.AppendLine("- 【整车上部结构与双跨零件联动扩展实测】：");
        sb.AppendLine("  * 上部固定/活动门架 H150（498.8 kg，含 3 种共用 H150 型钢 + 24 件内焊腹板加劲肋 + 8 件角部筋板）：锁定 150×150 外廓（保桥面轮轨距），翼缘/腹板壁厚在 tf∈[5.5, 8.5] mm、tw∈[7.0, 10.0] mm 内自动联动修切加劲肋（宽=(150-tw)/2-0.5、高=150-2*tf-0.5）实现 0 报错 0 新增干涉（减薄至 tf=6/tw=8 额外再省 76.8 kg，重型提载/强腐蚀可升至 tf=8/tw=10 强化门架抗弯）；");
        sb.AppendLine("  * 全车安全护栏 30×30 方管（4 件/12 实例/198.9 kg，实测原厂模型壁厚均为 3.0 mm，即使文件名标注 5 mm）：外廓锁定 30×30（改 35×35 会撞穿立柱引发 +76 处干涉），壁厚可在 2.5~4.5 mm 零干涉调节（沿海强腐蚀建议从 3 mm 补强至 4 mm，+56.5 kg）；");
        sb.AppendLine("  * 桁架分段对接法兰板（3 件/24 实例/150.3 kg，基线 20 mm）：可在 16~24 mm 零干涉调节（减至 16 mm 省 31.1 kg，2.4 吨提载可加厚至 22 mm）；29 号法兰板因背部定位凸台贴紧筋板已安全隔离排除。");
        if (SimilarHistoricalCases is { Count: > 0 })
        {
            var strongHits = SimilarHistoricalCases.Where(m => m.SimilarityPct >= 55.0).Take(2).ToArray();
            if (strongHits.Length > 0)
            {
                sb.AppendLine("- 【本地工程经验库 · 相似历史实算案例参考（CBR 特征向量检索）】：");
                foreach (var hit in strongHits)
                {
                    var s = hit.Sample;
                    sb.AppendLine($"  * [相似度 {hit.SimilarityPct:0.0}% · {hit.MatchRationale}] {s.SchemeLabel}：{s.CompactSpecLine} | 实算总重 {s.MassTotalKg:0.0} kg，LC2 {s.Lc2StressMpa:0.0} MPa / {s.Lc2DeflectionMm:0.00} mm。");
                }
            }
        }

        sb.AppendLine("- 【模型边界透明声明】：上述基准曲线来自悬挂桁架本体 4 铰支点以下 ANSYS 18.0 BC3 实算，同时本机 ANSYS 模板已支持实时耦合上部 H150 门架支反力校核与 30×30 护栏三维壁厚求解（不含 3D 焊趾局部应力集中 SCF≈1.5~2.0）。所有候选方案均尚未修改三维模型。");

        return sb.ToString().TrimEnd();
    }

    public IReadOnlyList<ChatSuggestedAction> BuildSuggestedActions(bool isModelOpened)
    {
        var actions = new List<ChatSuggestedAction>();
        var executableOptions = RecommendedOptions
            .Select((opt, idx) => (Opt: opt, Num: idx + 1))
            .Where(x => x.Opt.IsFullyAutoCadExecutable)
            .Take(2)
            .ToArray();

        foreach (var (opt, num) in executableOptions)
        {
            var shortName = BuildShortOptionLabel(opt.ScenarioTag);
            actions.Add(new ChatSuggestedAction(
                Label: $"🔬 本机 ANSYS 实算：方案{num}（{shortName}）",
                Prompt: $"帮我用本地 ANSYS 实算复核方案{num}",
                Kind: "Sim"));
        }

        if (executableOptions.Length > 0)
        {
            var primary = executableOptions[0];
            var shortName = BuildShortOptionLabel(primary.Opt.ScenarioTag);
            actions.Add(new ChatSuggestedAction(
                Label: isModelOpened
                    ? $"🔧 按方案{primary.Num}（{shortName}）预演联动改模"
                    : $"🔧 预演方案{primary.Num}（{shortName}）改模清单",
                Prompt: $"按方案{primary.Num}同步修改 SolidWorks 模型",
                Kind: "Cad"));
        }

        if (executableOptions.Length > 1)
        {
            var second = executableOptions[1];
            var shortName = BuildShortOptionLabel(second.Opt.ScenarioTag);
            actions.Add(new ChatSuggestedAction(
                Label: $"🔧 改选方案{second.Num}（{shortName}）预演改模",
                Prompt: $"按方案{second.Num}同步修改 SolidWorks 模型",
                Kind: "Cad"));
        }

        actions.Add(new ChatSuggestedAction(
            Label: "🤖 让大模型自主多轮实算寻优（最多3轮）",
            Prompt: $"请针对「{FormatPerspective(Demand.PrimaryPerspective)}，额定活载 {Demand.TargetRatedLiveLoadKg:0} kg」让大模型自主多轮实算寻优（最多3轮）",
            Kind: "Sim"));

        // Add one contrasting engineering perspective chip so user feels live multi-perspective exploration!
        var exploreAction = Demand.PrimaryPerspective switch
        {
            DesignDemandPerspective.StiffnessAndWind => new ChatSuggestedAction(
                "📐 换个视角：提载到 2.4 吨怎么改？",
                "现在想把额定载重从 1.6 吨提到 2.4 吨，同时沿海风大不想让它太晃，结构怎么配合调整比较合理？",
                "Explore"),
            DesignDemandPerspective.StrengthAndLoadUpgrade => new ChatSuggestedAction(
                "📐 换个视角：常规载重下极限轻量化",
                "我想给这台检查车做轻量化减重，但中腐蚀环境下不能影响安全，悬臂刚度也尽量别变差，该怎么改最划算？",
                "Explore"),
            _ => new ChatSuggestedAction(
                "📐 换个视角：提升抗风刚度且不增重",
                "悬臂端感觉有点软，沿海大风侧摆大，怎么把刚度和抗风提上来，最好别增重？",
                "Explore")
        };
        actions.Add(exploreAction);

        return actions;
    }

    private static string StripLegacyLetterPrefix(string title) =>
        Regex.Replace(title ?? string.Empty, @"^方案[A-F](?:（[^）]*）)?[:：]\s*", string.Empty, RegexOptions.CultureInvariant);

    private static string BuildShortOptionLabel(string scenarioTag) => scenarioTag.ToUpperInvariant() switch
    {
        "S02_OURS_TIP_G4T4_P35" => "保守·越轻越刚",
        "S03_OURS_MOD_LW_T4_P35" => "均衡·纯钢减重",
        "S04_OURS_MOD_LW_AL5MM" => "进阶·跨材铝板",
        "S05_OURS_STIFF_LIGHT" => "抗风增刚·净减重",
        "S07_OURS_LOAD_2400KG_OPT" => "2.4吨提载协同",
        "S08_OURS_SEVERE_CORR_T6" => "强腐蚀6mm合规",
        "SURROGATE_CUSTOM_LIGHT" => "定制·轻量化首选",
        "SURROGATE_CUSTOM_BALANCED" => "定制·均衡优选",
        "SURROGATE_CUSTOM_STIFF" => "定制·高刚度储备",
        _ => "8域定制方案"
    };

    private static string FormatPerspective(DesignDemandPerspective perspective) => perspective switch
    {
        DesignDemandPerspective.Lightweighting => "轻量化/降本减重",
        DesignDemandPerspective.StiffnessAndWind => "刚度增强/抗风减摆",
        DesignDemandPerspective.StrengthAndLoadUpgrade => "强度提升/载重升级",
        DesignDemandPerspective.CorrosionCompliance => "腐蚀环境壁厚合规",
        DesignDemandPerspective.MaterialSynergy => "走道板跨材减重/局部抗弯",
        DesignDemandPerspective.FailureOrRedundancyDiagnosis => "整车5域受力体检与冗余诊断",
        _ => "综合工程咨询"
    };

    private static string FormatCorrosion(CorrosionEnvironmentLevel level) => level switch
    {
        CorrosionEnvironmentLevel.Mild => "轻腐蚀（微弱，闭口管≥2.5 mm，薄板焊接<4 mm需防烧穿）",
        CorrosionEnvironmentLevel.Severe => "强腐蚀/沿海高湿（闭口管强制≥6.0 mm）",
        _ => "中腐蚀/室外桥梁常态（闭口管强制≥4.0 mm）"
    };
}

/// <summary>
/// Stage 3 Module A: Multi-Perspective Demand-Driven 5-Domain Neuro-Symbolic Design Brain.
/// Translates high-level engineering goals (strength, stiffness, lightweighting, load upgrade,
/// corrosion environment, material synergy, redundancy diagnosis) — WITHOUT requiring the user
/// to know internal CAD part names or exact millimeters — into ANSYS-calibrated 5-domain Pareto
/// design options, deterministic multi-code guardrails, and quantitative counterfactual exclusions.
/// </summary>
[LlmWpfPrototype.Services.Chat.SystemCapability(
    "整车智能方案推演",
    "方案设计",
    "针对轻量化减重、提刚抗风、载重升级（如 1.6→2.4 吨）、沿海防腐蚀或分部位换材等需求，自动开展受力诊断，生成 3 套梯度整车方案横向对比，并拦截超限与干涉风险。",
    Order = 10)]
public static class IntelligentDesignPlannerService
{
    private static readonly Regex LiveLoadTonRegex = new(
        @"(?<v>\d+(?:\.\d+)?)\s*(?:t|吨)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex LiveLoadKgRegex = new(
        @"(?<v>\d{4})\s*(?:kg|公斤|千克)",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private const string PlateNoun = @"(?:钢|铝(?:合金)?)?(?:走道(?:花纹)?板|花纹板|踏板|铺板|钢板|铝(?:合金)?板)";
    private static readonly Regex PlateThicknessProbeRegex = new(
        PlateNoun + @"[^\d，。；,;\r\n载荷力宽长跨弦杆]{0,12}(?<t>\d+(?:\.\d+)?)\s*(?:mm|毫米|(?=$|[，。；,;?!？！厚]))\s*(?:厚的?)?(?:钢板|铝(?:合金)?板)?" +
        @"|(?<![\d.])(?<t>\d+(?:\.\d+)?)\s*(?:mm|毫米)\s*(?:厚的?|的)?\s*" + PlateNoun,
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    internal static bool ExcludesProposal(string input, int position) =>
        Regex.IsMatch(input[..position], @"(?:不要|不采用|不用|不选|不考虑|别用|别改|禁止|排除|放弃)[^，。；,;\r\n]{0,16}$");

    private static readonly Regex TubeWallProbeRegex = new(
        @"(?:壁厚|管壁|方管厚度)[^0-9\r\n]{0,10}(?<t>\d(?:\.\d+)?)\s*(?:mm|毫米)?",
        RegexOptions.IgnoreCase | RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly Regex OuterChangeRegex = new(
        @"(?<w>\d{2,3})\s*[xX×*]\s*(?<h>\d{2,3})",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly string[] LightweightTerms =
        ["减重", "轻量化", "降重", "省钢", "用钢量", "太重", "偏重", "死重", "降本", "瘦身", "减轻"];

    private static readonly string[] StiffnessWindTerms =
        ["刚度", "挠度", "变形", "太软", "偏软", "晃", "抗风", "风载", "侧摆", "大风", "台风", "刚性", "增刚"];

    private static readonly string[] StrengthLoadTerms =
        ["载重", "提载", "增载", "活载", "承载", "载荷升级", "多装", "多站人", "超载", "强度", "应力", "安全裕度", "扩容"];

    private static readonly string[] CorrosionTerms =
        ["强腐蚀", "严重腐蚀", "防腐", "重防腐", "沿海", "海边", "盐雾", "高湿", "跨海", "酸雨"];

    private static readonly string[] MaterialDeckTerms =
        ["走道板", "花纹板", "踏板", "铺板", "铝板", "铝花纹", "花纹铝", "铝合金", "换材", "跨材", "格栅"];

    private static readonly string[] DiagnosisTerms =
        ["体检", "冗余", "薄弱", "瓶颈", "受力分析", "受力分布", "优先改", "改哪里", "改哪", "哪个部位", "哪些部位", "效率比", "反事实", "整车优化", "整体优化", "综合优化", "智能设计"];

    private static readonly string[] ExplicitActionVerbTerms =
        ["优化", "怎么改", "如何改", "方案", "建议", "推荐", "设计", "提升", "降低", "压下来", "减小", "改善", "升级", "合规", "体检", "分析", "对比", "评估", "行不行", "可以吗", "能不能", "划算", "最好"];

    public static ParsedEngineeringDemand ParseDemand(string? userInput, DesignProjectRecord? activeProject = null)
    {
        var input = userInput?.Trim() ?? string.Empty;
        if (string.IsNullOrWhiteSpace(input))
        {
            return new ParsedEngineeringDemand(false, DesignDemandPerspective.None, [], CorrosionEnvironmentLevel.Moderate,
                false, 1600.0, false, false, false, false, false, null, false, null, false);
        }

        // Score each of the 6 engineering perspectives deterministically
        var scores = new Dictionary<DesignDemandPerspective, int>
        {
            [DesignDemandPerspective.Lightweighting] = CountHits(input, LightweightTerms),
            [DesignDemandPerspective.StiffnessAndWind] = CountHits(input, StiffnessWindTerms),
            [DesignDemandPerspective.StrengthAndLoadUpgrade] = CountHits(input, StrengthLoadTerms),
            [DesignDemandPerspective.CorrosionCompliance] = CountHits(input, CorrosionTerms),
            [DesignDemandPerspective.MaterialSynergy] = CountHits(input, MaterialDeckTerms),
            [DesignDemandPerspective.FailureOrRedundancyDiagnosis] = CountHits(input, DiagnosisTerms)
        };

        // Parse explicit payload upgrade numbers (e.g., "从 1.6 吨提到 2.4 吨", "2400kg", "提载50%")
        double targetLoadKg = 1600.0;
        var hasLoadContext = scores[DesignDemandPerspective.StrengthAndLoadUpgrade] > 0 ||
                             input.Contains("额定", StringComparison.Ordinal);
        if (hasLoadContext)
        {
            var tonMatches = LiveLoadTonRegex.Matches(input);
            if (tonMatches.Count > 0)
            {
                var lastVal = tonMatches[^1].Groups["v"].Value;
                if (double.TryParse(lastVal, NumberStyles.Float, CultureInfo.InvariantCulture, out var tons) && tons is >= 0.5 and <= 10.0)
                {
                    targetLoadKg = Math.Round(tons * 1000.0, 0);
                    if (targetLoadKg > 1650.0)
                    {
                        scores[DesignDemandPerspective.StrengthAndLoadUpgrade] += 3;
                    }
                }
            }
            else
            {
                var kgMatches = LiveLoadKgRegex.Matches(input);
                if (kgMatches.Count > 0)
                {
                    var lastVal = kgMatches[^1].Groups["v"].Value;
                    if (double.TryParse(lastVal, NumberStyles.Float, CultureInfo.InvariantCulture, out var kg) && kg is >= 500 and <= 10000)
                    {
                        targetLoadKg = kg;
                        if (targetLoadKg > 1650.0)
                        {
                            scores[DesignDemandPerspective.StrengthAndLoadUpgrade] += 3;
                        }
                    }
                }
                else if (input.Contains("50%", StringComparison.Ordinal))
                {
                    targetLoadKg = 2400.0;
                    scores[DesignDemandPerspective.StrengthAndLoadUpgrade] += 2;
                }
            }
        }

        // Corrosion environment parsing (strictly defaults to Moderate outdoor bridge atmosphere!)
        var corrosionLevel = CorrosionEnvironmentLevel.Moderate;
        var corrosionExplicit = false;
        if (input.Contains("强腐蚀", StringComparison.Ordinal) ||
            input.Contains("严重腐蚀", StringComparison.Ordinal) ||
            input.Contains("盐雾", StringComparison.Ordinal) ||
            input.Contains("跨海", StringComparison.Ordinal) ||
            input.Contains("高湿", StringComparison.Ordinal) ||
            (input.Contains("沿海", StringComparison.Ordinal) && (input.Contains("腐蚀", StringComparison.Ordinal) || input.Contains("防腐", StringComparison.Ordinal) || input.Contains("壁厚", StringComparison.Ordinal))))
        {
            corrosionLevel = CorrosionEnvironmentLevel.Severe;
            corrosionExplicit = true;
            scores[DesignDemandPerspective.CorrosionCompliance] += 2;
        }
        else if (input.Contains("轻腐蚀", StringComparison.Ordinal) ||
                 input.Contains("微弱腐蚀", StringComparison.Ordinal) ||
                 input.Contains("干燥室内", StringComparison.Ordinal))
        {
            corrosionLevel = CorrosionEnvironmentLevel.Mild;
            corrosionExplicit = true;
            scores[DesignDemandPerspective.CorrosionCompliance] += 1;
        }
        else if (input.Contains("中腐蚀", StringComparison.Ordinal) || input.Contains("中等腐蚀", StringComparison.Ordinal))
        {
            corrosionLevel = CorrosionEnvironmentLevel.Moderate;
            corrosionExplicit = true;
            // Only count as CorrosionCompliance perspective if no primary goal (lightweight/stiffness/load/material) was stated.
            if (scores[DesignDemandPerspective.Lightweighting] == 0 &&
                scores[DesignDemandPerspective.StiffnessAndWind] == 0 &&
                scores[DesignDemandPerspective.StrengthAndLoadUpgrade] == 0 &&
                scores[DesignDemandPerspective.MaterialSynergy] == 0)
            {
                scores[DesignDemandPerspective.CorrosionCompliance] += 1;
            }
        }
        else if (input.Contains("腐蚀", StringComparison.Ordinal) &&
                 scores[DesignDemandPerspective.CorrosionCompliance] == 0)
        {
            scores[DesignDemandPerspective.CorrosionCompliance] += 1;
        }

        // Detect preferences & hazardous probes
        var preferNoWeightGain = input.Contains("不增重", StringComparison.Ordinal) ||
                                 input.Contains("别增重", StringComparison.Ordinal) ||
                                 input.Contains("别超重", StringComparison.Ordinal) ||
                                 input.Contains("不要超重", StringComparison.Ordinal) ||
                                 input.Contains("净减重", StringComparison.Ordinal);

        var preferNoStiffnessLoss = input.Contains("刚度不能", StringComparison.Ordinal) ||
                                    input.Contains("不降刚度", StringComparison.Ordinal) ||
                                    input.Contains("不影响刚度", StringComparison.Ordinal) ||
                                    input.Contains("保持刚度", StringComparison.Ordinal) ||
                                    input.Contains("挠度不能", StringComparison.Ordinal) ||
                                    input.Contains("刚度别变差", StringComparison.Ordinal) ||
                                    input.Contains("刚度尽量别变差", StringComparison.Ordinal) ||
                                    input.Contains("刚度也尽量别变差", StringComparison.Ordinal) ||
                                    input.Contains("刚度不要变差", StringComparison.Ordinal) ||
                                    input.Contains("不损失刚度", StringComparison.Ordinal) ||
                                    input.Contains("别变软", StringComparison.Ordinal);

        var preferZeroInterference = input.Contains("零干涉", StringComparison.Ordinal) ||
                                     input.Contains("不改外廓", StringComparison.Ordinal) ||
                                     input.Contains("不动外廓", StringComparison.Ordinal);

        var mentionsPortalHBeam = input.Contains("门架", StringComparison.Ordinal) ||
                                  input.Contains("H型钢", StringComparison.OrdinalIgnoreCase) ||
                                  input.Contains("H150", StringComparison.OrdinalIgnoreCase) ||
                                  input.Contains("HW175", StringComparison.OrdinalIgnoreCase) ||
                                  input.Contains("HW150", StringComparison.OrdinalIgnoreCase);

        // Warn below the 4 mm nominal deck. The material floor remains a separate blocking check.
        decimal? probedPlateT = null;
        var probesThinSteelPlate = false;
        foreach (Match plateMatch in PlateThicknessProbeRegex.Matches(input))
        {
            var number = plateMatch.Groups["t"];
            if (ExcludesProposal(input, number.Index) ||
                !decimal.TryParse(number.Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var pt)) continue;
            probedPlateT = pt;
            var isAlMatch = plateMatch.Value.Contains('铝') ||
                (!plateMatch.Value.Contains('钢') && activeProject?.FiveDomainState?.IsAluminumDeck == true);
            if (!isAlMatch && pt is > 0m and < 4m)
            {
                probesThinSteelPlate = true;
                scores[DesignDemandPerspective.MaterialSynergy] += 2;
                break;
            }
        }

        // Probe thin closed tube wall (< 4.0 mm under Moderate, < 6.0 mm under Severe)
        decimal? probedWallT = null;
        var probesThinTubeWall = false;
        var wallMatch = TubeWallProbeRegex.Match(input);
        if (wallMatch.Success &&
            decimal.TryParse(wallMatch.Groups["t"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var wt))
        {
            probedWallT = wt;
            var minAllowed = corrosionLevel == CorrosionEnvironmentLevel.Severe ? 6.0m : 4.0m;
            if (corrosionLevel != CorrosionEnvironmentLevel.Mild && wt < minAllowed && wt > 0m)
            {
                probesThinTubeWall = true;
            }
        }

        // Probe outer envelope change on G3 webs or G4 end tower
        var mentionsWebOrTower = input.Contains("腹杆", StringComparison.Ordinal) ||
                                 input.Contains("塔架", StringComparison.Ordinal) ||
                                 input.Contains("桁架3", StringComparison.Ordinal) ||
                                 input.Contains("端塔", StringComparison.Ordinal);
        var probesWebOrTowerOuter = false;
        if (mentionsWebOrTower)
        {
            foreach (Match om in OuterChangeRegex.Matches(input))
            {
                if (decimal.TryParse(om.Groups["w"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var ow) &&
                    ow != 50m)
                {
                    probesWebOrTowerOuter = true;
                    break;
                }
            }
        }

        // Probe outer envelope change on G7 safety guardrails outside flush-compensated [30, 40] mm or non-square
        var mentionsGuardrail = input.Contains("护栏", StringComparison.Ordinal) ||
                                input.Contains("扶手", StringComparison.Ordinal) ||
                                input.Contains("栏杆", StringComparison.Ordinal);
        var probesGuardrailOuter = false;
        if (mentionsGuardrail)
        {
            foreach (Match om in OuterChangeRegex.Matches(input))
            {
                if (decimal.TryParse(om.Groups["w"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var ow) &&
                    decimal.TryParse(om.Groups["h"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var oh) &&
                    (ow < 30m || ow > 40m || oh < 30m || oh > 40m || ow != oh))
                {
                    probesGuardrailOuter = true;
                    break;
                }
            }
        }

        var ranked = scores
            .Where(kv => kv.Value > 0)
            .OrderByDescending(kv => kv.Value)
            .ThenBy(kv => PerspectiveTieBreaker(kv.Key))
            .Select(kv => kv.Key)
            .ToList();

        var hasActionCue = ExplicitActionVerbTerms.Any(t => input.Contains(t, StringComparison.OrdinalIgnoreCase));
        var isSingleMemberSpecOnlyQuery =
            (input.Contains("上弦杆", StringComparison.Ordinal) || input.Contains("下弦杆", StringComparison.Ordinal) || input.Contains("下桁架", StringComparison.Ordinal)) &&
            OuterChangeRegex.IsMatch(input) &&
            ranked.Count <= 1 &&
            !input.Contains("5域", StringComparison.OrdinalIgnoreCase) &&
            !input.Contains("8域", StringComparison.OrdinalIgnoreCase) &&
            !input.Contains("整车", StringComparison.Ordinal) &&
            !input.Contains("方案", StringComparison.Ordinal) &&
            !probesThinSteelPlate &&
            !probesWebOrTowerOuter &&
            !probesGuardrailOuter &&
            targetLoadKg <= 1650.0;

        var isDemandDriven = !isSingleMemberSpecOnlyQuery &&
                             (ranked.Count >= 2 ||
                              (ranked.Count == 1 && (hasActionCue || targetLoadKg > 1650.0 || probesThinSteelPlate || probesWebOrTowerOuter || probesGuardrailOuter || mentionsPortalHBeam || scores[ranked[0]] >= 2)));

        var primary = ranked.Count > 0 ? ranked[0] : DesignDemandPerspective.None;

        return new ParsedEngineeringDemand(
            IsDemandDrivenDesignIntent: isDemandDriven,
            PrimaryPerspective: primary,
            ActivePerspectives: ranked,
            CorrosionLevel: corrosionLevel,
            CorrosionExplicitlySpecified: corrosionExplicit,
            TargetRatedLiveLoadKg: targetLoadKg,
            PreferNoWeightIncrease: preferNoWeightGain,
            PreferNoStiffnessLoss: preferNoStiffnessLoss,
            PreferZeroInterferenceOnly: preferZeroInterference,
            MentionsPortalHBeam: mentionsPortalHBeam,
            ProbesThinSteelWalkwayPlate: probesThinSteelPlate,
            ProbedPlateThicknessMm: probedPlateT,
            ProbesThinClosedTubeWall: probesThinTubeWall,
            ProbedTubeWallMm: probedWallT,
            ProbesWebOrTowerOuterChange: probesWebOrTowerOuter,
            ProbesGuardrailOuterChange: probesGuardrailOuter);
    }

    public static IntelligentDesignPlanResult GeneratePlan(
        string? userInput,
        DesignProjectRecord? activeProject = null,
        FiveDomainCalibrationProfile? explicitProfile = null)
    {
        var profile = explicitProfile ?? FiveDomainCalibrationProfileLoader.Load();
        var demand = ParseDemand(userInput, activeProject);
        var smap = profile.CalibratedScenarios.ToDictionary(s => s.Tag, StringComparer.OrdinalIgnoreCase);

        var alerts = BuildGuardrailAlerts(demand, profile, activeProject?.FiveDomainState);
        var options = ShouldUseDynamicSurrogatePareto(userInput, demand, activeProject)
            ? FiveDomainSurrogateModelService.GenerateCustomParetoOptions(demand, activeProject).ToList()
            : BuildRecommendedOptions(demand, smap);
        if (options.Count == 0)
        {
            options = BuildRecommendedOptions(demand, smap);
        }
        var counterfactuals = BuildCounterfactualExclusions(demand, profile);
        var requestedComparison = Regex.IsMatch(userInput ?? "", @"历史|经验库|对照样本|传统方案|相似案例");
        var tradComparison = requestedComparison ? smap.GetValueOrDefault("S01_TRAD_V2_CHORD_60x4") : null;

        IReadOnlyList<CbrCaseMatch>? similarCases = null;
        if (requestedComparison || activeProject?.FiveDomainSimulations.Count > 0)
        {
            try
            {
                var db = EngineeringDatabaseService.AmbientOverrideForTests;
                if (db is null && System.IO.File.Exists(EngineeringDatabaseService.ResolveDefaultDatabasePath()))
                {
                    db = EngineeringDatabaseService.Default;
                }
                if (db is not null)
                {
                    similarCases = db.RetrieveSimilarCases(demand, activeProject?.FiveDomainState, topK: 3, compliantOnly: true);
                }
            }
            catch
            {
                similarCases = null;
            }
        }

        return new IntelligentDesignPlanResult(
            Demand: demand,
            DomainHealthProfile: profile.Domains,
            RecommendedOptions: options,
            TraditionalV2Comparison: tradComparison,
            CounterfactualExclusions: counterfactuals,
            GuardrailAlerts: alerts,
            Calibration: profile,
            SimilarHistoricalCases: similarCases);
    }

    public static string? TryBuildPromptGuidanceBlock(string? userInput, DesignProjectRecord? activeProject = null)
    {
        var plan = GeneratePlan(userInput, activeProject);
        if (!plan.Demand.IsDemandDrivenDesignIntent)
        {
            return null;
        }

        return plan.ToPromptBlock();
    }

    private static List<GuardrailAlertItem> BuildGuardrailAlerts(
        ParsedEngineeringDemand demand,
        FiveDomainCalibrationProfile profile, FiveDomainStateRecord? current)
    {
        var alerts = new List<GuardrailAlertItem>();
        if (demand.ProbesThinSteelWalkwayPlate && demand.ProbedPlateThicknessMm is { } thickness)
        {
            var code = current is { IsAluminumDeck: false } ? current.EffectivePlateMaterialCode : "Q355B";
            var material = VehicleMaterialCatalogService.GetMaterial(code, "Q355B");
            var minimum = Math.Max((decimal)profile.LocalPlateGuard.SteelMinSafeThicknessMm, material.MinWalkwayPlateMm);
            var blocked = thickness < minimum;
            alerts.Add(new GuardrailAlertItem(
                blocked ? "LOCAL_PLATE_BENDING_BLOCK" : "LOCAL_PLATE_BENDING_REVIEW",
                blocked ? "硬拦截" : "预检提示",
                $"{code} 走道板 {thickness:0.##} mm 局部板弯曲预检",
                (blocked ? $"低于当前材料承人区厚度下限 {minimum:0.##} mm。" : "") +
                WalkwayPlateMechanicsService.DescribeBendingPrecheck(code, thickness, thickness, current?.StandingLoadN ?? 3500)));
        }

        if (demand.ProbesThinClosedTubeWall)
        {
            var minW = demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe ? "6.0" : "4.0";
            var envName = demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe ? "强腐蚀沿海" : "中腐蚀室外桥梁";
            var tText = demand.ProbedTubeWallMm.HasValue ? $"{demand.ProbedTubeWallMm.Value:0.#} mm" : "过薄";
            alerts.Add(new GuardrailAlertItem(
                "CORROSION_MIN_WALL_BLOCK",
                "规范红线",
                $"闭口方管壁厚 {tText} 低于 GB/T 3811 表 34 {envName}下限（{minW} mm）",
                $"桥梁检查车室外服役默认按中腐蚀控制闭口管最小壁厚 ≥4.0 mm（强腐蚀 ≥6.0 mm）；若强行减薄至 <4.0 mm，仅适用于室内干燥轻腐蚀环境且须满足 GB/T 3811 5.9.2.2 薄板角焊缝防烧穿工艺要求。"));
        }

        if (demand.CorrosionLevel == CorrosionEnvironmentLevel.Mild && demand.CorrosionExplicitlySpecified)
        {
            alerts.Add(new GuardrailAlertItem(
                "MILD_CORROSION_ADVISORY",
                "工艺提醒",
                "已按用户指定的轻腐蚀环境评估，但室外桥梁建议优先复核中腐蚀 ≥4.0 mm 方案",
                "GB/T 3811 表 34 允许微弱腐蚀闭口管下探至 2.5~3.5 mm，但 <4.0 mm 需加强焊接防烧穿控制，且室外跨河/跨线桥仍推荐默认保留 t≥4.0 mm。"));
        }

        if (demand.ProbesWebOrTowerOuterChange)
        {
            alerts.Add(new GuardrailAlertItem(
                "SW_INTERFERENCE_OUTER_LOCK",
                "零干涉拦截",
                "主桁架 50 腹杆（G3）与端部塔架（G4）禁止修改 50×50 外廓尺寸",
                "SolidWorks 714 实例总装实测表明：腹杆扩外廓至 60×60 会引发 +139 处穿模干涉（+3,605.5 cm³）及 +2 处配合警告，端塔缩外廓至 45×45 也会新增 +2 处干涉；自动改模策略已强制锁定 50×50 外廓、仅调节壁厚（实测 0 错误、0 警告、0 新增干涉）。"));
        }

        if (demand.ProbesGuardrailOuterChange)
        {
            alerts.Add(new GuardrailAlertItem(
                "GUARDRAIL_OUTER_RANGE_BLOCK",
                "贴面防穿模拦截",
                "安全护栏（G7）外廓仅支持 30~40 mm 正方管贴面避让补偿，禁止超出 40 mm 或采用非方管",
                "SolidWorks 总装 Probe-7 实测验证：斜段护栏横向贴面锁定 30 mm、竖向增高并在中跨正方扩廓至 30~40 mm 范围内可实现 0 报错、0 警告、0 新增干涉（同时壁厚可在 2.5~4.5 mm 调节）；若超过 40 mm 则会与立柱及斜腹杆发生穿模干涉。"));
        }

        if (demand.MentionsPortalHBeam)
        {
            alerts.Add(new GuardrailAlertItem(
                "PORTAL_HBEAM_TIER2_ADVISORY",
                "门架外廓拦截 + 壁厚加劲肋联动",
                "上部固定/活动门架 H150（G5）：禁止改动 150×150 外廓（如 HW175/HW125），但支持锁定外廓的翼缘/腹板壁厚 + 加劲肋自动联动改模",
                "总装实测：更换 HW175/HW125 外廓或单独加厚腹板不修加劲肋会引发 +58~+96 处穿模干涉且影响桥面轨距；但锁定 150×150 外廓，在 tf∈[5.5, 8.5] mm、tw∈[7.0, 10.0] mm 范围内同步联动修切 24 件内焊腹板加劲肋与角部筋板，实测 0 错误、0 警告、0 新增干涉（减薄至 tf=6/tw=8 可额外减重 76.8 kg，提载可增厚翼缘至 8.0 mm）。"));
        }

        return alerts;
    }

    private static List<FiveDomainDesignOption> BuildRecommendedOptions(
        ParsedEngineeringDemand demand,
        Dictionary<string, CalibratedScenarioItem> smap)
    {
        var tags = new List<(string Code, string Tag)>();

        if (demand.CorrosionLevel == CorrosionEnvironmentLevel.Severe)
        {
            tags.Add(("方案1（强腐蚀强制合规）", "S08_OURS_SEVERE_CORR_T6"));
            tags.Add(("方案2（若局部防腐蚀涂层可降级中腐蚀之刚度增强）", "S05_OURS_STIFF_LIGHT"));
        }
        else if (demand.PrimaryPerspective == DesignDemandPerspective.StrengthAndLoadUpgrade || demand.TargetRatedLiveLoadKg > 1650.0)
        {
            tags.Add(("方案1（+50% 载重 2400kg 高效协同推荐）", "S07_OURS_LOAD_2400KG_OPT"));
            tags.Add(("方案2（常规 1600kg 下高强度+高刚度净减重）", "S05_OURS_STIFF_LIGHT"));
            tags.Add(("对照（钢制基准车不改直接承载 2400kg 风险对比）", "S06_BASE_LOAD_2400KG"));
        }
        else if (demand.PrimaryPerspective == DesignDemandPerspective.StiffnessAndWind)
        {
            tags.Add(("方案1（刚度/抗风增强 + 净减重首选）", "S05_OURS_STIFF_LIGHT"));
            tags.Add(("方案2（纯壁厚零干涉：削端塔+走道板实现越轻越刚）", "S02_OURS_TIP_G4T4_P35"));
            if (!demand.PreferNoWeightIncrease)
            {
                tags.Add(("方案3（重型全壁厚 6mm 强刚度抗风储备）", "S08_OURS_SEVERE_CORR_T6"));
            }
        }
        else if (demand.PrimaryPerspective == DesignDemandPerspective.MaterialSynergy)
        {
            tags.Add(("方案1（进阶跨材首选：5域减重 + 5mm 铝花纹走道板）", "S04_OURS_MOD_LW_AL5MM"));
            tags.Add(("方案2（纯钢合规方案：中腐蚀 5 域零干涉 + 3.5mm 钢走道板）", "S03_OURS_MOD_LW_T4_P35"));
            tags.Add(("方案3（最小改动：仅改端塔 4mm + 钢走道 3.5mm）", "S02_OURS_TIP_G4T4_P35"));
        }
        else if (demand.PrimaryPerspective == DesignDemandPerspective.FailureOrRedundancyDiagnosis)
        {
            tags.Add(("方案1（针对 G4/G6 高冗余区优先瘦身：越轻越刚）", "S02_OURS_TIP_G4T4_P35"));
            tags.Add(("方案2（中腐蚀 5 域全面零干涉均衡减重）", "S03_OURS_MOD_LW_T4_P35"));
            tags.Add(("方案3（补强 G1/G2 刚度瓶颈 + 削减 G4/G6 死重）", "S05_OURS_STIFF_LIGHT"));
        }
        else
        {
            // Default / Lightweighting perspective
            if (demand.PreferNoStiffnessLoss)
            {
                tags.Add(("方案1（严格 Pareto 占优：越轻越刚纯钢零干涉）", "S02_OURS_TIP_G4T4_P35"));
                tags.Add(("方案2（跨材极限减重且反超钢制基准车刚度：5域+5mm铝走道）", "S04_OURS_MOD_LW_AL5MM"));
                tags.Add(("方案3（纯钢中腐蚀 5 域均衡零干涉减重）", "S03_OURS_MOD_LW_T4_P35"));
            }
            else
            {
                tags.Add(("方案1（默认推荐：中腐蚀 5 域零干涉纯钢减重）", "S03_OURS_MOD_LW_T4_P35"));
                tags.Add(("方案2（保守零干涉：仅减端塔+走道板实现越轻越刚）", "S02_OURS_TIP_G4T4_P35"));
                tags.Add(("方案3（进阶跨材协同：5域减重+5mm铝花纹板）", "S04_OURS_MOD_LW_AL5MM"));
            }
        }

        var result = new List<FiveDomainDesignOption>();
        foreach (var (code, tag) in tags)
        {
            if (!smap.TryGetValue(tag, out var s))
            {
                continue;
            }

            result.Add(ToDesignOption(code, s));
        }

        return result;
    }

    private static FiveDomainDesignOption ToDesignOption(string optionCode, CalibratedScenarioItem s)
    {
        var target = BuildTargetParameters(s.Tag);
        var isAl = string.Equals(s.Tag, "S04_OURS_MOD_LW_AL5MM", StringComparison.OrdinalIgnoreCase);
        var isAutoCad = !string.Equals(s.Tag, "S06_BASE_LOAD_2400KG", StringComparison.OrdinalIgnoreCase);

        return new FiveDomainDesignOption(
            OptionCode: optionCode,
            ScenarioTag: s.Tag,
            Title: s.Title,
            SpecSummary: s.SpecSummary,
            TargetParameters: target,
            CadTierBadge: s.CadTierBadge,
            IsFullyAutoCadExecutable: isAutoCad,
            RequiresMaterialChangeNote: isAl,
            MassTotalKg: s.MassTotalKg,
            DeltaMassKg: s.DeltaMassKg,
            DeltaMassPct: s.DeltaMassPct,
            Lc1StressMpa: s.Lc1StressMpa,
            Lc1EtaPct: s.Lc1EtaPct,
            Lc1DeflectionMm: s.Lc1DeflectionMm,
            Lc2StressMpa: s.Lc2StressMpa,
            Lc2EtaPct: s.Lc2EtaPct,
            Lc2DeflectionMm: s.Lc2DeflectionMm,
            Lc2WindSwayMm: s.Lc2WindSwayMm,
            Lc4StaticStressMpa: s.Lc4StaticStressMpa,
            Lc4EtaPct: s.Lc4EtaPct,
            RationaleSummary: s.EngineeringNotes);
    }

    private static FiveDomainParameterTarget BuildTargetParameters(string scenarioTag) => scenarioTag switch
    {
        "S02_OURS_TIP_G4T4_P35" => new(70, 70, 5, 70, 70, 5, 5, 5, 4, 3.5m, 3.5m, PortalTf: 7.0m, PortalTw: 10.0m, GuardrailT: 3.0m, FlangeT: 20.0m),
        "S03_OURS_MOD_LW_T4_P35" => new(70, 70, 4, 70, 70, 4, 4, 4, 4, 3.5m, 3.5m, PortalTf: 6.0m, PortalTw: 8.0m, GuardrailT: 3.0m, FlangeT: 16.0m),
        "S04_OURS_MOD_LW_AL5MM" => new(70, 70, 4, 70, 70, 4, 4, 4, 4, 5.0m, 5.0m, PlateMatRatio: 0.34395, PortalTf: 6.0m, PortalTw: 8.0m, GuardrailT: 3.0m, FlangeT: 16.0m),
        "S05_OURS_STIFF_LIGHT" => new(80, 80, 5, 80, 80, 5, 5, 5, 4, 3.5m, 3.5m, PortalTf: 6.5m, PortalTw: 8.5m, GuardrailT: 3.0m, FlangeT: 18.0m),
        "S06_BASE_LOAD_2400KG" => new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m, RatedLiveLoadKg: 2400.0, PortalTf: 7.0m, PortalTw: 10.0m, GuardrailT: 3.0m, FlangeT: 20.0m),
        "S07_OURS_LOAD_2400KG_OPT" => new(80, 80, 5, 80, 80, 6, 5, 5, 4, 4.0m, 3.5m, RatedLiveLoadKg: 2400.0, PortalTf: 8.0m, PortalTw: 10.0m, GuardrailT: 3.5m, FlangeT: 22.0m),
        "S08_OURS_SEVERE_CORR_T6" => new(70, 70, 6, 70, 70, 6, 6, 6, 6, 4.0m, 4.0m, PortalTf: 8.0m, PortalTw: 10.0m, GuardrailT: 4.0m, FlangeT: 20.0m),
        _ => new(70, 70, 5, 70, 70, 5, 5, 5, 5, 4.0m, 4.0m, PortalTf: 7.0m, PortalTw: 10.0m, GuardrailT: 3.0m, FlangeT: 20.0m)
    };

    private static List<CounterfactualExclusionItem> BuildCounterfactualExclusions(
        ParsedEngineeringDemand demand,
        FiveDomainCalibrationProfile profile)
    {
        var emap = profile.EfficiencyMatrix.ToDictionary(e => e.Tag, StringComparer.OrdinalIgnoreCase);
        var items = new List<CounterfactualExclusionItem>();

        if (demand.PrimaryPerspective is DesignDemandPerspective.StiffnessAndWind or DesignDemandPerspective.StrengthAndLoadUpgrade)
        {
            if (emap.TryGetValue("P11_G3_T6", out var g3Up) && emap.TryGetValue("P03_G1_80x80x5", out var g1Out))
            {
                items.Add(new CounterfactualExclusionItem(
                    "不采用加厚主桁架 50 腹杆（G3）来提刚度",
                    $"G3 增厚至 6mm 需多耗 {g3Up.DeltaMassKg:+0.0;-0.0} kg 钢材，降挠效率比 Ef 仅 {g3Up.EfLc1MmPer100Kg:+0.000;-0.000} mm/100kg；而上弦扩外廓 80×80×5 仅增重 {g1Out.DeltaMassKg:+0.0;-0.0} kg，Ef 高达 {g1Out.EfLc1MmPer100Kg:+0.000;-0.000} mm/100kg（效率差 30 倍）",
                    "腹杆主要承担剪力，对 7.348 m 大悬臂整体弯曲惯性矩贡献极微，盲目加厚反而增加悬臂自重弯矩。"));
            }

            if (emap.TryGetValue("P01_G1_T6", out var g1Wall) && emap.TryGetValue("P03_G1_80x80x5", out var g1Env))
            {
                items.Add(new CounterfactualExclusionItem(
                    "提刚度时不优先靠单纯增厚弦杆壁厚（70×70×6），而优先扩外廓（80×80×5）",
                    $"上弦 80×80×5 比 70×70×6 少用 16.0 kg 钢材，降挠效率比高 1.55 倍（{g1Env.EfLc1MmPer100Kg:+0.000;-0.000} vs {g1Wall.EfLc1MmPer100Kg:+0.000;-0.000} mm/100kg），6 级风侧摆多降 0.74 mm",
                    "方管抗弯惯性矩与外轮廓尺寸呈三次方增长关系，在通道净宽充裕（1270→1260 mm >> 800 mm）时扩外廓收益远大于堆壁厚。"));
            }
        }
        else if (emap.TryGetValue("P14_G4_T4", out var tower))
        {
            items.Add(new CounterfactualExclusionItem(
                "避免按构件自重占比直接分配减重目标",
                $"端塔方案的母型校准系数 Ef={tower.EfLc1MmPer100Kg:0.000} mm/100 kg",
                "端塔位于悬臂末端，减重时需同时比较根部弯矩、端部挠度和局部稳定性。"));
        }

        // Always include CAD zero-interference exclusion for outer-locked domains & portal outer envelope
        items.Add(new CounterfactualExclusionItem(
            "不对腹杆/端塔改外廓，安全护栏外廓不超 40 mm，也不盲目更换上部门架 H150 外轮廓（如 HW175/HW125）",
            "SolidWorks 714 实例总装实测：50 腹杆扩 60×60 新增 +139 处穿模干涉（+3,605.5 cm³）；护栏超 40 mm 会撞穿立柱（30~40 mm 内通过斜段贴面补偿可 0 干涉）；门架改外廓或单改壁厚不修加劲肋新增 +58~+96 处干涉",
            "坚持“主弦杆可扩方/矩形强轴外廓（带横向红管自动联动）+ 上部门架 H150 锁外廓调翼缘/腹板壁厚（带 24 件内焊加劲肋自动联动）+ 护栏 30~40 mm 贴面避让 + 腹杆/端塔/端柱锁外廓调壁厚 + 走道板三分区/对接法兰调板厚”的整车 8 域分层策略，确保全车 91.76% 结构自动改模 100% 零干涉。"));

        return items;
    }

    private static bool ShouldUseDynamicSurrogatePareto(
        string? userInput,
        ParsedEngineeringDemand demand,
        DesignProjectRecord? activeProject)
    {
        if (activeProject?.FiveDomainState is { } st)
        {
            if (!string.Equals(st.TrussMaterialCode, "Q355B", StringComparison.OrdinalIgnoreCase))
                return true;
            if (st.WindPressurePa >= 160.0)
                return true;
            if (Math.Abs(st.RatedLiveLoadKg - 1600.0) > 60.0 && Math.Abs(st.RatedLiveLoadKg - 2400.0) > 60.0)
                return true;
        }

        if (demand.TargetRatedLiveLoadKg > 1650.0 && Math.Abs(demand.TargetRatedLiveLoadKg - 2400.0) > 80.0)
            return true;

        var text = userInput ?? string.Empty;
        if (text.Contains("矩形管", StringComparison.Ordinal) ||
            text.Contains("强轴", StringComparison.Ordinal) ||
            text.Contains("踢脚板", StringComparison.Ordinal) ||
            text.Contains("6061", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("6082", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("3003", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("5083", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("304", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("316L", StringComparison.OrdinalIgnoreCase) ||
            text.Contains("7级风", StringComparison.Ordinal) ||
            text.Contains("8级风", StringComparison.Ordinal) ||
            text.Contains("造价", StringComparison.Ordinal) ||
            text.Contains("性价比", StringComparison.Ordinal))
        {
            return true;
        }

        return false;
    }

    private static int CountHits(string text, string[] keywords)
    {
        var count = 0;
        foreach (var kw in keywords)
        {
            if (text.Contains(kw, StringComparison.OrdinalIgnoreCase))
            {
                count++;
            }
        }
        return count;
    }

    private static int PerspectiveTieBreaker(DesignDemandPerspective p) => p switch
    {
        DesignDemandPerspective.CorrosionCompliance => 0,
        DesignDemandPerspective.StrengthAndLoadUpgrade => 1,
        DesignDemandPerspective.StiffnessAndWind => 2,
        DesignDemandPerspective.MaterialSynergy => 3,
        DesignDemandPerspective.Lightweighting => 4,
        DesignDemandPerspective.FailureOrRedundancyDiagnosis => 5,
        _ => 99
    };
}
