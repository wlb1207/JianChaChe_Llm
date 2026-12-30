using System.Globalization;
using System.IO;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;

namespace LlmWpfPrototype.ViewModels;

public sealed record SearchStep(string Round, string Regime, string Rewrite, string Action, string ActionColor,
    string Broadband, string Stress, string Buckling, string Mass);
public sealed record AssemblyLink(string Title, string Description, string FileLabel, string DisplayPath, RelayCommand OpenCommand);
public sealed record InterferenceReading(string Label, string Volume, bool Alert);

public sealed partial class L4WorkbenchViewModel
{
    private int _searchBudget = 12;
    private SteeringDiffCard? _diffCard;
    private M4DualAssemblyPaths? _assemblies;
    private bool _steeringRefused, _blindIsolation;
    private string _persistentStorePath = "", _lastStorePath = "";
    public bool BlindIsolation
    {
        get => _blindIsolation;
        set
        {
            if (!SetProperty(ref _blindIsolation, value)) return;
            ResetHistory();
            Status = value ? "盲测零泄露隔离模式已开启。已断开历史事件与跨会话进化库。" : "已退出盲测，请重新核验当前方案。";
        }
    }
    public string PersistentStorePath
    {
        get => _persistentStorePath;
        set
        {
            if (BlindIsolation || !SetProperty(ref _persistentStorePath, value)) return;
            ResetHistory();
            Status = UsePersistentStore ? "下次计算将使用指定进化库。请先核对 E 盘路径。" : "已关闭跨会话进化库。";
        }
    }
    public bool UsePersistentStore
    {
        get => !BlindIsolation && !string.IsNullOrWhiteSpace(PersistentStorePath);
        set
        {
            if (BlindIsolation || value == UsePersistentStore) return;
            if (!value) _lastStorePath = PersistentStorePath;
            PersistentStorePath = !value ? "" : _lastStorePath.Length > 0 ? _lastStorePath
                : Path.Combine(WorkRoot, "evolution.json");
        }
    }
    public bool ShowStoreSettings => !BlindIsolation;
    private bool CanUseHistory => Idle && !BlindIsolation;
    private string CountText(int? count) => !BlindIsolation && count >= 0
        ? count.Value.ToString(CultureInfo.InvariantCulture) : "—";
    public string PersistentSamples => CountText(_panel?.PersistentSampleCount);
    private M4SkillQuery? LastSkillQuery => _design?.SearchRounds?.LastOrDefault(s => s?.SkillQuery is not null)?.SkillQuery;
    public string CausalSkillCards => CountText(_panel?.CausalSkillCardCount ?? LastSkillQuery?.AvailableCards);
    public string BreakerBoundaries => CountText(_panel?.BreakerBoundaryCount ?? LastSkillQuery?.SuppressedBoundaries);
    public string CountNote
    {
        get
        {
            if (BlindIsolation) return "";
            var lines = new List<string>();
            if (_panel?.PersistentSampleCount is null && _design?.SurrogateScreen is
                { PersistenceEnabled: true, RestoredObservations: >= 0 } screen)
                lines.Add($"本次恢复 {screen.RestoredObservations} 条历史观测。累计样本数未返回。");
            if (_panel?.CausalSkillCardCount is null && LastSkillQuery?.AvailableCards is not null ||
                _panel?.BreakerBoundaryCount is null && LastSkillQuery?.SuppressedBoundaries is not null)
                lines.Add("技能卡或熔断数缺少汇总时，显示最近一轮检索的读数。");
            return string.Join(Environment.NewLine, lines);
        }
    }

    private void ResetHistory()
    {
        _operation?.Cancel();
        _eventFile = null;
        _panel = null;
        ResetDesign();
        Notify();
    }

    public IReadOnlyList<string> UnrecognizedClauses { get; private set; } = [];
    public bool HasUnrecognizedClauses => UnrecognizedClauses.Count > 0;
    private void SetWarnings(bool flagged, string[]? clauses)
    {
        UnrecognizedClauses = clauses is { Length: > 0 }
            ? clauses.Select(ResearchScope.NeutralText).ToArray()
            : flagged ? ["引擎未列出具体子句，请核对整条指令。"] : [];
    }
    public int[] SearchBudgets { get; } = [6, 12, 24];
    public int SearchBudget { get => _searchBudget; set => Input(ref _searchBudget, value); }
    public IReadOnlyList<SearchStep> SearchTimeline { get; private set; } = [];
    public bool ShowRedesignBadge { get; private set; }
    public string SearchSummary => _design is null ? "搜索完成后显示每轮诊断、构型调整和指标变化。"
        : _design.LegacyBudgetIgnored ? "旧版引擎按原有策略运行，未使用指定预算，也未提供逐轮记录。"
        : SearchTimeline.Count == 0 ? "本次回执未提供逐轮记录。"
        : $"共 {SearchTimeline.Count} 轮 · 指标按调整前 → 调整后显示，— 表示未返回。";

