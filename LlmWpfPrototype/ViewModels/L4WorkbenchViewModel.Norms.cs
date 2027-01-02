using System.Globalization;
using System.IO;
using System.Runtime.CompilerServices;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;

namespace LlmWpfPrototype.ViewModels;

public sealed record NormEnvironment(string Code, string Label);
public sealed record NormPackReading(string Code, string Title, string Status, string Source, string Revision);
public sealed record NormLimitReading(string Name, string Key, string Value, string Source, string Clause);
public sealed record NormCitation(string Reference, string Detail, string Source, string Score);

public sealed class NormReviewState
{
    internal NormReviewState(M4NormContractResponse? contract = null, bool pending = false, bool fromBundle = false)
    {
        if (contract is null)
        {
            State = pending ? "条件待仲裁" : "尚未仲裁";
            return;
        }
        HasResult = true;
        HasConflicts = contract.Conflicts.Length != 0;
        HasWaivers = contract.Waivers.Length != 0;
        State = HasConflicts ? "冲突阻断" : HasWaivers ? "待签字豁免" : "仲裁通过";
        StateColor = HasConflicts ? "#AC2025" : HasWaivers ? "#925200" : "#08735C";
        ConflictHeading = contract.Conflicts.Any(c => c.Code == "CONFLICT_ILLEGAL_RELAXATION")
            ? "CONFLICT_ILLEGAL_RELAXATION  ·  禁止突破国标底线" : "CONFLICT_BLOCKED  ·  规范冲突";
        ConflictText = ResearchScope.NeutralText(string.Join("\n", contract.Conflicts.Select(c =>
        {
            var unit = contract.GoverningLimits.GetValueOrDefault(c.Key)?.Unit;
            return $"{Label(c.Key)}　申请 {Quantity(c.RequestedValue, unit)}，主控 {Quantity(c.GoverningValue, unit)}" +
                   $"　·　{c.StandardCode} {c.ClauseRef}　{c.Reason}";
        })));
        WaiverText = ResearchScope.NeutralText(string.Join("\n", contract.Waivers.Select(w =>
            w.ValueKind == JsonValueKind.Object && w.TryGetProperty("reason", out var reason) ? reason.ToString() : w.ToString())));
        LocalCount = contract.ProvenanceTiers[M4NormContractResponse.LocalPdf].ToString();
        CatalogCount = contract.ProvenanceTiers[M4NormContractResponse.PublicCatalog].ToString();
        LimitCount = contract.GoverningLimits.Count.ToString();
        HitCount = contract.RagHits.Length.ToString();
        var origin = fromBundle ? "交付包" : "本次仲裁";
        Summary = $"{origin}　{contract.StandardPacks.Length} / 18 套　·　{contract.Status}　·　摘要 {contract.ContractSha256[..12]}";
        Packs = contract.StandardPacks.Select(p => new NormPackReading(
            Neutral(p.Code), Neutral(p.Title), PackState(p.Status),
            $"{Tier(p.ProvenanceTier)}　{p.RuleCount} 条",
            string.IsNullOrWhiteSpace(p.SupersededBy) ? "" : Neutral("换版提示　" + p.SupersededBy))).ToArray();
        var conflicted = contract.Conflicts.Select(c => c.Key).ToHashSet(StringComparer.Ordinal);
        Limits = contract.GoverningLimits.Values
            .OrderBy(g => conflicted.Contains(g.Key) ? 0 : g.GoverningTier == "owner_contract" ? 1 : 2)
            .Select(g => new NormLimitReading(
            Label(g.Key), Neutral(g.Key), Neutral(LimitText(g)),
            Neutral($"{Tier(g.GoverningTier)} · {g.GoverningSourceId}"), Neutral($"{g.StandardCode} {g.ClauseRef}"))).ToArray();
        Hits = contract.RagHits.Select(h => new NormCitation(Neutral($"{h.StandardCode}　{h.ClauseRef}"),
            Neutral(string.IsNullOrWhiteSpace(h.Snippet) ? h.Topic : h.Snippet),
            Neutral($"{Tier(h.ProvenanceTier)} · {h.RuleId}"), $"相关性 {h.Score:0.00}")).ToArray();
        Trace = contract.ClauseTraceability.Select(t =>
        {
            var name = Label(t.Parameter);
            var detail = t.LimitText?.Trim() ?? "";
            if (detail.StartsWith(t.Parameter + " ", StringComparison.Ordinal))
                detail = detail[t.Parameter.Length..].TrimStart();
            if (!detail.StartsWith(name, StringComparison.Ordinal)) detail = $"{name}　{detail}";
            var control = contract.GoverningLimits.GetValueOrDefault(t.Parameter);
            var basis = control?.GoverningTier is "owner_contract" or "enterprise_internal" or "historical_case"
                ? Tier(control.GoverningTier) : "";
            return new NormCitation(Neutral($"{t.StandardCode}　{t.ClauseRef}"), Neutral(detail),
                Neutral($"{Tier(t.ProvenanceTier)} · {t.RuleId}"), basis);
        }).ToArray();
    }

