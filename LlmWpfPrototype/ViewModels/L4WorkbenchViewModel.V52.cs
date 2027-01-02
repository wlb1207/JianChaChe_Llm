using System.IO;
using System.Text.Json;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed record V5Choice(string Code, string Label);
public sealed record V5GateBadge(string Label, string State, string Detail, string Ink, string Surface);
public sealed record V5MetricCard(string Label, string Value, string Comparison, string Detail);
public sealed record V5RoundRow(string Index, string Mode, string Switch, string Changes, string Outcome, string Detail,
    string Ink);

public sealed partial class L4WorkbenchViewModel
{
    private string _v5Intent = "balanced", _v5Beam = "deep_box", _v5Boxes = "[]", _v5Brief = "";
    private bool _v5Running;
    public V5Choice[] V5Intents { get; } =
    [
        new("balanced", "综合均衡"), new("lightweight", "轻量化优先"),
        new("economy_efficiency", "低造价高制造效率"), new("high_wind_reserve", "沿海高抗风安全储备"),
        new("custom", "自定义五轴权重")
    ];
    public V5Choice[] V5Beams { get; } =
    [
        new("deep_box", "深箱梁"), new("box", "标准箱梁"), new("vertical_box", "直腹板箱梁")
    ];
    public string V5Intent
    {
        get => _v5Intent;
        set
        {
            if (!SetProperty(ref _v5Intent, value)) return;
            OnPropertyChanged(nameof(V5Custom));
            InvalidateV5(designOnly: true);
        }
    }
    public bool V5Custom => V5Intent == "custom";
    public string V5Beam
    {
        get => _v5Beam;
        set { if (SetProperty(ref _v5Beam, value)) InvalidateV5(); }
    }
    public string V5Boxes
    {
        get => _v5Boxes;
        set { if (SetProperty(ref _v5Boxes, value)) InvalidateV5(); }
    }
    public string V5Brief
    {
        get => _v5Brief;
        set
        {
            if (!SetProperty(ref _v5Brief, value)) return;
            if (_v5Running) _operation?.Cancel();
            V5Negotiation = null;
            RefreshV5();
        }
    }
    public M4V5Design? V5Design { get; private set; }
    public M4V5Negotiation? V5Negotiation { get; private set; }
    public AsyncRelayCommand V5DesignCommand { get; }
    public AsyncRelayCommand V5NegotiateCommand { get; }
    public bool V5HasTrace => V5Design?.Trace.Length > 0;
    public bool V5HasNegotiation => V5Negotiation is not null;
    public string V5ReviewState => _v5Running ? "离线计算中" : V5Negotiation?.Status switch
    {
        "CONFLICT_ILLEGAL_RELAXATION" => "协商违规拦截",
        "NEEDS_USER_DECISION" => "协商待决策",
        "PASS" => "协商已有可行方案",
        "INVALID_PROPOSAL" => "协商提案无效",
        _ => V5Design is null ? "设计待计算" : V5Design.Status == "PASS" ? "设计四项通过" : "设计未通过"
    };
    public string V5ReviewInk => _v5Running ? "#526B81" : V5Negotiation is not null ? V5NegotiationInk :
        V5Design is null ? "#526B81" : V5Design.Status == "PASS" ? "#08735C" : "#AC2025";
    public string V5Headline => V5Design switch
    {
        { Status: "PASS", StrictImprovement: true } => "四项通过 · 目标严格改善",
        { Status: "PASS", Baseline.HardGates.AllPassed: false } => "四项通过 · 已恢复可行",
        { Status: "PASS" } => "四项通过 · 保留基准方案",
        { Status: "NO_FEASIBLE_DESIGN" } => "未找到可行方案 · 仅显示基准诊断",
        { } => "规范仲裁阻断 · 未进入实算",
        _ => "等待计算 · 四项须全部通过"
    };
    public string V5Evidence
    {
        get
        {
            if (V5Design is not { } design)
                return "仅对当前 V5 断面进行研究级筛查。计算结果不授权制造或工程放行。";
            var contract = design.NormContract;
            var text = $"18 标仲裁 {contract.Status}　·　契约 {contract.ContractSha256[..12]}";
            if (design.HardGates is not { } gates)
                return $"{text}　·　请在规范仲裁页核对业主条件。";
            if (gates.Norms.DesignScreen is { ValueKind: JsonValueKind.Object } screen)
                text += $"　·　已核 {screen.GetProperty("passed").EnumerateObject().Count()} 项" +
                        $"，待核 {screen.GetProperty("unverified").GetArrayLength()} 项";
            var bridge = design.Raw.GetProperty("scene").GetProperty("bridge");
            text += $"\n模型风压　作业 {bridge.GetProperty("work_pa").GetDouble():G} Pa" +
                    $"，驻车 {bridge.GetProperty("park_pa").GetDouble():G} Pa。输入风速用于规范仲裁，风压换算待核。";
            if (design.CadPreflight is { } cad)
                text += $"\nCAD 离线预检 {cad.ManifestSha256[..12]}　·　{cad.Instances} 个实例，{cad.UniqueParts} 个零件族，尚未真机读回。";
            return text;
        }
    }
    public string V5Engine => V5Design is not { } result ? "离线语言提案 · 本地力学实算" :
        $"V5.2 五维双环　·　实算 {result.PhysicsEvaluations} 次　·　" +
        (result.Round == 0 ? "基准方案" : $"采用第 {result.Round} 轮");
    public IReadOnlyList<V5GateBadge> V5Badges
    {
        get
        {
            var gates = V5Design?.HardGates;
            static V5GateBadge Badge(string name, bool? passed, string detail) => passed switch
            {
                true => new(name, "PASS", detail, "#07644F", "#E5F5EF"),
                false => new(name, "未通过", detail, "#A72430", "#FDEBED"),
                null => new(name, "待核", detail, "#48647C", "#F0F4F8")
            };
            return [
                Badge("结构安全", gates?.Safety.Passed, gates is null ? "强度、稳定与振动" : $"{gates.Safety.States} 个受载工况"),
                Badge("DFM 可制造", gates?.Dfm.Passed, "焊角、壁厚与分段"),
                Badge("18 标规范", gates?.Norms.Passed ?? (V5Design is null ? null : false),
                    V5Design is null ? "规范包与已测条款" : $"{V5Design.NormContract.StandardPacks.Length} 套 · 已测条款"),
                Badge("三维避障", gates?.Obstacles.Passed, gates is null ? "静态与受载包络" :
                    $"{gates.Obstacles.Loaded.Length} 个障碍 · {gates.Obstacles.ClearanceStates} 个状态")
            ];
        }
    }

