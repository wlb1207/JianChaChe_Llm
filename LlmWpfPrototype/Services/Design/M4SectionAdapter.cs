using System.Globalization;
using System.IO;
using System.Text.Json;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

/// <summary>Transfer the actual survey. Never promote a mother-model solid to an L4 result.</summary>
internal static class M4SectionAdapter
{
    public const string FileFilter = "断面图与测点|*.pdf;*.dxf;*.csv;*.json|矢量 PDF|*.pdf|DXF 断面|*.dxf|测点 CSV|*.csv|断面 JSON|*.json";
    public const string RasterOnly = "RASTER_ONLY_MANUAL_REQUIRED";
    public const string ManualPolygon = "MANUAL_POLYGON_REQUIRED";
    internal const double StandingHeightMm = 1800; // UniversalDesignRequest.soffit_clearance_mm lower bound
    public static string? FileType(string path) => Path.GetExtension(path).ToLowerInvariant() switch
    {
        ".pdf" => "PDF 文件", ".dxf" => "DXF 文件", ".csv" => "CSV 测点", ".json" => "断面 JSON", _ => null
    };

    public static string? ManualReason(JsonElement value)
    {
        if (value.ValueKind == JsonValueKind.String)
        {
            var text = value.GetString()!;
            if (text.Contains(RasterOnly, StringComparison.OrdinalIgnoreCase) ||
                text.Equals("RASTER_ONLY", StringComparison.OrdinalIgnoreCase)) return RasterOnly;
            if (text.Contains("MANUAL_REQUIRED", StringComparison.OrdinalIgnoreCase) ||
                text.Contains("MANUAL_POLYGON", StringComparison.OrdinalIgnoreCase) ||
                text.Contains("MANUAL_INPUT_REQUIRED", StringComparison.OrdinalIgnoreCase)) return ManualPolygon;
        }
        if (value.ValueKind != JsonValueKind.Object) return null;
        foreach (var key in new[] { "parse_mode", "status", "code", "error_code", "error_type", "error",
                     "reason", "message", "pdf_section_draft", "dxf_section_draft", "section_draft" })
            if (value.TryGetProperty(key, out var child) && ManualReason(child) is { } reason) return reason;
        foreach (var key in new[] { "requires_manual_polygon", "manual_polygon_required", "manual_required",
                     "needs_manual_polygon", "requires_manual_input", "needs_manual_input" })
            if (value.TryGetProperty(key, out var field) && field.ValueKind == JsonValueKind.True) return ManualPolygon;
        return null;
    }

    public static async Task<(M4SectionDraft Draft, M4SectionPreview? Preview)> ImportAsync(
        M4FacadeBridgeService service, string path, M4DesignRequest hints, string outputDir, CancellationToken ct)
    {
        var file = new FileInfo(path);
        if (!file.Exists) throw new InvalidDataException("断面文件不存在，请重新选择。");
        var extension = file.Extension.ToLowerInvariant();
        if (extension is ".pdf" or ".dxf")
        {
            var preview = extension == ".pdf"
                ? await service.ParsePdfAsync(file.FullName, outputDir, ct)
                : await service.ParseDxfAsync(hints with { DxfPath = file.FullName }, outputDir, ct);
            return (ReadDraft(preview.Raw, extension == ".pdf" ? "PDF" : "DXF"), preview);
        }
        if (file.Length > 16_000_000) throw new InvalidDataException("请单独导出断面数据，文件限 16 MB。");
        var text = await File.ReadAllTextAsync(file.FullName, ct);
        if (extension == ".json")
        {
            using var doc = JsonDocument.Parse(text);
            M4FacadeBridgeService.RejectReleaseFlags(doc.RootElement);
            // Treat the file only as user input. Never trust its paths, approval flags or seal.
            return (ReadDraft(doc.RootElement, "JSON"), null);
        }
        if (extension != ".csv") throw new InvalidDataException("请选择 PDF、DXF、CSV 或 JSON 断面文件。");
        using var lines = new StringReader(text);
        var header = lines.ReadLine()?.Trim().ToLowerInvariant();
        if (header is "x_mm,y_mm" or "x,y")
        {
            var points = new List<double[]>();
            while (lines.ReadLine() is { } line)
            {
                if (string.IsNullOrWhiteSpace(line)) continue;
                var pair = line.Split(',');
                if (pair.Length != 2 || !double.TryParse(pair[0], NumberStyles.Float, CultureInfo.InvariantCulture, out var x) ||
                    !double.TryParse(pair[1], NumberStyles.Float, CultureInfo.InvariantCulture, out var y))
                    throw new InvalidDataException($"请核对 CSV 第 {points.Count + 2} 行的毫米坐标。");
                points.Add([x, y]);
            }
            return (new M4SectionDraft { ParseMode = "CSV · mm", Polyline = points.ToArray() }, null);
        }
        // Preserve the existing two-sided, unit-aware survey exchange.
        var profile = await CrossSectionEnvelopeService.ImportProfileAsync(text, extension);
        ct.ThrowIfCancellationRequested();
        return (ReadDraft(JsonSerializer.SerializeToElement(profile), "CSV"), null);
    }

