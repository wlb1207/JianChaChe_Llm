using System.Globalization;
using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed record JointReading(string Name, string Hotspot, string Miner, string Cycles, string? Detail);

public sealed partial class L4WorkbenchViewModel
{
    private enum LiveTask { None, Cad, Shell }
    private LiveTask _pendingLive, _runningLive;
    private string _buildNote = "";

    public RelayCommand BuildSwDualCommand { get; }
    public RelayCommand RunSubmodelCommand { get; }
    public AsyncRelayCommand ConfirmLiveCommand { get; }
    public RelayCommand DismissLiveCommand { get; }
    public bool HasLiveConfirmation => _pendingLive != LiveTask.None;
    public bool LiveRunning => _runningLive != LiveTask.None;
    public string CancelLabel => _operation?.IsCancellationRequested == true ? "取消中…" : "取消计算";
    private bool CanRequestLive => CanExport && !HasLiveConfirmation && !M4FacadeBridgeService.NativeBusy;
    private bool CanConfirmLive => CanExport && HasLiveConfirmation && !M4FacadeBridgeService.NativeBusy;
    public string LiveTitle => _pendingLive == LiveTask.Cad ? "确认启动真机双层建装" : "确认启动局部壳复核";
    public string LiveConfirmLabel => _pendingLive == LiveTask.Cad ? "确认建装" : "确认复核";
    public string LiveDetail => ResearchScope.NeutralText($"当前方案 {_design?.SelectedDesignId} · " +
        (_pendingLive == LiveTask.Cad
            ? "将调用本机 CAD 生成纯车和带桥总装，预计数分钟至数十分钟。"
            : "将调用本机求解器复核最多 3 个 SHELL181 节点，预计数十分钟或更久。"));

    internal void NotifyLiveCommands()
    {
        BuildSwDualCommand.RaiseCanExecuteChanged();
        RunSubmodelCommand.RaiseCanExecuteChanged();
        ConfirmLiveCommand.RaiseCanExecuteChanged();
        DismissLiveCommand.RaiseCanExecuteChanged();
    }

    private void RequestLive(LiveTask task)
    {
        if (!CanRequestLive) return;
        _pendingLive = task;
        Status = "请核对方案和任务后再次确认。尚未启动真机。";
        Notify();
    }

    private void DismissLive()
    {
        _pendingLive = LiveTask.None;
        Status = "已撤销，未启动真机。";
        Notify();
    }

    private void CancelCurrent()
    {
        if (HasLiveConfirmation) DismissLive();
        if (_operation is null) return;
        _operation.Cancel();
        if (LiveRunning) Status = "已请求取消。等待当前任务安全退出，期间保持互斥，不强制关闭外部程序。";
        OnPropertyChanged(nameof(CancelLabel));
    }

    private Task ConfirmLiveAsync()
    {
        if (!CanConfirmLive || _design is not { Ready: true } design) return Task.CompletedTask;
        var task = _pendingLive;
        return task == LiveTask.Cad
            ? RunAsync("真机双层建装中，局部壳复核已锁定，可取消", ct => BuildAsync(design, ct), task)
            : RunAsync("SHELL181 局部壳复核中，真机建装已锁定，可取消", ct => SolveJointsAsync(design, ct), task);
    }

    private async Task BuildAsync(M4UniversalDesign design, CancellationToken ct)
    {
        _buildNote = _cadNote = "";
        SetAssemblies(null);
        Notify();
        var result = await _service.BuildSwDualAsync(design, Output("dual"), confirmLiveCad: true, ct);
        ct.ThrowIfCancellationRequested();
        if (!ReferenceEquals(_design, design) || _weightsChanged) return;
        var paths = result.AssemblyEvidence;
        var verified = result.Raw.TryGetProperty("schema", out _)
            ? result is { ExecutionMode: "native", NativeReadbackVerified: true }
            : result.ExecutionMode is null or "native" && result.NativeReadbackVerified != false;
        if (paths is not null && (result.PlannedOnly == true || !verified)) paths = paths with { PlannedOnly = true };
        SetAssemblies(paths);
        var count = AssemblyFiles.Take(2).Count(file => file.OpenCommand.CanExecute(null));
        _buildNote = count switch
        {
            2 when paths?.PureSelfInterferenceMm3 is null || paths.VehicleBridgeInterferenceMm3 is null =>
                "两份总装文件已就绪。干涉体积未完整返回，— 表示缺失。",
            2 => "两份总装文件已就绪。请复核干涉读数。",
            1 => "只读回一份总装，请核对另一份文件。",
            _ => "后端尚未返回可用的总装实体路径。请核对建装记录。"
        };
        if (result.Readback is { } records && records.Any(r => r.WarningMask > 0))
            _buildNote += " 打开警告掩码 " + string.Join("、", records.Where(r => r.WarningMask > 0)
                .Select(r => $"{Path.GetFileName(r.Path)} {r.WarningMask}")) + "，请核实。";
        Status = _buildNote;
    }

