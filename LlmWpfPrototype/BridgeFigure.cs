using System.Globalization;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Media;
using Point = System.Windows.Point;
using Pen = System.Windows.Media.Pen;
using Brush = System.Windows.Media.Brush;
using Color = System.Windows.Media.Color;
using Typeface = System.Windows.Media.Typeface;
using FontFamily = System.Windows.Media.FontFamily;

namespace LlmWpfPrototype;

/// <summary>
/// Engineering-grade monochrome 2D cross-section renderer faithful to the real SolidWorks
/// JC4.2.0 / JC-GD-NG single-level 32° symmetric bridge inspection car side elevation:
/// - Horizontally compensated midspan truss bays with crisp alternating Warren diagonals;
/// - Compact portal masts centered on ±rail/2 with footplate, top clevis lugs and soffit rail hanger;
/// - Strictly parallel 32° inclined arm chords mitered cleanly to midspan & flush to outer tower column;
/// - Strictly vertical (plumb) inclined-arm web posts + single-direction diagonals + parallel stair stringer/rail;
/// - Vertical ladder-frame end towers with horizontal rungs, fixed platform P16, and inward entry flip-plate.
/// </summary>
public sealed class BridgeFigure : FrameworkElement
{
    private JsonNode? _response;
    public void Display(JsonNode? response) { _response = response; InvalidateVisual(); }

    private static double V(JsonNode? node, double fallback = 0) => node?.GetValue<double>() ?? fallback;
    private static Point Pt(JsonNode n, double sign = 1) => new(sign * V(n[0]), V(n[1]));

    private static Brush Ink(string argb)
    {
        var color = (Color)System.Windows.Media.ColorConverter.ConvertFromString(argb);
        var brush = new SolidColorBrush(color);
        brush.Freeze();
        return brush;
    }

    private static Pen MakePen(Brush brush, double width, DashStyle? dash = null)
    {
        var pen = new Pen(brush, width)
        {
            LineJoin = PenLineJoin.Miter,
            StartLineCap = PenLineCap.Flat,
            EndLineCap = PenLineCap.Flat
        };
        if (dash != null) pen.DashStyle = dash;
        pen.Freeze();
        return pen;
    }