    public bool HasResult { get; }
    public bool HasConflicts { get; }
    public bool HasWaivers { get; }
    public string State { get; }
    public string StateColor { get; } = "#526B81";
    public string Summary { get; } = "输入项目条件后执行仲裁，查看主控条款及其来源。";
    public string ConflictHeading { get; } = "";
    public string ConflictText { get; } = "";
    public string WaiverText { get; } = "";
    public string LocalCount { get; } = "—";
    public string CatalogCount { get; } = "—";
    public string LimitCount { get; } = "—";
    public string HitCount { get; } = "—";
    public IReadOnlyList<NormPackReading> Packs { get; } = [];
    public IReadOnlyList<NormLimitReading> Limits { get; } = [];
    public IReadOnlyList<NormCitation> Hits { get; } = [];
    public bool NoHits => Hits.Count == 0;
    public IReadOnlyList<NormCitation> Trace { get; } = [];

    private static string Neutral(string? value) => ResearchScope.NeutralText(value ?? "");
    private static string PackState(string code) => code switch
    {
        "CURRENT" => "现行",
        "BASELINE_COMPOSITE" => "组合标准包",
        "TRANSITION_SUPERSEDED_2027_01_01" => "换版过渡期",
        "CURRENT_WITH_UPCOMING_2027_REVISIONS" => "现行 · 即将修订",
        _ => Neutral(code)
    };
    private static string Tier(string tier) => tier switch
    {
        M4NormContractResponse.LocalPdf => "本地PDF核验",
        M4NormContractResponse.PublicCatalog => "官方目录核验",
        "national_standard" => "国家 / 行业标准",
        "owner_contract" => "业主加严",
        "enterprise_internal" => "企业内控",
        "historical_case" => "历史案例",
        "PROJECT_INPUT" => "项目输入",
        _ => Neutral(tier)
    };
    private static string LimitText(M4GoverningLimit limit)
    {
        if (limit.GoverningValue.Flag is { } required) return required ? "必须满足" : "不要求";
        var symbol = limit.Direction switch
        {
            "min" => "≥", "max" => "≤", "lt" => "<", "gt" => ">", "eq" => "=", _ => limit.Direction
        };
        return $"{symbol} {Quantity(limit.GoverningValue, limit.Unit)}".Trim();
    }
    private static string Quantity(M4NormValue value, string? unit) => unit switch
    {
        "IP" => $"IP{value}",
        "×" or "倍" => $"{value}×",
        "—" or "1" or "" or null => value.ToString(),
        _ => $"{value} {unit}"
    };