    public static M4SectionDraft ReadDraft(JsonElement root, string source)
    {
        if (ManualReason(root) is { } reason) return new() { ParseMode = reason, RequiresManualPolygon = true };
        if (root.ValueKind != JsonValueKind.Object) throw new InvalidDataException("断面需要包含坐标的 JSON 对象。");
        var draft = Property(root, "pdf_section_draft", "dxf_section_draft", "section_draft", "proposed_envelope");
        var envelope = Property(root, "envelope");
        if (envelope.ValueKind != JsonValueKind.Object) envelope = Property(draft, "envelope");
        var outline = Property(root, "outline");
        JsonElement Pick(params string[] names)
        {
            foreach (var node in new[] { draft, root, envelope, outline })
                if (Property(node, names) is { ValueKind: not JsonValueKind.Undefined } found) return found;
            return default;
        }
        static T? Read<T>(JsonElement element) => element.ValueKind == JsonValueKind.Undefined
            ? default : element.Deserialize<T>();
        var clearance = Pick("soffit_clearance_mm", "walkway_to_soffit_mm");
        var minimum = Property(Pick("vertical_clearance_mm"), "min");
        var rails = Pick("rails");
        var seats = Read<double[]>(Pick("rail_seats_mm", "rail_positions_mm", "rail_markers_x_mm")) ??
            (rails.ValueKind == JsonValueKind.Array ? rails.Deserialize<double[]>() : null);
        var obstacles = Pick("obstacles", "obstacles_mm", "obstacle_polygons", "obstacle_polygons_mm");
        var profile = Pick("polyline", "deck_polygon_mm", "polyline_mm", "polygon_mm", "contour_mm");
        var contour = profile.ValueKind == JsonValueKind.Array ? profile.Deserialize<double[][]>()
            : OutlinePolygon(outline);
        return new()
        {
            ParseMode = ResearchScope.NeutralText(Read<string>(Pick("parse_mode")) ?? source),
            SpanM = Read<double?>(Pick("span_m")) ?? Read<double?>(Pick("deck_total_width_mm")) / 1000,
            RailCount = Read<int?>(Pick("rail_count")) ?? (rails.ValueKind == JsonValueKind.Number ? rails.GetInt32() : seats?.Length),
            RailSeatsMm = seats, Polyline = contour,
            SoffitClearanceMm = Read<double?>(clearance) ?? Read<double?>(minimum),
            UsesClearanceMinimum = clearance.ValueKind == JsonValueKind.Undefined && minimum.ValueKind == JsonValueKind.Number,
            ObstacleCount = Read<int?>(Pick("obstacle_count")),
            Obstacles = obstacles.ValueKind == JsonValueKind.Undefined ? null : M4ObstaclePolygonsConverter.FromElement(obstacles)
        };
    }

    private static JsonElement Property(JsonElement obj, params string[] names)
    {
        if (obj.ValueKind == JsonValueKind.Object)
            foreach (var name in names)
                if (obj.TryGetProperty(name, out var field) && field.ValueKind != JsonValueKind.Null) return field;
        return default;
    }

