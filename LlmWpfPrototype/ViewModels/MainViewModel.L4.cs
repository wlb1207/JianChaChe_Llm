using System.IO;
using System.Text.Json;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    public L4WorkbenchViewModel L4 { get; } = new();
    public AsyncRelayCommand OpenSectionL4Command { get; private set; } = null!;
    private CancellationTokenSource? _supportQuery;
    private Task _supportUpdate = Task.CompletedTask;
    private string _supportKey = "", _supportError = "";
    public CadSupportDomainVerdict? CsCadSupportVerdict { get; private set; }
    public bool CsRoutesToL4 => CsNeedsProfile || CsFrozenLayout.NeedsL4;
    private bool CsCanCompileL4 => !CsEstimatedReference && !CsFrozenLayout.CustomAngleMode &&
        CsRoutesToL4 && CsCadSupportVerdict?.SupportedBySwCompiler == true && !L4.Busy;
    public string CsAnalysisLabel => CsRoutesToL4 ? "L4 逐工况校核" : "ANSYS 变节数实算";
    public string CsRepairLabel => CsRoutesToL4 ? "调整 L4 偏好" : "跨层归因与修正";
    public string CsCadLabel => CsRoutesToL4 ? "编译 CAD 清单" : "重建当前三维副本";
    public string CsL4SupportText => CsFrozenLayout.CustomAngleMode
        ? "连续自定义倾角仅支持概念静力复核。请恢复锁定倾角后再核验所选腹杆。"
        : !CsRoutesToL4 ? "支持标准断面、矢量 PDF、DXF 和闭合多段线，可在 L4 中核验 2 至 4 轨方案。"
        : CsCadSupportVerdict?.Explanation ?? (_supportError.Length > 0 ? _supportError : "正在核对 CAD 编译范围…");

    private void NotifySupport()
    {
        foreach (var name in new[] { nameof(CsCadSupportVerdict), nameof(CsRoutesToL4),
            nameof(CsCanRunSectionAnalysis), nameof(CsCanRunCadRebuild), nameof(CsCanRunCrossLayerRepair),
            nameof(CsAnalysisLabel), nameof(CsRepairLabel), nameof(CsCadLabel), nameof(CsStep3ActionHint),
            nameof(CsL4SupportText), nameof(CsEvidenceScope), nameof(CsAngleSemanticText), nameof(CsFaultLayerBadge) })
            OnPropertyChanged(name);
    }

    // Only reuse an assessment for an identical layout AND material assignment.
    // Waiting for a previous process must never authorize the newly selected layout.
    public Task RefreshSectionSupportAsync()
    {
        var layout = CsFrozenLayout;
        var state = SectionMaterials();
        var zones = M4SectionAdapter.Zones(state.TrussMaterialCode, state.PortalMaterialCode,
            state.EffectivePlateMaterialCode);
        var key = JsonSerializer.Serialize(new { layout, zones, CsNeedsProfile });
        if (key == _supportKey && (_supportError.Length == 0 || !_supportUpdate.IsCompleted))
            return _supportUpdate;
        _supportKey = key;
        _supportQuery?.Cancel();
        _supportError = "";
        CsCadSupportVerdict = null;
        _supportUpdate = CsRoutesToL4 || layout.CustomAngleMode
            ? ResolveSupportAsync(layout, zones, _supportQuery = new CancellationTokenSource())
            : Task.CompletedTask;
        NotifySupport();
        return _supportUpdate;
    }

    private async Task ResolveSupportAsync(CrossSectionLayout layout, Dictionary<string, string> zones,
        CancellationTokenSource pending)
    {
        try
        {
            await Task.Delay(150, pending.Token);
            var current = await layout.AssessAsync(zones, pending.Token);
            if (!pending.IsCancellationRequested) CsCadSupportVerdict = current;
        }
        catch (OperationCanceledException) when (pending.IsCancellationRequested) { }
        catch (Exception ex)
        {
            if (!pending.IsCancellationRequested) _supportError = "编译范围核验未完成。" + ex.Message;
        }
        finally
        {
            if (ReferenceEquals(_supportQuery, pending))
            {
                _supportQuery = null;
                NotifySupport();
            }
            pending.Dispose();
        }
    }

    private async Task OpenL4FromCanvasAsync(bool compileCad = false, bool calculate = false)
    {
        if (IsCrossSectionBusy || L4.Busy) return;
        var owner = CurrentConversationTaskKey;
        var layout = CsFrozenLayout;
        if (layout.CustomAngleMode || CsEstimatedReference)
        {
            PostSectionMessage(CsEstimatedReference ? CsEstimatedWarning : CsL4SupportText);
            return;
        }
        IsCrossSectionBusy = true;
        try
        {
            await RefreshSectionSupportAsync();
            if (layout != CsFrozenLayout || owner != CurrentConversationTaskKey || CsEstimatedReference) return;
            if (CsRoutesToL4 && !CsCanCompileL4)
            {
                CsCadStatusText = CsL4SupportText;
                PostSectionMessage(CsL4SupportText);
                return;
            }
            double[][]? polygon = null;
            double[][][]? obstacles = null;
            if (CsNeedsProfile)
            {
                var contours = ImportedContours;
                if (contours.Count != 1 || _drawing?["pending"]?.GetValue<int>() > 0)
                {
                    L4.RequestContour("当前图纸缺少唯一完整的外轮廓。请载入一个闭合断面，障碍物单独标注。");
                    return;
                }
                polygon = contours[0].Select(p => new[] { p.X, p.Y }).ToArray();
                if ((_drawing?["outline"]?["obstacles"] ?? _drawing?["obstacles"]) is { } polygons)
                    obstacles = M4ObstaclePolygonsConverter.FromElement(JsonSerializer.SerializeToElement(polygons));
            }
            var state = SectionMaterials();
            var zones = M4SectionAdapter.Zones(state.TrussMaterialCode, state.PortalMaterialCode,
                state.EffectivePlateMaterialCode);
            var request = M4SectionAdapter.Create(BuildBridgeInputFromFields(), layout, zones,
                state.WindPressurePa, polygon, obstacles);
            await L4.FromCanvasAsync(request, compileCad, calculate);
            if (layout != CsFrozenLayout || owner != CurrentConversationTaskKey) return;
            if (compileCad) CsCadStatusText = L4.Status;
            else if (calculate) CsApdlStatusText = L4.Status;
        }
        catch (Exception ex) when (ex is InvalidDataException or JsonException or ArgumentException or InvalidOperationException)
        {
            PostSectionMessage("请核对画布输入。" + ex.Message);
        }
        finally { IsCrossSectionBusy = false; }
    }
}