    // Only presentation labels live here. All values, limits and citations
    // are supplied by the contract, including previously unknown keys.
    private static string Label(string key) => key switch
    {
        "headroom_min_mm" => "梁底净高下限",
        "headroom_max_mm" => "梁底净高上限",
        "clear_width_min_mm" => "通道净宽下限",
        "clear_width_max_mm" => "通道净宽上限",
        "min_clearance_mm" => "最小净距",
        "platform_headroom_min_mm" => "平台净高",
        "guard_height_mm" => "护栏高度",
        "guard_gap_max_mm" => "护栏间隙",
        "guard_load_n_per_m" or "guard_horizontal_load_n_per_m" => "护栏水平线荷载",
        "kickplate_height_mm" => "踢脚板高度",
        "entrance_kickplate_height_mm" => "出入口踢脚板高度",
        "parapet_min_height_mm" => "防护墙高度",
        "ladder_width_min_mm" => "直梯宽度下限",
        "ladder_width_max_mm" => "直梯宽度上限",
        "ladder_rung_pitch_min_mm" => "踏棍间距下限",
        "ladder_rung_pitch_max_mm" => "踏棍间距上限",
        "cage_diameter_min_mm" => "护笼直径下限",
        "cage_diameter_max_mm" => "护笼直径上限",
        "cage_start_height_min_mm" => "护笼起始高度下限",
        "cage_start_height_max_mm" => "护笼起始高度上限",
        "cage_required_height_mm" => "须设护笼的梯高阈值",
        "stair_handrail_n" => "梯扶手荷载",
        "highway_transport_length_max_mm" => "公路运输长度",
        "highway_transport_width_max_mm" => "公路运输宽度",
        "highway_transport_height_max_mm" => "公路运输高度",
        "rated_payload_min_kn" => "额定载荷",
        "point_load_min_kn" => "集中载荷",
        "stress_utilization" => "应力利用率",
        "stability_utilization" => "稳定性利用率",
        "cantilever_divisor" => "悬臂挠度限值分母",
        "midspan_divisor" => "跨中挠度限值分母",
        "al_cantilever_divisor" => "铝构件悬臂挠度限值分母",
        "al_midspan_divisor" => "铝构件跨中挠度限值分母",
        "al_checker_plate_min_mm" => "花纹铝板厚度",
        "al_plate_mm" => "铝板厚度",
        "steel_plate_mm" => "钢板厚度",
        "steel_stair_mm" => "钢梯踏板厚度",
        "hanger_pullout_safety_factor_min" => "吊杆抗拔安全系数",
        "m20_10_9s_pretension_kn" => "M20 10.9S 预拉力",
        "m20_hole_diameter_mm" => "M20 孔径",
        "bolt_edge_dist_ratio_d0" => "螺栓边距 / 孔径",
        "bolt_end_dist_ratio_d0" => "螺栓端距 / 孔径",
        "bolt_pitch_min_ratio_d0" => "螺栓间距 / 孔径",
        "bolt_grade_exclusive_min" => "螺栓性能等级",
        "wrench_clearance_min_mm" => "扳手操作净距",
        "coating_dft_um" => "涂层干膜厚度",
        "bolt_coating_required" => "螺栓涂层防护",
        "zinc_chromate_required" => "锌铬防护",
        "fillet_min_mm" => "焊脚尺寸",
        "fatigue_fillet_grade_max" => "疲劳角焊缝等级",
        "control_cabinet_ip_min" => "控制柜防护等级",
        "motor_ip_min" => "电机防护等级",
        "button_box_ip_min" => "按钮盒防护等级",
        "estop_required_each_station" => "各操作站急停装置",
        "independent_brake_required" => "独立制动装置",
        "rail_brake_required" => "轨道制动装置",
        "emergency_recovery_required" => "应急回收装置",
        "wind_interlock_required" => "风速联锁",
        "sound_barrier_ref_bom_exclude" => "声屏障不计入材料清单",
        "dynamic_cycles" => "动载试验循环次数",
        "dynamic_test_factor" or "dynamic_load_factor" => "动载试验系数",
        "static_test_factor" or "static_load_factor" => "静载试验系数",
        "no_residual_deformation" => "卸载后无残余变形",
        "static_hold_minutes" => "静载持荷时间",
        "anti_derail_hooks" => "防脱轨安全钩板",
        "wind_lock_clamps" => "驻车防风夹轨",
        "drive_motor_mounts" => "驱动减速电机座",
        "end_buffers_and_limits" => "缓冲器与限位支架",
        "park_wind_m_s" => "驻车风速",
        "work_wind_m_s" => "作业风速",
        "park_wind_pa" => "驻车风压",
        "work_wind_pa" => "作业风压",
        _ => Neutral(key)
    };
}

