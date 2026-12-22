using Cursors = System.Windows.Input.Cursors;
using MouseEventArgs = System.Windows.Input.MouseEventArgs;
using FlowDirection = System.Windows.FlowDirection;
using Point = System.Windows.Point;
using FontFamily = System.Windows.Media.FontFamily;
using ColorConverter = System.Windows.Media.ColorConverter;
using Color = System.Windows.Media.Color;
using Pen = System.Windows.Media.Pen;
using Brushes = System.Windows.Media.Brushes;
using Brush = System.Windows.Media.Brush;
using System.ComponentModel;
using System.Globalization;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using LlmWpfPrototype.ViewModels;

namespace LlmWpfPrototype.Presentation;

/// <summary>
/// A dimensioned schematic, not the clearance kernel. Dimensions have separate
/// annotation lanes so very short wings and narrow gauges never squeeze a label.
/// </summary>
public sealed class BridgeSectionSchematic : FrameworkElement
{
    private static readonly Typeface Font = new(new FontFamily("Microsoft YaHei UI"), FontStyles.Normal,
        FontWeights.SemiBold, FontStretches.Normal);
    private static readonly Brush Outline = Ink("#496780"), Concrete = Ink("#DAE7F2"), Ghost = Ink("#C4D2DF");
    private static readonly Brush Steel = Ink("#247C86"), Missing = Ink("#DC2626"), Active = Ink("#1644A0");
    private static readonly Brush Known = Ink("#08785F"), Neutral = Ink("#51667C");
    private readonly Dictionary<string, Rect> _labelBounds = [];
    private readonly Dictionary<string, string> _labelColors = [];
    public IReadOnlyDictionary<string, Rect> LabelBounds => _labelBounds;
    public IReadOnlyDictionary<string, string> LabelColors => _labelColors;
    public event Action<string>? DimensionChosen;

    public BridgeSectionSchematic()
    {
        Width = 500;
        Height = 428;
        DataContextChanged += (_, e) =>
        {
            if (e.OldValue is MainViewModel old) PropertyChangedEventManager.RemoveHandler(old, Changed, "");
            if (e.NewValue is MainViewModel vm) PropertyChangedEventManager.AddHandler(vm, Changed, "");
            InvalidateVisual();
        };
    }