    private void UpdateTrace(M4UniversalDesign design, M4SteeringResult? steering)
    {
        _diffCard = steering?.SteeringDiffCard ?? design.SteeringDiffCard;
        if (steering is not null) SetWarnings(steering.HasUnrecognizedClauses, steering.UnrecognizedClauses);
        else
        {
            var warning = M4ClauseWarning.Read(design.Raw);
            SetWarnings(warning.Present, warning.Clauses);
        }
        ShowRedesignBadge = !HasUnrecognizedClauses && (_diffCard?.AutoRedesignedOnSteer ?? steering?.AutoRedesignedOnSteer ??
            design.SteeringDiffCard?.AutoRedesignedOnSteer ?? design.AutoRedesignedOnSteer) == true;
        SearchTimeline = (steering?.SearchRounds ?? design.SearchRounds ?? [])
            .Where(r => r is not null).Select(ToStep).ToArray();
    }

    private static SearchStep ToStep(M4SearchRound round, int index)
    {
        static string Value(double? x) => x?.ToString("0.###", CultureInfo.InvariantCulture) ?? "—";
        static string Pair(double? a, double? b) => a is null && b is null ? "—" : $"{Value(a)} → {Value(b)}";
        static string? Description(JsonElement? value)
        {
            if (value is not { } item || item.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined) return null;
            if (item.ValueKind == JsonValueKind.Object)
                foreach (var name in new[] { "description", "name", "skill_id", "action" })
                    if (item.TryGetProperty(name, out var label)) return label.ToString();
            return item.ToString();
        }
        var before = round.BeforeMetrics ?? round.MetricsBefore ?? round.Before;
        var after = round.AfterMetrics ?? round.MetricsAfter ?? round.After;
        var code = round.FailureRegime ?? round.PhysicalFailureRegime ?? round.Regime ?? "";
        var regime = code.ToUpperInvariant() switch
        {
            "Z_BROADBAND_RESONANCE" or "BROADBAND_Z" or "Z_RESONANCE" => "Z 向宽频共振",
            "DFM_ANGLE" or "DFM_ANGLE_VIOLATION" => "DFM 角度",
            "NEGATIVE_REACTION" or "NEGATIVE_REACTIONS" => "负反力",
            "STRESS_BUCKLING" or "STRESS_OR_BUCKLING" => "应力屈曲",
            "" => "未报告失效模式",
            _ => ResearchScope.NeutralText(code)
        };
        var rewrite = string.Join(" · ", new[] { Description(round.TopologicalRewrite ?? round.AppliedRewrite ?? round.Rewrite) ?? round.OperatorApplied,
            Description(round.CausalSkill) ?? round.SkillId }.Where(s => !string.IsNullOrWhiteSpace(s)).Distinct());
        var action = ResearchScope.NeutralText(round.SurrogateAction ?? "未筛选");
        var color = action switch { "SAFE_PASS" => "#08765E", "SAFE_PRUNE" => "#9A5412", _ => "#526B81" };
        return new($"第 {round.RoundIndex ?? round.Round ?? index + 1} 轮", regime,
            rewrite.Length > 0 ? ResearchScope.NeutralText(rewrite) : "未返回构型调整", action, color,
            Pair(before?.BroadbandPeak ?? before?.BroadbandAcc2pct ?? before?.BroadbandZAcc2pct, after?.BroadbandPeak ?? after?.BroadbandAcc2pct ?? after?.BroadbandZAcc2pct),
            Pair(before?.StressMpa ?? before?.MaxStressMpa, after?.StressMpa ?? after?.MaxStressMpa),
            Pair(before?.LambdaCr ?? before?.BucklingLambda, after?.LambdaCr ?? after?.BucklingLambda),
            Pair(before?.MassKg, after?.MassKg));
    }