public sealed partial class L4WorkbenchViewModel
{
    private string _workWind = "13.8", _parkWind = "30", _corrosionEnv = "inland", _headroom = "2180";
    private string _guardHeight = "", _staticFactor = "", _ownerOverrides = "";
    private string _normQuery = "护栏高度 防脱轨 1.5倍静载 10.9S高强螺栓";
    private bool _normRequested;

    public AsyncRelayCommand AdjudicateNormsCommand { get; }
    public NormEnvironment[] CorrosionEnvironments { get; } =
        [new("inland", "内陆 · inland"), new("industrial", "工业 · industrial"), new("coastal", "沿海 · coastal"),
         new("C2", "C2 · 内陆"), new("C3", "C3 · 内陆"), new("C4", "C4 · 工业"),
         new("C5", "C5 · 沿海"), new("CX", "CX · 沿海")];
    public string WorkWindMS { get => _workWind; set => NormInput(ref _workWind, value); }
    public string ParkWindMS { get => _parkWind; set => NormInput(ref _parkWind, value); }
    public string CorrosionEnv { get => _corrosionEnv; set => NormInput(ref _corrosionEnv, value); }
    public string HeadroomMm { get => _headroom; set => NormInput(ref _headroom, value); }
    public string GuardHeightMm { get => _guardHeight; set => NormInput(ref _guardHeight, value); }
    public string StaticTestFactor { get => _staticFactor; set => NormInput(ref _staticFactor, value); }
    public string OwnerOverridesText { get => _ownerOverrides; set => NormInput(ref _ownerOverrides, value); }
    public string NormQuery { get => _normQuery; set => NormInput(ref _normQuery, value); }
    public M4NormContractResponse? NormContract { get; private set; }
    public NormReviewState NormReview { get; private set; } = new();

    // Old projects can still export without an adjudication. Once an engineer has
    // supplied constraints, a failed, cancelled or stale decision cannot unlock them.
    private bool NormsAllowHandoff => NormContract?.Status == "PASS" || (!_normRequested && NormContract is null);

    private void NormInput(ref string field, string value, [CallerMemberName] string? name = null)
    {
        if (!SetProperty(ref field, value, name)) return;
        InvalidateV5();
        _operation?.Cancel();
        if (_normRequested && NormContract is null && !HasBundle) return;
        BeginNormReview();
        Status = "规范条件已更改，请重新仲裁后再交付。";
    }

    private void BeginNormReview()
    {
        _normRequested = true;
        NormContract = null;
        NormReview = new(pending: true);
        ResetDelivery();
        Notify();
    }

    private void ShowBundleReview(M4NormContractResponse decision)
    {
        // The engine may have adjudicated an untouched legacy design using its
        // modeled clearance. Display the inputs for that decision, not the defaults.
        var request = decision.Request;
        static string Value(double number) => number.ToString("G", CultureInfo.InvariantCulture);
        var terms = request.OwnerOverrides;
        SetProperty(ref _workWind, Value(request.WorkWindMS), nameof(WorkWindMS));
        SetProperty(ref _parkWind, Value(request.ParkWindMS), nameof(ParkWindMS));
        SetProperty(ref _corrosionEnv, request.IsoClass ?? request.CorrosionEnv, nameof(CorrosionEnv));
        SetProperty(ref _headroom, Value(request.HeadroomMm), nameof(HeadroomMm));
        SetProperty(ref _guardHeight, terms.TryGetValue("guard_height_mm", out var guard) ? guard.ToString() : "", nameof(GuardHeightMm));
        SetProperty(ref _staticFactor, terms.TryGetValue("static_load_factor", out var factor) ? factor.ToString() : "", nameof(StaticTestFactor));
        var other = terms.Where(pair => pair.Key is not ("guard_height_mm" or "static_load_factor"))
            .Select(pair => $"{pair.Key}={JsonSerializer.Serialize(pair.Value)}");
        SetProperty(ref _ownerOverrides, ResearchScope.NeutralText(string.Join(Environment.NewLine, other)), nameof(OwnerOverridesText));
        if (!string.IsNullOrWhiteSpace(request.Query))
            SetProperty(ref _normQuery, ResearchScope.NeutralText(request.Query), nameof(NormQuery));
        NormContract = decision;
        NormReview = new(decision, fromBundle: true);
    }