    private void Changed(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName is nameof(MainViewModel.CsDimensions) or nameof(MainViewModel.CsFocusedFieldKey))
            InvalidateVisual();
    }

    private static Brush Ink(string hex)
    {
        var brush = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        brush.Freeze();
        return brush;
    }

    private string? Hit(Point point) => _labelBounds.FirstOrDefault(pair => pair.Value.Contains(point)).Key;

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        var key = Hit(e.GetPosition(this));
        Cursor = key is null ? Cursors.Arrow : Cursors.Hand;
        if (DataContext is MainViewModel vm && vm.CsDimensions.FirstOrDefault(d => d.Key == key) is { } d)
            ToolTip = vm.IsExpertReviewMode
                ? $"{d.Name} {d.Symbol} · {(d.Missing ? d.State : d.Value + d.Unit + " · " + d.State)} · 点击微调"
                : $"{d.Name} · {d.State} · 点击后在对话中补充";
        else ToolTip = null;
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonUp(e);
        if (Hit(e.GetPosition(this)) is { } key) DimensionChosen?.Invoke(key);
    }

    protected override void OnRender(DrawingContext dc)
    {
        base.OnRender(dc);
        _labelBounds.Clear();
        _labelColors.Clear();
        if (DataContext is not MainViewModel vm) return;
        var fields = vm.CsDimensions.ToDictionary(f => f.Symbol);
        var missing = vm.CsMissingFieldKeys;
        double Number(string sym, double fallback) => fields.TryGetValue(sym, out var item) &&
            double.TryParse(item.Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var x) && x > 0 ? x : fallback;
        Brush Tone(string sym)
        {
            var d = fields[sym];
            return vm.CsFocusedFieldKey == d.Key ? Active : missing.Contains(d.Key) ? Missing : d.Reference ? Neutral : Known;
        }
        void Line(Point a, Point b, Brush ink, double weight = 1.2, bool dash = false)
        {
            var pen = new Pen(ink, weight);
            if (dash) pen.DashStyle = new DashStyle([3, 3], 0);
            dc.DrawLine(pen, a, b);
        }
        void Polygon(Brush fill, Brush stroke, double width, params Point[] vertices)
        {
            var geo = new StreamGeometry();
            using (var g = geo.Open())
            {
                g.BeginFigure(vertices[0], true, true);
                g.PolyLineTo(vertices.Skip(1).ToArray(), true, false);
            }
            dc.DrawGeometry(fill, new Pen(stroke, width), geo);
        }
        void Dimension(string sym, Point from, Point to)
        {
            var ink = Tone(sym);
            var v = to - from;
            var length = Math.Min(6.3, v.Length * .34);
            v.Normalize();
            var n = new Vector(-v.Y, v.X);
            var bold = ink == Active ? 2.4 : ink == Missing ? 1.75 : 1.4;
            Line(from, to, ink, bold);
            foreach (var (tip, direction) in new[] { (from, v), (to, -v) })
            {
                var back = tip + direction * length;
                Polygon(ink, ink, .5, tip, back + n * 2.4, back - n * 2.4);
                Line(tip + n * 3.5, tip - n * 3.5, ink, 1);
            }
        }
        void Label(string sym, double x, double y, double maxWidth = 260, bool full = true)
        {
            var d = fields[sym];
            var ink = Tone(sym);
            var value = d.Missing ? "待补充" : d.Value;
            var label = vm.IsExpertReviewMode ? (full ? d.Name + " " : "") + sym
                : sym == "G" ? "轨距" : d.Name;
            var text = $"{label}  {value}";
            var ft = new FormattedText(text, CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                Font, 13, ink, VisualTreeHelper.GetDpi(this).PixelsPerDip);
            // Measurements stay exact in the form and hover text; a long pasted
            // number never overflows the lane allocated to the symbol.
            if (ft.Width > maxWidth - 16 && double.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out var num))
                ft = new FormattedText($"{(vm.IsExpertReviewMode ? sym : label)}  {num:G5}", CultureInfo.CurrentUICulture, FlowDirection.LeftToRight,
                    Font, 12.5, ink, VisualTreeHelper.GetDpi(this).PixelsPerDip);
            var scale = Math.Min(1, (maxWidth - 16) / ft.Width);
            var w = ft.Width * scale + 16;
            var rect = new Rect(x - w / 2, y - 13, w, 26);
            _labelBounds.Add(d.Key, rect);
            _labelColors.Add(d.Key, ink.ToString());
            var fill = ink == Missing ? "#FFF1F2" : ink == Active ? "#E5EFFF" : ink == Known ? "#E5F8F2" : "#EEF3F8";
            dc.DrawRoundedRectangle(Brushes.White, new Pen(Brushes.White, 4), rect, 9, 9);
            dc.DrawRoundedRectangle(Ink(fill), new Pen(ink, ink == Active ? 1.6 : .7), rect, 9, 9);
            dc.PushTransform(new TranslateTransform(rect.Left + 8, y - ft.Height * scale / 2));
            dc.PushTransform(new ScaleTransform(scale, scale));
            dc.DrawText(ft, new Point());
            dc.Pop();
            dc.Pop();
        }

        dc.DrawRectangle(Brushes.White, null, new Rect(0, 0, Width, Height));
        const double l = 76, r = 424, top = 140, floor = 252, walk = 398;
        var deck = Number("Wt", 16000);
        var hg = Number("Hg", 3400);
        var bottom = Math.Clamp(174 * Number("Wb", .46 * deck) / deck, 57, 106);
        var web = Math.Clamp(174 * Number("W_web", .68 * deck) / deck, bottom + 13, 145);
        var gauge = Math.Clamp(174 * Number("G", .265 * deck) / deck, 29, bottom - 7);
        // The unscaled T and twin-box sketches show a reference attachment
        // beneath a rib or a soffit. Actual bearing edges must come from the drawing.
        var contours = vm.ImportedContours;
        if (contours.Count == 0)
        {
            if (vm.CsBridgeKind == "五肋 T 梁") gauge = 68;
            if (vm.CsBridgeKind == "分离双箱梁") gauge = 92;
        }
        var tip = top + Math.Clamp(166 * Number("t_tip", 220) / hg, 13, 20);
        var root = top + Math.Clamp(186 * Number("t_root", 400) / hg, 24, 34);
        var nose = floor - Math.Clamp(112 * Number("H_nose", .8 * hg) / hg, 32, 92);
        if (contours.Count > 0)
        {
            var pts = contours.SelectMany(loop => loop).ToArray();
            double x0 = pts.Min(p => p.X), x1 = pts.Max(p => p.X), y0 = pts.Min(p => p.Y), y1 = pts.Max(p => p.Y);
            foreach (var loop in contours)
                Polygon(Concrete, Outline, 1.65, loop.Select(p => new Point(l + (r - l) * (p.X - x0) / (x1 - x0),
                    floor - (floor - top) * (p.Y - y0) / (y1 - y0))).ToArray());
        }
        else if (vm.CsBridgeKind == "分离双箱梁")
        {
            foreach (var a in new[] { 76d, 260d })
            {
                Polygon(Concrete, Outline, 1.65, new(a, top), new(a + 164, top), new(a + 164, top + 14),
                    new(a + 145, top + 24), new(a + 122, floor), new(a + 42, floor), new(a + 19, top + 24), new(a, top + 14));
                Polygon(Brushes.White, Outline, 1.15, new(a + 32, top + 23), new(a + 132, top + 23),
                    new(a + 114, floor - 13), new(a + 50, floor - 13));
            }
        }
        else if (vm.CsBridgeKind == "五肋 T 梁")
        {
            var path = new List<Point> { new(l, top), new(r, top), new(r, top + 14) };
            for (int i = 2; i >= -2; i--)
            {
                var a = 250 + 68 * i;
                path.AddRange([new(a + 19, top + 14), new(a + 8, top + 22), new(a + 8, floor - 19),
                    new(a + 14, floor - 10), new(a + 14, floor), new(a - 14, floor), new(a - 14, floor - 10),
                    new(a - 8, floor - 19), new(a - 8, top + 22), new(a - 19, top + 14)]);
            }
            path.Add(new(l, top + 14));
            Polygon(Concrete, Outline, 1.65, path.ToArray());
        }
        else if (vm.CsIsStreamlinedBox)
        {
            Polygon(Concrete, Outline, 1.8, new(l, nose), new(122, top), new(378, top), new(r, nose),
                new(250 + bottom, floor), new(250 - bottom, floor));
            Polygon(Brushes.White, Outline, 1.1, new(135, top + 13), new(365, top + 13),
                new(250 + bottom - 9, floor - 13), new(250 - bottom + 9, floor - 13));
        }
        else
        {
            Polygon(Concrete, Outline, 1.8, new(l, top), new(r, top), new(r, tip), new(250 + web, root),
                new(250 + bottom, floor), new(250 - bottom, floor), new(250 - web, root), new(l, tip));
            Polygon(Brushes.White, Outline, 1.25, new(250 - web + 17, root - 6), new(250 + web - 17, root - 6),
                new(250 + bottom - 10, floor - 14), new(250 - bottom + 10, floor - 14));
        }
        Line(new(250, 127), new(250, 412), Ghost, 1, true);
        foreach (var x in new[] { 250 - gauge, 250 + gauge })
        {
            dc.DrawRectangle(Steel, null, new Rect(x - 9, floor + 1, 18, 4));
            dc.DrawRectangle(Steel, null, new Rect(x - 2, floor + 4, 4, 13));
            dc.DrawRectangle(Steel, null, new Rect(x - 7, floor + 16, 14, 4));
            Line(new(x, floor + 21), new(x, 359), Ghost, 1, true);
        }
        dc.DrawRoundedRectangle(Ink("#CBE4E8"), new Pen(Steel, 1.5), new Rect(127, walk, 246, 7), 2, 2);
        for (var x = 133; x < 369; x += 10) Line(new(x, walk + 1), new(x - 4, walk + 6), Steel, .75);

        foreach (var x in new[] { l, r }) Line(new(x, 36), new(x, top - 5), Ghost, 1, true);
        Dimension("Wt", new(l, 38), new(r, 38));
        if (fields.ContainsKey("W_web"))
        {
            foreach (var x in new[] { 250 - web, 250 + web }) Line(new(x, 79), new(x, root), Ghost, 1, true);
            Dimension("W_web", new(250 - web, 81), new(250 + web, 81));
            Line(new(62, tip), new(l, tip), Ghost);
            Line(new(62, top), new(l, top), Ghost);
            Dimension("t_tip", new(63, top), new(63, tip));
            Dimension("t_root", new(250 + web, top), new(250 + web, root));
            Line(new(63, 125), new(63, top - 5), Tone("t_tip"), 1);
            Line(new(250 + web, 125), new(250 + web, top - 5), Tone("t_root"), 1);
            Label("t_tip", 77, 109, 146);
            Label("t_root", 406, 109, 174);
            Label("W_web", 250, 60);
        }
        if (fields.ContainsKey("H_nose"))
        {
            Line(new(r, nose), new(471, nose), Ghost);
            Dimension("H_nose", new(467, nose), new(467, floor));
            Line(new(467, 108), new(467, nose - 4), Tone("H_nose"), 1.25);
            Line(new(441, 108), new(467, 108), Tone("H_nose"), 1.25);
            Label("H_nose", 356, 108, 166);
        }
        Line(new(19, top), new(l - 8, top), Ghost);
        Line(new(19, floor), new(477, floor), Ghost, 1, true);
        Line(new(375, walk), new(477, walk), Ghost);
        Dimension("Hg", new(22, top), new(22, floor));
        Dimension("h", new(467, floor), new(467, walk));
        Dimension("G", new(250 - gauge, 352), new(250 + gauge, 352));
        if (fields.ContainsKey("Wb"))
        {
            foreach (var x in new[] { 250 - bottom, 250 + bottom }) Line(new(x, floor + 3), new(x, 292), Ghost);
            Dimension("Wb", new(250 - bottom, 286), new(250 + bottom, 286));
            Label("Wb", 250, 308);
        }
        Label("Wt", 250, 18);
        // The end ribs and longitudinal webs may enter the left annotation
        // lane. Place the height below the datum when that side is occupied.
        if (vm.CsNeedsProfile || vm.CsIsStreamlinedBox || web > 119 || bottom > 90)
        {
            Line(new(22, floor + 5), new(22, 273), Tone("Hg"), 1);
            Line(new(22, 273), new(29, 273), Tone("Hg"), 1);
            Label("Hg", 83, 273, 104);
        }
        else Label("Hg", 84, 212, 102);
        Label("G", 250, 375);
        var gapLeft = Math.Max(334, 250 + gauge + 8);
        Label("h", (gapLeft + 456) / 2, 332, 456 - gapLeft);
    }
}