    public IReadOnlyList<AssemblyLink> AssemblyFiles { get; private set; } = [];
    public bool HasAssemblyPaths => AssemblyFiles.Any(a => a.DisplayPath.Length > 0);
    public IReadOnlyList<InterferenceReading> InterferenceReadings { get; private set; } = [];
    public string AssemblyNote
    {
        get
        {
            if (_assemblies is not { } a) return _buildNote.Length > 0 ? _buildNote : "尚无双层总装回执。编译清单不代表已生成原生装配。";
            if (a.PlannedOnly == true) return "当前仅有计划路径，尚无可打开的实体文件。";
            var fixedCounts = a.FixedPerDoc is { ValueKind: JsonValueKind.Object } counts
                ? string.Join("、", counts.EnumerateObject().Select(p => $"{Path.GetFileName(p.Name)} {p.Value}"))
                : a.FixedPerDoc?.ToString();
            return ResearchScope.NeutralText(
                (_buildNote.Length > 0 ? _buildNote + "\n" : "") +
                $"AddMate5 配合 {a.AddMate5Count?.ToString() ?? "—"}\n各文档固定件 {(!string.IsNullOrEmpty(fixedCounts) ? fixedCounts : "—")}");
        }
    }

    internal enum Artifact { Vehicle, BridgeScene, Gallery }

    internal static bool ValidArtifactPath(string? path, Artifact kind)
    {
        if (string.IsNullOrWhiteSpace(path)) return false;
        try { if (!AppPaths.IsWorkPath(path)) return false; }
        catch (Exception ex) when (ex is IOException or ArgumentException or UnauthorizedAccessException) { return false; }
        var name = Path.GetFileName(path);
        var scene = name.EndsWith("_BridgeScene.SLDASM", StringComparison.OrdinalIgnoreCase);
        return kind switch
        {
            Artifact.Vehicle => !scene && name.Length > ".SLDASM".Length && name.EndsWith(".SLDASM", StringComparison.OrdinalIgnoreCase),
            Artifact.BridgeScene => scene && name.Length > "_BridgeScene.SLDASM".Length,
            Artifact.Gallery => name.Equals("R2_inspection.html", StringComparison.OrdinalIgnoreCase),
            _ => false
        };
    }

    private void SetAssemblies(M4DualAssemblyPaths? paths)
    {
        _assemblies = paths;
        static InterferenceReading Reading(string label, double? value) =>
            new(label, value is >= 0 ? FormattableString.Invariant($"{value:G} mm³") : "—", value is > 0);
        InterferenceReadings = paths is null or { PlannedOnly: true } ? [] :
        [
            Reading("纯车自干涉", paths.PureSelfInterferenceMm3),
            Reading("车桥干涉", paths.VehicleBridgeInterferenceMm3)
        ];
        AssemblyLink Link(Artifact kind, string title, string description, string? path)
        {
            var valid = paths?.PlannedOnly != true && ValidArtifactPath(path, kind);
            var label = string.IsNullOrWhiteSpace(path) ? "未提供文件"
                : paths?.PlannedOnly == true ? "仅计划 · 等待真机建装"
                : !valid ? "路径不符合交付要求" : (File.Exists(path) ? "" : "文件未就绪 · ") + ResearchScope.NeutralText(Path.GetFileName(path));
            var command = new RelayCommand(() =>
            {
                // Recheck the path after binding. A disconnected path must not open a different target.
                if (!valid || !ReferenceEquals(paths, _assemblies) || !ValidArtifactPath(path, kind) || !File.Exists(path))
                {
                    Status = "交付文件不可用，请核对路径。";
                    return;
                }
                _openArtifact(path!);
            }, () => ReferenceEquals(paths, _assemblies) && valid && File.Exists(path));
            return new(title, description, label, valid ? ResearchScope.NeutralText(path!) : "", command);
        }
        AssemblyFiles =
        [
            Link(Artifact.Vehicle, "纯车制造总装", "SLDASM · 整车 BOM 与净质量", paths?.PureSldasm),
            Link(Artifact.BridgeScene, "带桥场景总装", "_BridgeScene.SLDASM · 半透明桥梁", paths?.BridgeSceneSldasm),
            Link(Artifact.Gallery, "总装检验页", "R2_inspection.html · 装配回读与检验", paths?.InspectionHtml)
        ];
    }
}
