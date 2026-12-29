using System.IO;
using System.Text.Json;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Design;

/// <summary>Transfer the actual survey. Never promote a mother-model solid to an L4 result.</summary>
internal static class M4SectionAdapter
{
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
        if (contour is null)
        {
            if (bridge.WalkwayToSoffitMm is null || bridge.BottomWidthMm is null ||
                bridge.GirderHeightMm is null || (!bridge.IsStreamlinedBox && bridge.WebTopWidthMm is null))
                throw new InvalidDataException("请补全断面尺寸，或直接在 L4 中载入 DXF。");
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
            RailSeatsMm = bridge.RailGaugeMm is double gauge ? [center - gauge / 2, center + gauge / 2] : null,
            BraceTopology = layout.BraceTopology == "standard" ? "pratt" : layout.BraceTopology,
            CustomAngleMode = layout.CustomAngleMode, MaterialZones = zones, WindPa = wind,
            RatedKn = Math.Max(load, 15), OperatingLoadKn = load
        };
    }
}