    public IReadOnlyList<V5MetricCard> V5Metrics
    {
        get
        {
            if (V5Design is not { Performance: { } m, Baseline.Performance: { } b })
                return new[] { "整车质量", "采购运输费", "制造维保工时", "屈曲与抗振储备", "三维净空余量" }
                    .Select(label => new V5MetricCard(label, "—", "等待基准实算", "")).ToArray();
            static string Change(double value, double baseline, string unit) =>
                $"较基准 {value - baseline:+#,##0.##;-#,##0.##;0} {unit}";
            return [
                new("整车质量", $"{m.MassKg:N1} kg", Change(m.MassKg, b.MassKg, "kg"),
                    m.PartFamilyCount is { } parts ? $"{parts} 个零件族" : "零件族待预检"),
                new("采购运输费", $"{m.CostRmb:N0} 元", Change(m.CostRmb, b.CostRmb, "元"), "按下料清单估算"),
                new("制造维保工时", $"{m.FabHours:N1} h", Change(m.FabHours, b.FabHours, "h"),
                    $"制造 {m.ShopHours:N1} · 维保 {m.MaintenanceHours:N1} h"),
                new("屈曲与抗振储备", $"λ {m.BucklingLambda:N2}", Change(m.BucklingLambda, b.BucklingLambda, ""),
                    $"抗振 {m.VibrationReserve:P1} · 抗风 {m.WindReserve:P1}"),
                new("三维净空余量", $"{m.ClearanceMarginMm:N1} mm", Change(m.ClearanceMarginMm, b.ClearanceMarginMm, "mm"),
                    m.ObstacleMarginMm is { } mm ? $"障碍余量 {mm:N1} mm" : "结构与走行机构控制")
            ];
        }
    }