    private static List<double> MidspanBays(int n1, double railMm, JsonNode? plan)
    {
        if (plan?["rail_bays_mm"] is JsonArray arr && arr.Count > 0)
        {
            var bays = arr.Select(x => V(x)).ToList();
            if (bays.All(b => b > 100) && Math.Abs(bays.Sum() - railMm) < 1.0)
                return bays;
        }
        var delta = (railMm - 1050.0 * n1) / 2.0;
        var list = new List<double>(n1);
        for (int i = 0; i < n1; i++)
            list.Add(1050.0 + ((i == (n1 - 2) / 2 || i == (n1 + 1) / 2) ? delta : 0.0));
        return list;
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        var w = ActualWidth;
        var h = ActualHeight;
        if (w < 120 || h < 80) return;

        // Restrained monochrome academic-engineering palette (crimson ONLY on violations)
        var paper = Ink("#FFFFFFFF");
        var gridInk = Ink("#FFF1F5F9");
        var axisInk = Ink("#FFCBD5E1");
        var bridgeFill = Ink("#FFEDF2F7");
        var bridgeEdge = Ink("#FF475569");
        var targetEdge = Ink("#FF0F172A");
        var carPrimary = Ink("#FF0F172A");
        var carSecondary = Ink("#FF334155");
        var carWeb = Ink("#FF64748B");
        var dimInk = Ink("#FF475569");
        var dimLine = Ink("#FF94A3B8");
        var refInk = Ink("#FF64748B");
        var alertInk = Ink("#FFB91C1C");
        var alertFill = Ink("#FFFEE2E2");

        var penGrid = MakePen(gridInk, 0.7);
        var penAxis = MakePen(axisInk, 0.85, new DashStyle(new[] { 8.0, 4.0, 2.0, 4.0 }, 0));
        var penBridge = MakePen(bridgeEdge, 1.2);
        var penTarget = MakePen(targetEdge, 2.0);
        var penChord = MakePen(carPrimary, 1.85);
        var penSubChord = MakePen(carSecondary, 1.15);
        var penPost = MakePen(carSecondary, 1.0);
        var penWeb = MakePen(carWeb, 0.85);
        var penStringer = MakePen(carSecondary, 0.9);
        var penDeck = MakePen(carPrimary, 1.9);
        var penDim = MakePen(dimLine, 0.85);
        var penTick = MakePen(dimInk, 0.95);
        var penReach = MakePen(refInk, 0.9, new DashStyle(new[] { 5.0, 3.5 }, 0));
        var penLanding = MakePen(refInk, 0.9, new DashStyle(new[] { 2.0, 3.0 }, 0));
        var penAlertFill = MakePen(alertInk, 1.0, new DashStyle(new[] { 4.0, 3.0 }, 0));

        void Label(string s, double x, double y, Brush color, double size = 11.2, FontWeight? weight = null)
        {
            var ft = new FormattedText(s, CultureInfo.CurrentCulture, System.Windows.FlowDirection.LeftToRight,
                new Typeface(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal, weight ?? FontWeights.Normal, FontStretches.Normal),
                size, color, VisualTreeHelper.GetDpi(this).PixelsPerDip);
            var p = new Point(Math.Clamp(x - ft.Width / 2, 4, Math.Max(4, w - ft.Width - 4)), y - ft.Height / 2);
            dc.DrawRoundedRectangle(paper, null, new Rect(p.X - 3, p.Y - 1, ft.Width + 6, ft.Height + 2), 2, 2);
            dc.DrawText(ft, p);
        }

        dc.DrawRoundedRectangle(paper, null, new Rect(0, 0, w, h), 4, 4);

        JsonNode? solution = _response?["selected"] ?? _response?["nearest"];
        if (_response?["geometry"] is not JsonNode bridge || solution?["car"] is not JsonNode car)
        {
            Label("填写桥梁断面尺寸并点击“计算适配方案”", w / 2, h / 2, refInk, 13.5);
            return;
        }

        var right = bridge["sides"]!["right"]!;
        var left = bridge["sides"]!["left"]!;
        var inner = car["inner_steel_polyline"]!.AsArray().Select(n => Pt(n!)).ToList();
        var outer = car["outer_steel_polyline"]!.AsArray().Select(n => Pt(n!)).ToList();
        var standing = car["standing_segments"]!.AsArray().Select(row => (Pt(row![0]!), Pt(row[1]!))).ToList();
        var all = bridge["cells"]!.AsArray().SelectMany(row => row!.AsArray().Select(n => Pt(n!)))
            .Concat(inner).Concat(outer).ToList();

        var span = Math.Max(all.Max(p => Math.Abs(p.X)), 1.0);
        var max = all.Max(p => p.Y);
        var min = Math.Min(-820.0, all.Min(p => p.Y));
        var allowDims = h > 168;
        var padTop = allowDims ? 32.0 : 10.0;
        var padBot = allowDims ? 44.0 : 10.0;
        var scale = Math.Min((w - 56) / (2 * span), (h - padTop - padBot) / (max - min));
        var x0 = w / 2;
        var y0 = padTop + max * scale + ((h - padTop - padBot) - (max - min) * scale) / 2;

        Point P(double s, double y) => new(x0 + s * scale, y0 - y * scale);
        Point Map(Point p) => P(p.X, p.Y);

        void DrawPoly(IEnumerable<Point> raw, Brush? fill, Pen edge)
        {
            var pts = raw.Select(Map).ToArray();
            if (pts.Length < 3) return;
            var geom = new StreamGeometry();
            using (var ctx = geom.Open())
            {
                ctx.BeginFigure(pts[0], fill != null, true);
                ctx.PolyLineTo(pts.Skip(1).ToList(), true, true);
            }
            geom.Freeze();
            dc.DrawGeometry(fill, edge, geom);
        }

        void Dim(double a, double b, double yPx, string text)
        {
            double xa = P(a, 0).X, xb = P(b, 0).X;
            dc.DrawLine(penDim, new Point(xa, yPx), new Point(xb, yPx));
            foreach (var x in new[] { xa, xb })
            {
                dc.DrawLine(penTick, new Point(x, yPx - 4.5), new Point(x, yPx + 4.5));
                dc.DrawLine(penTick, new Point(x - 3, yPx + 3), new Point(x + 3, yPx - 3));
            }
            Label(text, (xa + xb) / 2, yPx, dimInk, 10.8);
        }

        // Subtle engineering millimeter grid
        double stepX = Math.Max(scale * 2000, 44);
        for (double u = 0; u < w / 2; u += stepX)
            foreach (var sgn in new[] { 1, -1 })
                dc.DrawLine(penGrid, new Point(x0 + sgn * u, 0), new Point(x0 + sgn * u, h));
        double stepY = Math.Max(scale * 1000, 32);
        for (double v = y0 % stepY; v < h; v += stepY)
            dc.DrawLine(penGrid, new Point(0, v), new Point(w, v));

        // 1. Bridge box girder section (light drafting gray + crisp dark inspection edges)
        var leftPoly = left["poly"]!.AsArray().Select(n => Pt(n!, -1)).ToList();
        var rightPoly = right["poly"]!.AsArray().Select(n => Pt(n!)).ToList();
        if (bridge["contours"] is JsonArray contours)
        {
            foreach (var loop in contours)
                DrawPoly(loop!["vertices_mm"]!.AsArray().Select(n => Pt(n!)), bridgeFill, penBridge);
        }
        else DrawPoly(leftPoly.AsEnumerable().Reverse().Concat(rightPoly), bridgeFill, penBridge);
        foreach (var (side, sgn) in new[] { ("left", -1.0), ("right", 1.0) })
        {
            foreach (var target in bridge["sides"]![side]!["targets"]!.AsObject())
                dc.DrawLine(penTarget, P(sgn * V(target.Value![0]![0]), V(target.Value[0]![1])),
                                       P(sgn * V(target.Value[1]![0]), V(target.Value[1]![1])));
        }
        foreach (var obs in bridge["obstacles"]!.AsArray())
            DrawPoly(obs!.AsArray().Select(n => Pt(n!)), alertFill, penAlertFill);

        // 2. Real structural linework parameters derived from SolidWorks JC4.2.0 elevation
        int n1 = Math.Max(3, (int)Math.Round(V(solution["n1"], 4)));
        int n2 = Math.Max(4, (int)Math.Round(V(solution["n2"], 5)));
        double railMm = V(solution["rail_mm"], 4200);
        double datumY = V(bridge["datum_mm"], 2000);
        double topY = inner[0].Y;
        double botY = outer[0].Y;
        double trussH = topY - botY; // ~1680 mm vertical truss depth

        // Parallel 32° inclined arm chord equations (strictly parallel, matching real_sw_side.png)
        double slope = (inner[3].Y - inner[2].Y) / Math.Max(1.0, inner[3].X - inner[2].X); // tan(~31.89°) = 28/45
        double ArmTopY(double x) => inner[2].Y + slope * (x - inner[2].X);

        // Exact clean miter intersections with horizontal midspan chords & flush outer tower wall
        double towerIn = V(solution["tower_s_mm"], inner[4].X);
        double towerOut = outer[4].X; // outer vertical face of end tower (NO outward beak!)
        double topTowerY = inner[5].Y;
        double platY = V(solution["platform_y_mm"], standing[2].Item1.Y);
        double kneeTopX = inner[2].X + (topY - inner[2].Y) / slope; // where 32° upper chord meets horizontal topY
        double kneeBotX = inner[2].X + (botY + trussH - inner[2].Y) / slope; // same X as kneeTopX if parallel
        // In the real car, the bottom chord bends slightly further out than the top chord miter:
        double midTopEnd = Math.Max(railMm / 2.0 + 550.0, kneeTopX);
        double midBotEnd = Math.Max(midTopEnd + 420.0, outer[1].X);
        // Re-anchor lower inclined chord cleanly from (midBotEnd, botY) parallel to upper chord:
        double ArmBotCleanY(double x) => botY + slope * (x - midBotEnd);

        // 2a. Midspan Truss (桁架1) — exact compensated bays between ±rail/2
        var bays = MidspanBays(n1, railMm, solution["plan"]);
        var bayNodes = new List<double> { -railMm / 2.0 };
        foreach (var bLen in bays) bayNodes.Add(bayNodes[^1] + bLen);

        // Continuous midspan chords + walkway deck + mid-height rail
        dc.DrawLine(penChord, P(-midTopEnd, topY), P(midTopEnd, topY));
        dc.DrawLine(penChord, P(-midBotEnd, botY), P(midBotEnd, botY));
        dc.DrawLine(penDeck, P(-midBotEnd + 120, 0), P(midBotEnd - 120, 0));
        dc.DrawLine(penStringer, P(-midTopEnd, topY * 0.48), P(midTopEnd, topY * 0.48));

        // Midspan vertical posts & alternating Warren diagonals (/\ /\) matching real_sw_side.png
        for (int i = 0; i < bayNodes.Count; i++)
        {
            double x = bayNodes[i];
            dc.DrawLine(penPost, P(x, topY), P(x, botY));
            if (i < bayNodes.Count - 1)
            {
                double xa = bayNodes[i], xb = bayNodes[i + 1];
                bool upRight = (xa + xb) < 0 ? (i % 2 == 0) : (i % 2 == 1);
                if (upRight) dc.DrawLine(penWeb, P(xa, botY), P(xb, topY));
                else dc.DrawLine(penWeb, P(xa, topY), P(xb, botY));
            }
        }

        // 3. Symmetric Left & Right: Compact Portal Mast, Knee Splice, Plumb-Post Inclined Arm, and Ladder End Tower
        var portal = car["portal_half_rect_mm"];
        double pBase = V(portal?["y_base"], -673);
        double pHole = V(portal?["y_hole"], 1353);
        double pLug = V(portal?["y_lug_top"], V(car["lug_top_y_mm"], 1418));
        var entryNode = car["end_tower_components_mm"]?["entry_plate"];
        double entryTipX = V(entryNode?["s_tip_inward"], towerIn - 1280);
        var nodes = solution["sides"]!;

        foreach (var sgn in new[] { -1.0, 1.0 })
        {
            var sideKey = sgn < 0 ? "left" : "right";
            var info = nodes[sideKey]!;
            Point S(double x, double y) => P(sgn * x, y);
            Point Sp(Point pt) => P(sgn * pt.X, pt.Y);

            // 3a. Compact Portal Frame (门架) tightly centered on ±rail/2 (matches real_sw_side.png!)
            double rc = railMm / 2.0;
            // Bottom mounting footplate + narrow twin vertical portal columns + top pin clevis
            dc.DrawLine(penChord, S(rc - 300, pBase), S(rc + 300, pBase));
            dc.DrawLine(penSubChord, S(rc - 300, pBase), S(rc - 180, botY));
            dc.DrawLine(penSubChord, S(rc + 300, pBase), S(rc + 180, botY));
            dc.DrawLine(penChord, S(rc - 95, pBase), S(rc - 95, pLug));
            dc.DrawLine(penChord, S(rc + 95, pBase), S(rc + 95, pLug));
            dc.DrawLine(penChord, S(rc - 95, pLug), S(rc + 95, pLug));
            dc.DrawEllipse(paper, penPost, S(rc, pHole), 2.5, 2.5);
            // Vertical suspension hanger & rail track bar directly under bridge soffit
            dc.DrawLine(penPost, S(rc, pLug), S(rc, datumY));
            dc.DrawLine(penChord, S(rc - 125, datumY - 12), S(rc + 125, datumY - 12));

            // 3b. Clean Root Transition Panel between portal (rc) and inclined arm start (midTopEnd / midBotEnd)
            dc.DrawLine(penPost, S(midTopEnd, topY), S(midTopEnd, botY));
            dc.DrawLine(penWeb, S(rc + 95, botY), S(midTopEnd, topY));
            dc.DrawLine(penPost, S(midBotEnd, botY), S(midBotEnd, ArmTopY(midBotEnd)));
            dc.DrawLine(penWeb, S(midTopEnd, topY), S(midBotEnd, botY));

            // 3c. Strictly Parallel 32° Inclined Arm (桁架2) terminating FLUSH at end tower columns
            // Upper chord: (midTopEnd, topY) -> (towerIn, ArmTopY(towerIn))
            // Lower chord: (midBotEnd, botY) -> (towerOut, ArmBotCleanY(towerOut))  [NO outward beak!]
            double armTopAtTowerIn = ArmTopY(towerIn);
            double armBotAtTowerIn = ArmBotCleanY(towerIn);
            double armBotAtTowerOut = ArmBotCleanY(towerOut);
            dc.DrawLine(penChord, S(midTopEnd, topY), S(towerIn, armTopAtTowerIn));
            dc.DrawLine(penChord, S(midBotEnd, botY), S(towerOut, armBotAtTowerOut));

            // Parallel stair walkway stringer & mid-rail cleanly inside the 32° truss depth (matches real_sw_side.png!)
            double walkOff = 260.0;
            double railOff = 860.0;
            dc.DrawLine(penStringer, S(midBotEnd, botY + walkOff), S(towerOut, armBotAtTowerOut + walkOff));
            dc.DrawLine(penWeb, S(midBotEnd, botY + railOff), S(towerIn, armBotAtTowerIn + railOff));

            // Strictly VERTICAL (plumb) web posts across exact n2 bays + clean single-direction diagonals!
            double armSpanX = towerIn - midBotEnd;
            for (int j = 0; j <= n2; j++)
            {
                double x = midBotEnd + armSpanX * j / n2;
                double yTop = ArmTopY(x);
                double yBot = ArmBotCleanY(x);
                dc.DrawLine(penPost, S(x, yBot), S(x, yTop));
                if (j > 0)
                {
                    double xPrev = midBotEnd + armSpanX * (j - 1) / n2;
                    dc.DrawLine(penWeb, S(xPrev, ArmBotCleanY(xPrev)), S(x, yTop));
                }
            }

            // 3d. Vertical Ladder-Frame End Tower (桁架3) — matches real_sw_side.png cleanly!
            // Inner column drops straight down from topTowerY to lower chord; outer column drops straight down to lower chord
            dc.DrawLine(penChord, S(towerIn, armBotAtTowerIn), S(towerIn, topTowerY));
            dc.DrawLine(penChord, S(towerOut, armBotAtTowerOut), S(towerOut, topTowerY));
            dc.DrawLine(penChord, S(towerIn, topTowerY), S(towerOut, topTowerY)); // top cap
            dc.DrawLine(penChord, S(towerIn, armTopAtTowerIn), S(towerOut, armTopAtTowerIn)); // knee transom
            dc.DrawLine(penWeb, S(towerIn, armBotAtTowerIn), S(towerOut, armTopAtTowerIn)); // lower corner knee brace

            // Crisp evenly-spaced horizontal ladder/frame bars from knee transom to tower top (like real_sw_side.png!)
            int barCount = Math.Max(6, (int)Math.Round((topTowerY - armTopAtTowerIn) / 390.0));
            for (int bIdx = 1; bIdx < barCount; bIdx++)
            {
                double by = armTopAtTowerIn + (topTowerY - armTopAtTowerIn) * bIdx / barCount;
                dc.DrawLine(penSubChord, S(towerIn, by), S(towerOut, by));
            }
            // Fixed end platform P16 (thickened) + horizontal inward entry flip-plate (翻板)
            dc.DrawLine(penDeck, S(towerIn, platY), S(towerOut, platY));
            double flipTip = Math.Max(entryTipX, towerIn - 1300.0);
            dc.DrawLine(penSubChord, S(towerIn, platY), S(flipTip, platY));

            // Subtle dashed inspection reach reference & dotted landing reference
            if (info["worst_point"] is JsonNode mark)
            {
                Point target = Pt(mark);
                var nearest = standing.Select(seg =>
                {
                    var v = seg.Item2 - seg.Item1;
                    var frac = Math.Clamp(Vector.Multiply(target - seg.Item1, v) / Math.Max(v.LengthSquared, 1e-9), 0, 1);
                    return seg.Item1 + v * frac;
                }).OrderBy(pt => (target - pt).Length).First();
                dc.DrawLine(penReach, Sp(target), Sp(nearest));
            }
            if (info["landing_target_mm"] is JsonNode landPt)
                dc.DrawLine(penLanding, S(towerIn, platY), Sp(Pt(landPt)));
        }

        // Centerline axis
        dc.DrawLine(penAxis, new Point(x0, 20), new Point(x0, h - 22));

        // 4. Controlling minimum clearance witness (single restrained accent)
        var controlling = solution["critical_side"]?.ToString() ?? "right";
        var stats = nodes[controlling]!;
        var signCtl = controlling == "left" ? -1.0 : 1.0;
        Point anchor = Map(Pt(stats["car_pt"]!, signCtl));
        Point face = Map(Pt(stats["bridge_pt"]!, signCtl));

        var reqBridge = _response?["request"]?["bridge"];
        var reqOpts = _response?["request"]?["options"];
        double requiredGap = V(reqBridge?["min_clearance_mm"], 150) + V(reqOpts?["min_reserve_mm"], 0);
        double actualGap = V(solution["clearance_mm"]);
        bool isViolation = actualGap < requiredGap - 1e-4 || _response?["selected"] == null;
        var markBrush = isViolation ? alertInk : carPrimary;
        var penMark = MakePen(markBrush, 2.0);
        var penLeader = MakePen(markBrush, 0.95);

        dc.DrawLine(penMark, anchor, face);
        dc.DrawEllipse(markBrush, MakePen(paper, 1.0), face, 3.8, 3.8);
        dc.DrawEllipse(paper, MakePen(markBrush, 1.3), anchor, 3.4, 3.4);

        if (allowDims)
        {
            var pos = face.X - signCtl * Math.Min(92, w * 0.14);
            var ypos = Math.Clamp(face.Y - 22, 42, h - 52);
            dc.DrawLine(penLeader, face, new Point(pos, ypos));
            Label($"最小净距 {actualGap:0.0} mm", pos, ypos, markBrush, 11.2, FontWeights.SemiBold);

            Dim(-V(left["end"]), V(right["end"]), 15, $"桥面总宽 {V(left["end"]) + V(right["end"]):0.#} mm");
            Dim(-railMm / 2, railMm / 2, h - 29, $"轨道中心距 {railMm:0.#} mm");
            Dim(-towerOut, towerOut, h - 12, $"整车包络宽 {V(solution["width_mm"], towerOut * 2):0.#} mm");
        }
    }
}