    private void InvalidateChangedSpan()
    {
        if (NormContract?.Request is not { } prior || prior.RailCount == Rails &&
            double.TryParse(Span, NumberStyles.Float, CultureInfo.InvariantCulture, out var span) && span == prior.SpanM)
            return;
        NormContract = null;
        NormReview = new(pending: _normRequested);
    }

    private M4OwnerOverrides ReadOwnerOverrides()
    {
        var values = new M4OwnerOverrides();
        void Add(string key, string value, bool allowFlag = true)
        {
            key = key.Trim();
            M4NormValue parsed = allowFlag && bool.TryParse(value, out var flag) ? (M4NormValue)flag : Number(value, "条款数值");
            if (key.Length == 0 || key == "engineering_release" || !values.TryAdd(key, parsed))
                throw new InvalidDataException("请使用有效且不重复的条款键。");
        }
        if (!string.IsNullOrWhiteSpace(GuardHeightMm)) Add("guard_height_mm", GuardHeightMm, allowFlag: false);
        if (!string.IsNullOrWhiteSpace(StaticTestFactor)) Add("static_load_factor", StaticTestFactor, allowFlag: false);
        if (OwnerOverridesText.TrimStart().StartsWith('{'))
        {
            var obj = Read<JsonElement>(OwnerOverridesText, "业主条款");
            foreach (var item in obj.EnumerateObject()) Add(item.Name, item.Value.GetRawText());
        }
        else
        {
            foreach (var line in OwnerOverridesText.Split(['\n', ';', '；'], StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries))
            {
                var parts = line.Split('=', 2);
                if (parts.Length != 2) throw new InvalidDataException("每行请填写一条「键=值」形式的业主条款。");
                Add(parts[0], parts[1]);
            }
        }
        return values;
    }

    private async Task AdjudicateNormsAsync(CancellationToken ct)
    {
        BeginNormReview();
        var request = new M4NormAdjudicationRequest(Number(Span, "跨度"), Rails)
        {
            WorkWindMS = Number(WorkWindMS, "作业风速"), ParkWindMS = Number(ParkWindMS, "驻车风速"),
            HeadroomMm = Number(HeadroomMm, "梁底净高"), CorrosionEnv = CorrosionEnv,
            OwnerOverrides = ReadOwnerOverrides(), Query = NormQuery.Trim()
        };
        var result = await _service.AdjudicateNormsAsync(request, ct);
        ct.ThrowIfCancellationRequested();
        NormContract = result;
        NormReview = new(result);
        Status = NormReview.HasConflicts ? "已阻断交付。请修正冲突条款，禁止突破国标底线。"
            : NormReview.HasWaivers ? "存在待豁免条款，须人工签字豁免。"
            : $"18 套标准仲裁完成，命中 {result.RagHits.Length} 条，主控限值 {result.GoverningLimits.Count} 项。";
        if (result.Request.IsoClass is null && M4NormAdjudicationRequest.CorrosionProfile(CorrosionEnv) is { } profile)
            Status += $" 当前引擎按 {profile} 环境仲裁，回执未记录 {CorrosionEnv} 等级。";
    }
}