    private static double[][]? OutlinePolygon(JsonElement outline)
    {
        if (Property(outline, "contours") is { ValueKind: JsonValueKind.Array } loops)
        {
            if (loops.GetArrayLength() != 1) throw new InvalidDataException("L4 需一个完整桥体外轮廓，请单独导出或手动录入。");
            return loops[0].GetProperty("vertices_mm").Deserialize<double[][]>();
        }
        if (Property(outline, "left") is not { ValueKind: JsonValueKind.Array } left ||
            Property(outline, "right") is not { ValueKind: JsonValueKind.Array } right ||
            Property(outline, "deck_edges_mm") is not { ValueKind: JsonValueKind.Array } deck) return null;
        var a = left.EnumerateArray().Select(p => new[] { -p[0].GetDouble(), p[1].GetDouble() }).Reverse().ToArray();
        var b = right.EnumerateArray().Select(p => new[] { p[0].GetDouble(), p[1].GetDouble() }).ToArray();
        if (a.Length < 2 || b.Length < 2 || deck.GetArrayLength() != 2) throw new InvalidDataException("请补全两侧轮廓与桥缘标高。");
        return [.. a, .. b.Skip(1), [b[^1][0], deck[1].GetDouble()], [a[0][0], deck[0].GetDouble()]];
    }

    public static void ValidateDraft(M4SectionDraft draft)
    {
        if (draft.RequiresManualPolygon || draft.ParseMode is RasterOnly or ManualPolygon)
            throw new InvalidDataException("识别结果需要手动输入闭合轮廓，不能直接启动设计。");
        if (draft.SpanM is not (>= 15 and <= 50)) throw new InvalidDataException("跨度须在 15 至 50 m 之间。");
        if (draft.SoffitClearanceMm is not double h || !double.IsFinite(h) || h < StandingHeightMm)
            throw new InvalidDataException($"梁底净空须满足引擎下限 {StandingHeightMm} mm。请按图纸核实。");
        if (draft.RailCount is not (2 or 3 or 4) || draft.RailSeatsMm is not { } seats ||
            seats.Length != draft.RailCount || !seats.All(double.IsFinite) || !seats.Zip(seats.Skip(1)).All(p => p.First < p.Second))
            throw new InvalidDataException("请按从左到右的顺序填写与轨道数一致的 2、3 或 4 个轨位。");
        ValidatePolygon(draft.Polyline, "桥体轮廓");
        if (draft.Obstacles is null) throw new InvalidDataException("请核对障碍物多边形。无障碍时填写 []。");
        foreach (var polygon in draft.Obstacles) ValidatePolygon(polygon, "障碍物");
    }

    public static string? Seal(JsonElement env) =>
        env.ValueKind == JsonValueKind.Object &&
        env.TryGetProperty("engineering_release", out var flag) && flag.ValueKind == JsonValueKind.False &&
        env.TryGetProperty("interface_lock", out var locked) && locked.ValueKind == JsonValueKind.True &&
        env.TryGetProperty("envelope_sha256", out var field) && field.ValueKind == JsonValueKind.String &&
        field.GetString() is { Length: 64 } hash && hash.All(Uri.IsHexDigit) ? hash : null;

    public static bool MatchesEnvelope(JsonElement env, M4SectionDraft draft)
    {
        if (Seal(env) is null || draft.RequiresManualPolygon) return false;
        var actual = ReadDraft(env, "L4");
        return actual.SpanM == draft.SpanM && actual.RailCount == draft.RailCount &&
               actual.SoffitClearanceMm == draft.SoffitClearanceMm &&
               actual.RailSeatsMm is not null && draft.RailSeatsMm is not null &&
               actual.RailSeatsMm.SequenceEqual(draft.RailSeatsMm) &&
               JsonSerializer.Serialize(actual.Polyline) == JsonSerializer.Serialize(draft.Polyline) &&
               JsonSerializer.Serialize(actual.Obstacles ?? []) == JsonSerializer.Serialize(draft.Obstacles ?? []);
    }

