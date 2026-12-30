using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows.Media;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class L4WorkbenchViewModel
{
    private M4SectionDraft? _draft;
    private M4SectionPreview? _sealedPreview;
    private string _fileName = "", _soffitClearance = "", _draftIssue = "";
    private int? _obstacleCount;
    private bool _obstaclesEdited;
    public AsyncRelayCommand LoadBoxSampleCommand { get; }
    public AsyncRelayCommand LoadRibSampleCommand { get; }
    private bool ObstacleCountMismatch => !_obstaclesEdited && _draft?.ObstacleCount is { } count &&
        (_draft.Obstacles?.Length ?? 0) != count;

    public string DrawingName => _fileName.Length > 0 ? _fileName : _draft?.ParseMode == "画布测绘" ? "当前画布" :
        HasDraftFields ? "人工录入断面" : "请选择断面文件";
    public bool NeedsConfirmation => _draft is not null || Section is "PDF 文件" or "DXF 文件" or "CSV 测点" or "断面 JSON";
    public bool IsStandardEntry => !NeedsConfirmation;
    public bool HasDraftFields => _draft is { RequiresManualPolygon: false };
    public bool CanEnterManually => NeedsConfirmation && !HasDraftFields;
    public bool CanConfirmSection => Idle && CanReviewDraft;
    private bool CanReviewDraft => HasDraftFields && _draftIssue.Length == 0;
    public string ParseMode => _draft?.ParseMode ?? "等待读取";
    public string SoffitClearance { get => _soffitClearance; set => Input(ref _soffitClearance, value); }
    public string ClearanceLabel => _draft is { UsesClearanceMinimum: true } && RequestedClearanceIsMinimum()
        ? "梁底净空 (mm) · 引擎下限，需核实" : "梁底净空 (mm)";
    public string ObstacleCountText => _draft?.ObstacleCount is int detected && detected != _obstacleCount
        ? $"识别 {detected} 处障碍 · 当前 {_obstacleCount ?? 0} 处 (mm)"
        : _obstacleCount is int count ? $"障碍物 {count} 处 · 多边形坐标 (mm)" : "障碍物多边形 (mm)";
    public string ConfirmationNote => _draft switch
    {
        null when _fileName.Length > 0 => Busy ? "正在识别断面，请稍候。" : "未取得可用断面。请核对文件，或手动录入闭合轮廓。",
        null => "请先导入图纸或测点。未确认前不会启动设计。",
        { ParseMode: M4SectionAdapter.RasterOnly } => "此 PDF 仅含扫描图，无法提取矢量轮廓。请手动输入闭合多边形，或改用矢量 PDF / DXF。",
        { RequiresManualPolygon: true } => "未识别到可用的闭合轮廓，请手动输入桥体与障碍物多边形。",
        _ when string.IsNullOrWhiteSpace(Polyline) => "请手动录入桥体闭合轮廓，按毫米填写至少三个 [x,y] 顶点。",
        _ when string.IsNullOrWhiteSpace(Obstacles) => "请补全障碍物多边形，确认无障碍时填写 []。",
        _ when _draftIssue.Length > 0 => _draftIssue,
        _ when HasDesign => "本次设计已使用确认的断面。修改参数后需重新确认。",
        _ => "请按图纸核对比例、梁底净空、轨位和障碍物。确认后才会启动搜索。"
    };

    private async Task LoadSampleAsync(string fileName, string? sampleDirectory)
    {
        if (Busy) return;
        try
        {
            var path = FindSample(fileName, sampleDirectory);
            if (path is null)
            {
                Status = $"示例断面尚未就绪，请将 {fileName} 放入主仓 docs/l4_wave2/sample_sections/，或选择“导入断面”。";
                return;
            }
            await ImportSectionFileAsync(path, sample: true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidOperationException)
        {
            Status = "暂时无法读取示例断面，请核对 E 盘路径，或选择“导入断面”。";
        }
    }

    private static string? FindSample(string fileName, string? directory)
    {
        static string Samples(string root) => Path.Combine(root, "docs", "l4_wave2", "sample_sections");
        string? Existing(string folder)
        {
            var file = Path.Combine(folder, fileName);
            return AppPaths.IsWorkPath(file) && File.Exists(file) ? file : null;
        }
        if (directory is not null) return Existing(directory);
        if (AppPaths.RepositoryRoot is { } repo && Existing(Samples(repo)) is { } local) return local;

        // An isolated build may predate the samples. Accept only one matching main checkout.
        const string parent = @"E:\反力架\反力架";
        if (!Directory.Exists(parent)) return null;
        var matches = Directory.EnumerateDirectories(parent, "*v2")
            .Where(root => AppPaths.IsWorkPath(root) && Directory.Exists(Path.Combine(root, "IntelligentDesignEngine"))
                && File.Exists(Path.Combine(root, "LlmWpfPrototype", "LlmWpfPrototype.csproj")))
            .Select(root => Existing(Samples(root))).Where(file => file is not null).Take(2).ToArray();
        return matches.Length == 1 ? matches[0] : null;
    }

    public Task ImportSectionFileAsync(string path) => ImportSectionFileAsync(path, sample: false);

    private async Task ImportSectionFileAsync(string path, bool sample)
    {
        if (Busy) return;
        IsOpen = true;
        if (_draft is not null || _fileName.Length > 0) SectionName = "";
        ClearDraft();
        Section = M4SectionAdapter.FileType(path) ?? throw new InvalidDataException("不支持的断面文件类型。");
        _fileName = ResearchScope.NeutralText(Path.GetFileName(path));
        await RunAsync("识别断面草稿", async ct =>
        {
            var hints = new M4DesignRequest(Section == "DXF 文件" ? Number(Span, "跨度") : 0, Rails)
            {
                Name = string.IsNullOrWhiteSpace(SectionName) ? FormattableString.Invariant($"检查车 {Span} m")
                    : ResearchScope.NeutralText(SectionName.Trim())
            };
            var (draft, preview) = await M4SectionAdapter.ImportAsync(_service, path, hints, Output("section"), ct);
            ct.ThrowIfCancellationRequested();
            // L4-PDF-DRAFT-1 provides the measured outer polygon but may omit span and clearance.
            // Only the two examples use deck width as the proposed span. The displayed access
            // minimum is not a measurement and RequestedClearance() will not send it as one.
            if (sample && !draft.RequiresManualPolygon && draft.Polyline is { Length: >= 3 } points &&
                points.All(p => p is { Length: 2 } && double.IsFinite(p[0])))
            {
                draft = draft with
                {
                    SpanM = draft.SpanM ?? (points.Max(p => p[0]) - points.Min(p => p[0])) / 1000d,
                    SoffitClearanceMm = draft.SoffitClearanceMm ?? M4SectionAdapter.StandingHeightMm,
                    UsesClearanceMinimum = draft.UsesClearanceMinimum || draft.SoffitClearanceMm is null
                };
            }
            ApplyDraft(draft, preview);
            Status = sample && CanReviewDraft ? "示例断面已载入。请核对横向跨度、净空和轨位后再确认。"
                : ConfirmationNote;
        });
    }

    private void StartManualEntry()
    {
        ApplyDraft(new M4SectionDraft { ParseMode = "手动录入" });
        Status = "请按毫米录入闭合轮廓、轨位和障碍物，核对跨度及梁底净空后确认。";
    }

    private void ClearPreview()
    {
        _sealedPreview = null;
        _sectionNote = _previewPath = "";
        SectionShape = ObstacleShape = SeatShape = Geometry.Empty;
    }

    private void ClearDraft()
    {
        _draft = null;
        _fileName = _soffitClearance = _polyline = _railSeats = _draftIssue = "";
        _obstacles = "[]";
        _obstacleCount = null;
        ClearPreview();
        ResetDesign();
        NotifyDraftFields();
    }

    private void NotifyDraftFields()
    {
        foreach (var name in new[] { nameof(Span), nameof(Rails), nameof(Polyline), nameof(Obstacles),
                     nameof(RailSeats), nameof(SoffitClearance) })
            OnPropertyChanged(name);
    }

    private void ApplyDraft(M4SectionDraft draft, M4SectionPreview? preview = null)
    {
        ClearPreview();
        ResetDesign();
        _draft = draft;
        _span = draft.SpanM?.ToString("G", CultureInfo.InvariantCulture) ?? "";
        if (draft.RailCount is { } rails) _rails = rails;
        _soffitClearance = draft.SoffitClearanceMm?.ToString("G", CultureInfo.InvariantCulture) ?? "";
        _polyline = draft.Polyline is null ? "" : JsonSerializer.Serialize(draft.Polyline);
        _railSeats = draft.RailSeatsMm is null ? "" : JsonSerializer.Serialize(draft.RailSeatsMm);
        _obstaclesEdited = false;
        _obstacles = draft.ObstacleCount > 0 && draft.Obstacles is not { Length: > 0 }
            ? "" : JsonSerializer.Serialize(draft.Obstacles ?? []);
        NotifyDraftFields();
        RefreshDraft();
        if (_draftIssue.Length == 0 && preview is not null && M4SectionAdapter.MatchesEnvelope(preview.Envelope, draft))
        {
            _sealedPreview = preview;
            _previewPath = preview.Paths?.GetValueOrDefault("overlay_svg") ?? "";
        }
        Notify();
    }

    private bool RequestedClearanceIsMinimum() =>
        double.TryParse(SoffitClearance, NumberStyles.Float, CultureInfo.InvariantCulture, out var h) &&
        _draft?.SoffitClearanceMm == h;

    private double? RequestedClearance() =>
        string.IsNullOrWhiteSpace(SoffitClearance) || (_draft is { UsesClearanceMinimum: true } && RequestedClearanceIsMinimum())
            ? null : Number(SoffitClearance, "梁底净空");

    private M4SectionDraft EditedDraft()
    {
        if (!HasDraftFields) throw new InvalidDataException(ConfirmationNote);
        if (ObstacleCountMismatch)
            throw new InvalidDataException("障碍物数量与返回的多边形不一致。请对照图纸核对并修正坐标。");
        var edited = _draft! with
        {
            SpanM = Number(Span, "跨度"), RailCount = Rails,
            SoffitClearanceMm = Number(SoffitClearance, "梁底净空"),
            RailSeatsMm = Read<double[]>(RailSeats, "轨位"),
            Polyline = Read<double[][]>(Polyline, "轮廓"),
            Obstacles = Read<double[][][]>(Obstacles, "障碍物")
        };
        M4SectionAdapter.ValidateDraft(edited);
        return edited;
    }

    private void RefreshDraft()
    {
        _draftIssue = "";
        _obstacleCount = _draft?.Obstacles?.Length;
        if (!HasDraftFields) return;
        try
        {
            _obstacleCount = Read<double[][][]>(Obstacles, "障碍物").Length;
            var edited = EditedDraft();
            DrawSection(edited.Polyline!, edited.Obstacles!, edited.RailSeatsMm!);
        }
        catch (InvalidDataException ex) { _draftIssue = ex.Message; }
    }

    private async Task PreviewDraftAsync(CancellationToken ct)
    {
        if (!HasDraftFields) throw new InvalidDataException(ConfirmationNote);
        if (ObstacleCountMismatch || string.IsNullOrWhiteSpace(Obstacles))
            throw new InvalidDataException("请先补全识别出的障碍物多边形。确认无障碍时填写 []。");
        var request = Request();
        var preview = await _service.ParseDxfAsync(request, Output("section"), ct);
        ct.ThrowIfCancellationRequested();
        var checkedDraft = M4SectionAdapter.ReadDraft(preview.Raw, ParseMode);
        if (!checkedDraft.RequiresManualPolygon && request.SoffitClearanceMm is { } clearance &&
            checkedDraft.SoffitClearanceMm != clearance)
            throw new InvalidDataException("引擎未按录入值返回梁底净空，已保留原输入。请核对净空与引擎版本。");
        ApplyDraft(checkedDraft, preview);
        Status = ConfirmationNote;
    }

    private async Task ConfirmAndDesignAsync(CancellationToken ct)
    {
        // Approval is local to this click. No previous approval survives an edit or an import.
        var edited = EditedDraft();
        var request = Request();
        ResetDesign();
        Notify();
        var preview = _sealedPreview ?? await _service.ParseDxfAsync(request, Output("section"), ct);
        ct.ThrowIfCancellationRequested();
        if (!M4SectionAdapter.MatchesEnvelope(preview.Envelope, edited))
        {
            var revised = M4SectionAdapter.ReadDraft(preview.Raw, ParseMode);
            if (request.SoffitClearanceMm is { } h && revised.UsesClearanceMinimum && h != revised.SoffitClearanceMm)
                throw new InvalidDataException("引擎未封存录入的梁底净空，搜索已停止。请核对净空与引擎版本。");
            ApplyDraft(revised, preview);
            Status = revised.RequiresManualPolygon ? ConfirmationNote :
                "校验后的断面与确认内容不一致或缺少封存信息，搜索已停止。请核对后重新确认。";
            return;
        }
        _sealedPreview = preview;
        _previewPath = preview.Paths?.GetValueOrDefault("overlay_svg") ?? "";
        await SearchAsync(request with { RequiresConfirmation = false }, preview, ct);
    }
}