    public string V5Configuration
    {
        get
        {
            if (V5Design?.Configuration is not { ValueKind: JsonValueKind.Object } config) return "";
            var webs = string.Join(" / ", config.GetProperty("web_topology").EnumerateArray().Select(TextValue));
            var grades = config.GetProperty("material_zones");
            return $"构型 {TextValue(config.GetProperty("framing_mode"))}　·　根 / 中 / 外区腹杆 {webs}" +
                   $"　·　门架 {TextValue(config.GetProperty("portal_stays"))}　·　根部 {grades.GetProperty("root_truss")}" +
                   $"，铺板 {grades.GetProperty("deck_walkway")}";
        }
    }

    private static string TextValue(JsonElement value) => value.ValueKind == JsonValueKind.Array
        ? string.Join(" / ", value.EnumerateArray().Select(TextValue)) : value.ToString() switch
        {
            "uniform" => "等高", "fish_belly" => "鱼腹式", "haunched_root" => "根部加腋",
            "x_brace" => "X 形", "k_brace" => "K 形", "warren" => "Warren",
            "transverse_x" => "横向交叉撑", "longitudinal_z" => "纵向斜撑",
            "spatial_xz" => "空间斜撑", "none" => "无斜撑", var other => other
        };

    private static string V5EditText(M4V5Edit op)
    {
        var field = op.Field switch
        {
            "web_topology" => "三区腹杆", "framing_mode" => "构型", "portal_stays" => "门架斜撑",
            "tower_width_mm" => "塔架宽度", "tower_raise_mm" => "塔架抬升", "arm_extension_mm" => "臂长补偿",
            "root_depth_delta_mm" => "根部增高", "ramp_pitch_mm" => "坡段节距", "kn_mm" => "支座刚度",
            "root_truss" => "根部材料", "deck_walkway" => "铺板材料", "stay_section" => "斜撑截面",
            "leg" => "门架柱", "web" => "腹杆", "root" => "根部弦杆", "mid" => "中区弦杆",
            "outer" => "外区弦杆", "tie" => "拉杆", _ => op.Field
        };
        var value = op.Value.ValueKind == JsonValueKind.Array && op.Field != "web_topology"
            ? string.Join(" × ", op.Value.EnumerateArray().Select(TextValue)) : TextValue(op.Value);
        return (op.Layer == "obstacle_clearance" ? "避障 · " : "") + field + " " + value +
            (op.Field.EndsWith("_mm", StringComparison.Ordinal) && op.Field != "kn_mm" ? " mm" : "");
    }

    private static V5RoundRow MakeV5Row(M4V5Step step)
    {
        var mode = step.LoopMode == "INNER_LOOP_PIGP_LOCAL" ? "内环 PI-GP" :
            step.EditProgram?.Ops.Any(op => op.Layer == "obstacle_clearance") == true ? "外环 · 局部避障" : "外环 LLM · 离线";
        var why = string.Join("、", step.SwitchReason.Split('|').Select(key => key switch
        {
            "hard_gate_failure" => "硬底线未通过", "unanchored_topology" => "缺少同构型证据",
            "outside_domain" => "超出置信域", "high_uncertainty" => "不确定度偏高",
            "insufficient_safety_probability" => "安全概率不足", "feasible_anchored_confident" => "同构型置信度达标",
            _ => key
        }));
        var edits = step.EditProgram?.Ops is { Length: > 0 } ops ? string.Join("，", ops.Select(V5EditText)) : "未生成有效编辑";
        var outcome = step.Status switch
        {
            "IMPROVED" => "严格改善", "RECOVERED" => "恢复可行", "NOT_IMPROVED" => "未改善 · 保留原案",
            "PRUNED" => "预检阻断", "HARD_GATE_FAILED" => "硬底线未通过",
            "NO_SAFE_NEIGHBOR" => "无安全邻域候选", "DUPLICATE_GRAPH" or "PHYSICAL_ALIAS" => "重复候选",
            "NO_VALID_EDIT" => "未采纳", _ => step.Status
        };
        var detail = step.Failures.Length > 0 ? string.Join("、", step.Failures) :
            step.Reason ?? (step.Utility is double score ? $"目标值 {step.UtilityBefore:0.0000} → {score:0.0000}" : "未追加实算");
        return new($"第 {step.Round} 轮", mode, why, edits, outcome, ResearchScope.NeutralText(detail),
            step.Accepted ? "#08735C" : step.Status is "PRUNED" or "HARD_GATE_FAILED" ? "#AC2025" : "#526B81");
    }
    public IReadOnlyList<V5RoundRow> V5Rows => V5Design?.Trace.Select(MakeV5Row).ToArray() ?? [];