    public static void RequireSameEnvelope(JsonElement expected, JsonElement returned)
    {
        if (Seal(expected) is not { } hash || Seal(returned) != hash || !MatchesEnvelope(returned, ReadDraft(expected, "L4")))
            throw new InvalidDataException("回执断面与本次确认的断面不一致，未采用该结果。请重新核对图纸。");
    }

    private static void ValidatePolygon(double[][]? polygon, string name)
    {
        if (polygon is not { Length: >= 3 and <= 10000 } || polygon.Any(p => p is not { Length: 2 } || !p.All(double.IsFinite)))
            throw new InvalidDataException($"{name}需 3 至 10000 个有效的 [x,y] 坐标点。");
        double area = 0;
        for (var i = 0; i < polygon.Length; i++)
        {
            var a = polygon[i];
            var b = polygon[(i + 1) % polygon.Length];
            area += a[0] * b[1] - a[1] * b[0];
        }
        if (!double.IsFinite(area) || area == 0) throw new InvalidDataException($"{name}不能退化为直线或零面积。");
    }

    public static Dictionary<string, string> Zones(string truss, string portal, string deck) => new()
    {
        ["root_truss"] = truss, ["mid_truss"] = truss, ["outer_truss"] = truss,
        ["portal"] = portal, ["deck_walkway"] = deck
    };

    public static Dictionary<string, string>? FrozenZones(JsonElement file) =>
        file.TryGetProperty("material_profile", out var materials)
            ? Zones(materials.GetProperty("truss").GetString()!, materials.GetProperty("portal").GetString()!,
                materials.GetProperty("plate").GetString()!) : null;

    public static M4DesignRequest FromFrozen(JsonElement file, CrossSectionLayout layout)
    {
        var json = file.GetProperty("bridge");
        var bridge = json.Deserialize<BridgeCrossSectionInput>() ?? throw new InvalidDataException("缺少冻结断面。");
        var profile = FrozenZones(file);
        var wind = json.TryGetProperty("wind_q_pa", out var value) ? value.GetDouble() : 125;
        return Create(bridge, layout, profile, wind);
    }

    public static M4DesignRequest Create(BridgeCrossSectionInput bridge, CrossSectionLayout layout,
        IReadOnlyDictionary<string, string>? zones, double wind, double[][]? contour = null,
        double[][][]? obstacles = null)
    {
        if (bridge.DeckTotalWidthMm is not double width || bridge.RatedLoadKn is not double load)
            throw new InvalidDataException("请先确认桥面总宽和作业荷载。");
        var imported = contour is not null;
        if (contour is null)
        {
            if (bridge.WalkwayToSoffitMm is null || bridge.BottomWidthMm is null ||
                bridge.GirderHeightMm is null || (!bridge.IsStreamlinedBox && bridge.WebTopWidthMm is null))
                throw new InvalidDataException("请补全断面尺寸，或直接在 L4 中载入 PDF 或 DXF。");
            var half = CrossSectionEnvelopeService.BuildBridgeHalfPolygon(bridge).Polygon
                .Where(p => p.S > 0).ToArray();
            var datum = bridge.WalkwayToSoffitMm.Value;
            contour = half.Select(p => new[] { p.S, p.Y - datum })
                .Concat(half.Reverse().Select(p => new[] { -p.S, p.Y - datum })).ToArray();
        }
        var center = (contour.Min(p => p[0]) + contour.Max(p => p[0])) / 2;
        return new M4DesignRequest(width / 1000, 2)
        {
            Name = "画布断面", Polyline = contour, Obstacles = obstacles,
            RequiresConfirmation = imported, SoffitClearanceMm = imported ? bridge.WalkwayToSoffitMm : null,
            RailSeatsMm = bridge.RailGaugeMm is double gauge ? [center - gauge / 2, center + gauge / 2] : null,
            BraceTopology = layout.BraceTopology == "standard" ? "pratt" : layout.BraceTopology,
            CustomAngleMode = layout.CustomAngleMode, MaterialZones = zones, WindPa = wind,
            RatedKn = Math.Max(load, 15), OperatingLoadKn = load
        };
    }
}