    public IReadOnlyList<JointReading> JointReadings { get; private set; } = [];
    public string SubmodelNote { get; private set; } = "";
    public string SubmodelEvidence { get; private set; } = "";
    public bool HasSubmodelEvidence => SubmodelEvidence.Length > 0;
    private void ResetSubmodel()
    {
        JointReadings = [];
        SubmodelNote = SubmodelEvidence = "";
    }

    private async Task SolveJointsAsync(M4UniversalDesign design, CancellationToken ct)
    {
        ResetSubmodel();
        _jointNote = "";
        Notify();
        var result = await _service.RunSubmodelAsync(design, Output("shell181"), confirmLiveSolver: true, ct);
        ct.ThrowIfCancellationRequested();
        if (!ReferenceEquals(_design, design) || _weightsChanged) return;
        var paths = result.EvidencePaths;
        SubmodelEvidence = ResearchScope.NeutralText(string.Join(Environment.NewLine, paths));
        var evidenceNote = paths.Length == 0 ? "未返回证据路径。"
            : paths.All(p => File.Exists(p) || Directory.Exists(p)) ? "证据路径已读回。" : "部分证据文件尚未就绪。";
        if (result.AnalysisRun != true || result.Element != "SHELL181" ||
            result.ExecutionMode != "native" && (result.ExecutionMode is not null || result.Raw.TryGetProperty("schema", out _)))
        {
            Status = SubmodelNote = "后端尚未给出 SHELL181 求解回执。" + evidenceNote;
            return;
        }
        var rows = result.Summary;
        static string Metric(double? value) => value?.ToString("G6", CultureInfo.InvariantCulture) ?? "—";
        static string? Detail(M4JointSummary x)
        {
            var parts = new[] { x.GoverningPath is { } path ? "控制路径 " + path : null, x.SpectrumAssumption };
            var text = string.Join(Environment.NewLine, parts.Where(s => !string.IsNullOrWhiteSpace(s)));
            return text.Length > 0 ? ResearchScope.NeutralText(text) : null;
        }
        JointReadings = rows.Select(x => new JointReading(JointLabel(x.JointKind),
            Metric(x.HotspotMpa), Metric(x.MinerDamage), x.TotalCycles?.ToString("N0", CultureInfo.InvariantCulture) ?? "—",
            Detail(x))).ToArray();
        var stress = rows.Count(x => x.HotspotMpa.HasValue);
        var damage = rows.Count(x => x.MinerDamage.HasValue);
        Status = SubmodelNote = $"SHELL181 · 热点应力 {stress}/3 · Miner 损伤 {damage}/3。" +
            (stress < 3 || damage < 3 ? "— 表示未返回。" : "") + evidenceNote;
        if (damage > 0) SubmodelNote += "\n损伤仅对应本次载荷谱，供研究筛查。";
        if (result.ExcludedJoints is { Length: > 0 } excluded)
            SubmodelNote += "\n" + ResearchScope.NeutralText(string.Join("\n", excluded.Select(x =>
                $"未复核 · {x.JointId}　{x.Reason ?? "未说明原因"}")));
        else if (result.CoverageComplete == false) SubmodelNote += "\n本次复核未覆盖全部节点。";
    }

    private static string JointLabel(string kind) => kind switch
    {
        "haunched_fishbelly_root_portal" => "变高度根部门架",
        "spatial_xz_portal_stay_node" => "空间门架斜撑",
        "dfm_bolted_splice_flange" => "分段螺栓拼接法兰",
        _ => ResearchScope.NeutralText(kind)
    };
}