    public string V5NegotiationTitle => V5Negotiation?.Status switch
    {
        "CONFLICT_ILLEGAL_RELAXATION" => "违标拦截 · 禁止降低硬底线",
        "NEEDS_USER_DECISION" => "原约束不可行 · 需业主决策",
        "PASS" => "已从可行前沿选出候选",
        "INVALID_PROPOSAL" => "未得到有效提案",
        _ => "等待协商"
    };
    public string V5NegotiationInk => V5Negotiation?.Status switch
    {
        "CONFLICT_ILLEGAL_RELAXATION" => "#AC2025", "PASS" => "#08735C", _ => "#925200"
    };
    public string V5NegotiationText => V5Negotiation is { } result
        ? ResearchScope.NeutralText(string.Join("\n", new[] { result.TradeoffCard.Explanation }.Concat(
            result.TradeoffCard.Options.Select((o, i) => $"备选 {i + 1}　{o.GetProperty("explanation_zh").GetString()}")))) : "";
    public string V5NegotiationAudit => V5Negotiation is { } result
        ? $"提案 {result.LlmCalls} 次　·　物理评估 {result.PhysicsEvaluations} 次　·　帕累托前沿 {result.ParetoFrontier.Length} 项" +
          $"　·　18 标契约 {result.NormContract.ContractSha256[..12]}　·　HTTP {result.HttpAttempts} 次" : "";

    private void RefreshV5()
    {
        foreach (var property in new[] { nameof(V5Design), nameof(V5Negotiation), nameof(V5HasTrace), nameof(V5HasNegotiation),
            nameof(V5Badges), nameof(V5Metrics), nameof(V5Rows), nameof(V5Engine), nameof(V5Configuration),
            nameof(V5Headline), nameof(V5Evidence), nameof(V5ReviewState), nameof(V5ReviewInk),
            nameof(V5NegotiationTitle), nameof(V5NegotiationInk),
            nameof(V5NegotiationText), nameof(V5NegotiationAudit) })
            OnPropertyChanged(property);
        V5DesignCommand.RaiseCanExecuteChanged();
        V5NegotiateCommand.RaiseCanExecuteChanged();
    }

    private void InvalidateV5(bool designOnly = false)
    {
        if (_v5Running) _operation?.Cancel();
        if (V5Design is null && (designOnly || V5Negotiation is null)) return;
        V5Design = null;
        if (!designOnly) V5Negotiation = null;
        RefreshV5();
        Status = "条件已更改，请重新运行 V5.2。";
    }

    private M4V5Scene V5Survey() => new(Number(Span, "跨度"), Rails)
    {
        BeamType = V5Beam, CorrosionEnv = CorrosionEnv, OwnerOverrides = ReadOwnerOverrides(),
        Obstacles = string.IsNullOrWhiteSpace(V5Boxes) ? [] : Read<JsonElement[]>(V5Boxes, "三维障碍盒"),
        RailSeatsMm = string.IsNullOrWhiteSpace(RailSeats) ? null : Read<double[]>(RailSeats, "轨位"),
        HeadroomMm = Number(HeadroomMm, "梁底净高"), Query = NormQuery.Trim(),
        WorkWindMS = Number(WorkWindMS, "作业风速"), ParkWindMS = Number(ParkWindMS, "驻车风速")
    };

    private async Task ExecuteV5Async(bool negotiation, CancellationToken ct)
    {
        _v5Running = true;
        try
        {
            if (negotiation) V5Negotiation = null;
            else V5Design = null;
            RefreshV5();
            var survey = V5Survey();
            if (negotiation)
            {
                var result = await _service.RunV5NegotiateAsync(survey, V5Brief, ct);
                ct.ThrowIfCancellationRequested();
                V5Negotiation = result;
                Status = V5NegotiationTitle;
            }
            else
            {
                var result = await _service.RunV5DesignAsync(survey, V5Custom ? null : V5Intent,
                    V5Custom ? Weights() : null, ct: ct);
                ct.ThrowIfCancellationRequested();
                V5Design = result;
                Status = V5Headline;
            }
        }
        finally { _v5Running = false; RefreshV5(); }
    }
}
