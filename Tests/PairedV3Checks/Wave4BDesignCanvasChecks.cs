using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Media.Media3D;
using System.Windows.Threading;
using System.Xml.Linq;
using LlmWpfPrototype;
using LlmWpfPrototype.Presentation;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;
using BridgeService = LlmWpfPrototype.Services.Design.CrossSectionClosedLoopBridgeService;

internal static partial class Probe
{
    private static void CheckPreviewGeometry()
    {
        var bridge = new BridgeCrossSectionInput("Wave4B", 7400, 11000, 16000, 3400, 450, 250,
            RailMode: "fixed", RailGaugeMm: 4200, WalkwayToSoffitMm: 2000, RatedLoadKn: 19.61);
        var half = CrossSectionEnvelopeService.BuildBridgeHalfPolygon(bridge).Polygon;
        var baseline = CrossSectionEnvelopeService.BuildCarHalfGeometry(4, 5);
        var selected = CrossSectionEnvelopeService.EvaluateSingleCandidate(bridge, 4, 5);
        var original = VehiclePreviewGeometryBuilder.Build(baseline, half, 32, false, "standard", selected);
        Require(ReferenceEquals(original.Car, baseline) &&
                original.FullInner.Skip(baseline.InnerSteelPolyline.Count).SequenceEqual(baseline.InnerSteelPolyline) &&
                original.FullOuter.Skip(baseline.OuterSteelPolyline.Count).SequenceEqual(baseline.OuterSteelPolyline) &&
                original.Car.StandingSegments.SequenceEqual(baseline.StandingSegments) &&
                original.Clearance.SignedMm == selected.MinClearanceMm &&
                original.Clearance.BridgePoint == selected.ClearancePointBridgeMm &&
                Math.Abs(original.DeltaHMm - selected.PlatformMinusDeckYMm) < 1e-6,
            "4b.ui.rigid.32.original-coordinates-standing-clearance-and-delta");

        static double Length(Point2D a, Point2D b) => double.Hypot(b.S - a.S, b.Y - a.Y);
        static bool Equal(double a, double b) => Math.Abs(a - b) < 1e-6;
        static bool WithinArm(Point2D p, Point2D[] quad)
        {
            // Strict half-plane tests against all four edges, including the end cuts.
            for (var j = 0; j < quad.Length; ++j)
            {
                var a = quad[j];
                var b = quad[(j + 1) % quad.Length];
                if ((b.S - a.S) * (p.Y - a.Y) - (b.Y - a.Y) * (p.S - a.S) >= -1e-6) return false;
            }
            return true;
        }

        static bool Rigid(CarHalfGeometry basis, VehiclePreviewGeometry g, double degrees)
        {
            var original = basis.InnerSteelPolyline;
            var car = g.Car;
            var inner = car.InnerSteelPolyline;
            var outer = car.OuterSteelPolyline;
            var root = original[2];
            var length = Length(root, original[3]);
            var before = basis.OuterSteelPolyline[2];
            var depth = ((before.S - root.S) * (original[3].Y - root.Y) - (before.Y - root.Y) * (original[3].S - root.S)) / length;
            var theta = degrees * Math.PI / 180;
            var shiftS = inner[3].S - original[3].S;
            var shiftY = inner[3].Y - original[3].Y;
            double Offset(Point2D p) => (p.S - root.S) * Math.Sin(theta) - (p.Y - root.Y) * Math.Cos(theta);
            var (start, end) = car.StandingSegments[1];
            var (foot, head) = car.StandingSegments[3];
            Point2D[] arm = [root, inner[3], outer[3], outer[2]];
            var pitch = (inner[3].S - outer[2].S) / car.N2;
            return inner[2] == root && Equal(Length(root, inner[3]), length) &&
                Equal(Math.Atan2(inner[3].Y - root.Y, inner[3].S - root.S), theta) &&
                Equal(Offset(outer[2]), depth) && Equal(Offset(outer[3]), depth) &&
                outer[2].S > outer[1].S + 150 && outer[2].Y >= -518 &&
                Equal(outer[3].S, outer[4].S) && outer[3].Y < inner[4].Y &&
                Equal(outer[4].S - inner[4].S, 1000) && Equal(inner[5].Y - car.FixedPlatformYMm, 1351) &&
                Equal(car.FixedPlatformYMm - inner[4].Y, 2019) && Equal(car.TrueWidthMm, 2 * outer[4].S) &&
                Equal(inner[4].S - original[4].S, shiftS) && Equal(inner[4].Y - original[4].Y, shiftY) &&
                Equal(outer[5].S - basis.OuterSteelPolyline[5].S, shiftS) && Equal(outer[5].Y - basis.OuterSteelPolyline[5].Y, shiftY) &&
                Equal(car.EntryPlateInwardTipSMm, basis.EntryPlateInwardTipSMm + shiftS) &&
                Equal(g.EntryHingeS - car.EntryPlateInwardTipSMm, 1300) &&
                WithinArm(start, arm) && WithinArm(end, arm) && Equal(Offset(start), Offset(end)) &&
                Equal(Offset(start), depth - 240) && start == car.StandingSegments[0].B && end == foot &&
                Equal(foot.S, inner[4].S + 300) && foot.S == head.S && head.Y == car.FixedPlatformYMm &&
                g.RightArmPosts.Count == car.N2 + 1 && pitch > 0 &&
                g.RightArmPosts.Select((p, i) => Equal(p.A.S, p.B.S) && Equal(p.A.S, outer[2].S + pitch * i) &&
                    Equal(Offset(p.A), depth) && Equal(Offset(p.B), 0)).All(v => v);
        }
        foreach (var (angle, gap, delta) in new[] { (30, 328.1161, 992.9866), (38, 4.8881, 1694.2390), (45, -161.3690, 2248.6695) })
        {
            var g = VehiclePreviewGeometryBuilder.Build(baseline, half, angle, true, angle == 38 ? "K_BRACE" : "standard", selected);
            Require(Rigid(baseline, g, angle), $"4b.ui.rigid.{angle}.tower-miter-parallel-depth-internal-stairs-n2");
            Require(Math.Abs(g.Clearance.SignedMm - gap) < .002 && Math.Abs(g.DeltaHMm - delta) < .001 &&
                    Math.Abs(g.Clearance.SignedMm - selected.MinClearanceMm) > 1 &&
                    Math.Abs(g.DeltaHMm - selected.PlatformMinusDeckYMm) > 1 &&
                    Equal(Length(g.Clearance.CarPoint, g.Clearance.BridgePoint), Math.Abs(g.Clearance.SignedMm)) &&
                    g.Interferes == (angle == 45), $"4b.ui.rigid.{angle}.actual-clearance-and-platform");
        }
        var count = 0;
        foreach (var n1 in CrossSectionEnvelopeService.AllowedN1)
        foreach (var n2 in CrossSectionEnvelopeService.AllowedN2)
        foreach (var h in new[] { 70, 80, 100 })
        {
            var basis = CrossSectionEnvelopeService.BuildCarHalfGeometry(n1, n2, h, n1 == 4 ? 200 : 0);
            for (var step = 0; step <= 30; ++step)
            {
                var angle = 30 + step * .5;
                var g = VehiclePreviewGeometryBuilder.Build(basis, half, angle, true, "standard");
                if (!Rigid(basis, g, angle))
                    throw new InvalidOperationException($"4b.ui.rigid.sweep failed N1={n1} N2={n2} H={h} angle={angle}");
                ++count;
            }
        }
        Require(count == 2790, "4b.ui.rigid.sweep.2790-cases-including-custom-32-and-compensated-rail");

        Point2D[] thin = [new(0, 100), new(80, 100), new(80, 100.4), new(0, 100.4)];
        PreviewClearance ProbeGap(double x) => VehiclePreviewGeometryBuilder.MeasureClearance([new(x, -200), new(x, 150)], thin);
        Require(Equal(ProbeGap(90).SignedMm, 10) && Equal(ProbeGap(80).SignedMm, 0) &&
                Equal(ProbeGap(30).SignedMm, -.2), "4b.ui.rigid.clear-touch-submillimetre-crossing");
    }

    private static async Task CheckVehiclePreview(MainWindow win, MainViewModel vm, Func<Task> layout)
    {
        var preview = (Vehicle3DPreviewControl)win.FindName("CsVehicle3D");
        var viewport = (Viewport3D)preview.Children[0];
        var front = (Button)win.FindName("CsViewFront");
        var envelope = (Grid)win.FindName("CsEnvelopePanel");
        var panel = (Border)win.FindName("CsPreview3DPanel");
        var badge = (Border)win.FindName("CsPreview3DBadge");
        var modes = (DockPanel)win.FindName("CsPreviewToolbar");
        var image3D = (ToggleButton)win.FindName("CsPreview3DTab");
        var image2D = (ToggleButton)win.FindName("CsEnvelope2DTab");
        var scroll = (ScrollViewer)win.FindName("CrossSectionDrawerScrollViewer");
        MeshGeometry3D Mesh(Vehicle3DPart part) => (MeshGeometry3D)preview.Parts[part].Geometry;
        static Color Paint(Vehicle3DPreviewControl control, Vehicle3DPart part) =>
            ((SolidColorBrush)((DiffuseMaterial)control.Parts[part].Material).Brush).Color;
        Color Ink(Vehicle3DPart part) => Paint(preview, part);
        static bool ValidMesh(MeshGeometry3D m) =>
            m.IsFrozen && m.Positions.Count >= 3 && m.TriangleIndices.Count >= 3 && m.TriangleIndices.Count % 3 == 0 &&
            m.Positions.All(p => double.IsFinite(p.X) && double.IsFinite(p.Y) && double.IsFinite(p.Z)) &&
            m.TriangleIndices.All(i => i >= 0 && i < m.Positions.Count) &&
            m.TriangleIndices.Chunk(3).All(t => Vector3D.CrossProduct(m.Positions[t[1]] - m.Positions[t[0]],
                m.Positions[t[2]] - m.Positions[t[0]]).LengthSquared > 1e-8);

        static bool Watertight(MeshGeometry3D mesh, VehiclePreviewGeometry g)
        {
            var edges = new Dictionary<(Point3D, Point3D), int>();
            var volume = 0d;
            foreach (var t in mesh.TriangleIndices.Chunk(3))
            {
                var a = mesh.Positions[t[0]];
                var b = mesh.Positions[t[1]];
                var c = mesh.Positions[t[2]];
                volume += Vector3D.DotProduct((Vector3D)a, Vector3D.CrossProduct((Vector3D)b, (Vector3D)c)) / 6;
                foreach (var edge in new[] { (a, b), (b, c), (c, a) }) edges[edge] = edges.GetValueOrDefault(edge) + 1;
            }
            var loop = g.FullBridge;
            var area = loop.Zip(loop.Skip(1), (a, b) => a.S * b.Y - a.Y * b.S).Sum() / 2;
            return edges.All(p => p.Value == 1 && edges.ContainsKey((p.Key.Item2, p.Key.Item1))) &&
                Math.Abs(volume - area * 4400) < .01 && mesh.Bounds.Z == -2200 && mesh.Bounds.SizeZ == 4400;
        }

        var mother = vm.CsPreviewGeometry!;
        var parts = Enum.GetValues<Vehicle3DPart>();
        var lights = (Model3DGroup)((ModelVisual3D)viewport.Children[0]).Content;
        Require(vm.CsCanShowVehicle && vm.CsUse3D && vm.CsShowPreview3D, "4b.ui.preview.default-view-model-3d");
        Require(image3D.IsChecked == true && image2D.IsChecked == false, "4b.ui.preview.default-tab-3d");
        Require(panel.Visibility == Visibility.Visible && envelope.Visibility == Visibility.Collapsed,
            "4b.ui.preview.default-viewport-visible");
        var sibling = MainWindow.CreateOfflinePreview(Path.Combine(Output, "design-canvas-sibling"));
        try
        {
            var other = (MainViewModel)sibling.DataContext;
            other.CsUse2D = true;
            await Dispatcher.Yield(DispatcherPriority.DataBind);
            Require(other.CsUse2D && vm.CsUse3D && image3D.IsChecked == true && image2D.IsChecked == false,
                "4b.ui.preview.tabs-local-to-window");
        }
        finally { sibling.Close(); }
        Require(preview.ActualHeight > 150 && preview.ActualWidth > 350, "4b.ui.preview.viewport-size");
        Require(ReferenceEquals(preview.Preview, mother), "4b.ui.preview.same-geometry");
        Require(((TextBlock)badge.Child).Text == "初始三维简模（方案预览）· 正式装配见 Step ③",
            "4b.ui.preview.mother-caption");
        Require(badge.TranslatePoint(new Point(0, badge.ActualHeight), panel).Y <= preview.TranslatePoint(new Point(), panel).Y,
            "4b.ui.preview.badge-above-viewport");
        Require(parts.All(part => preview.Parts.ContainsKey(part) && ValidMesh(Mesh(part))) &&
                parts.Sum(part => Mesh(part).TriangleIndices.Count / 3) is > 1000 and < 6000 &&
                lights.Children.OfType<AmbientLight>().Count() == 1 && lights.Children.OfType<DirectionalLight>().Count() == 2 &&
                Ink(Vehicle3DPart.Bridge).A is > 0 and < 255 && Watertight(Mesh(Vehicle3DPart.Bridge), mother),
            "4b.ui.preview.frozen-mesh-watertight-4400-volume-and-lighting");
        var rail = Mesh(Vehicle3DPart.Rail28b);
        Require(Math.Abs(rail.Bounds.SizeY - 280) < .001 &&
                rail.Positions.All(p => Math.Abs(Math.Abs(p.X) - mother.Car.RailSMm) <= 62.001) &&
                Mesh(Vehicle3DPart.Chords).Positions.All(p => Math.Abs(Math.Abs(p.Z) - 550) == 35) &&
                Mesh(Vehicle3DPart.CrossTies).Bounds.SizeZ == 1100 &&
                Ink(Vehicle3DPart.Rail28b).R > 2 * Ink(Vehicle3DPart.Rail28b).B, "4b.ui.preview.gauge-two-faces-section-and-rail");
        var camera = (OrthographicCamera)viewport.Camera;
        var fit = camera.Width;
        var originalMesh = Mesh(Vehicle3DPart.Chords);
        var initialYaw = preview.Yaw;
        preview.Orbit(360, 130);
        preview.ZoomBy(1.5);
        var shifted = camera.Position;
        preview.Pan(15, 22);
        Require(Math.Abs(preview.Yaw - initialYaw) < .001 && preview.Pitch == 89 && preview.Zoom == 1.5 &&
                camera.Position != shifted && ReferenceEquals(Mesh(Vehicle3DPart.Chords), originalMesh),
            "4b.ui.preview.orbit-limit-pan-zoom-without-remesh");
        front.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Require(camera.LookDirection == new Vector3D(0, 0, -1) && preview.Zoom == 1, "4b.ui.preview.front-button");
        ((Button)win.FindName("CsViewReset")).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Require(preview.Yaw == initialYaw && Math.Abs(camera.Width - fit) < .001, "4b.ui.preview.reset-centres-entire-model");

        image2D.SetCurrentValue(ToggleButton.IsCheckedProperty, true);
        await layout();
        Require(vm.CsUse2D && image3D.IsChecked == false && panel.Visibility == Visibility.Collapsed &&
                envelope.Visibility == Visibility.Visible && vm.CsHasBridgePreview, "4b.ui.preview.tab-2d-mother");
        var beforeOuter = vm.CsCarOuterPoints.ToArray();
        var beforeWeb = vm.CsCarTrussWebGeometry.ToString(CultureInfo.InvariantCulture);
        var beforeWalk = vm.CsWalkwayGeometry.ToString(CultureInfo.InvariantCulture);
        var popup = new Vehicle3DZoomWindow { DataContext = vm };
        try
        {
            var large = (Vehicle3DPreviewControl)popup.FindName("ZoomVehicle3D");
            var body = (FrameworkElement)popup.Content;
            var size = new Size(1100, 720);
            body.Measure(size);
            body.Arrange(new Rect(size));
            body.UpdateLayout();
            await layout();
            var tools = (StackPanel)popup.FindName("ViewTools");
            var views = new HashSet<Vector3D>();
            foreach (var button in tools.Children.OfType<Button>())
            {
                button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                var c = (OrthographicCamera)((Viewport3D)large.Children[0]).Camera;
                views.Add(c.LookDirection);
                Require(c.Width > 0 && double.IsFinite(c.Width) && Math.Abs(Vector3D.DotProduct(c.LookDirection, c.UpDirection)) < 1e-6,
                    "4b.ui.preview.zoom-window.camera." + button.Tag);
            }
            Require(views.Count == 4 && large.ActualWidth > 1000 && large.ActualHeight > 400 &&
                    large.Yaw == initialYaw && ReferenceEquals(large.Preview, mother), "4b.ui.preview.popup.native-and-linked");

            var last = originalMesh.Positions.ToArray();
            var lastEnd = Mesh(Vehicle3DPart.Tower).Bounds;
            var lastOuter = beforeOuter;
            vm.CsAngleMode = vm.CsAngleModes[1];
            foreach (var angle in new[] { 30, 38, 45 })
            {
                vm.CsArmAngleDeg = angle;
                await layout();
                var g = vm.CsPreviewGeometry!;
                Require(ReferenceEquals(large.Preview, g) && ReferenceEquals(preview.Preview, g) &&
                        !last.SequenceEqual(Mesh(Vehicle3DPart.Chords).Positions) && Mesh(Vehicle3DPart.Tower).Bounds != lastEnd &&
                        !lastOuter.SequenceEqual(vm.CsCarOuterPoints) && vm.CsHasConflictMarker == (angle == 45) &&
                        vm.CsFaultLayerBadge == (angle == 45 ? "概念倾角干涉 · 请调小倾角或增节数" : "概念构型预览 · 仅静力复核") &&
                        vm.CsFaultLayerBgHex == (angle == 45 ? "#FFFEE2E2" : "#FFFEF3C7") &&
                        vm.CsSelectionSummary.Contains($"{g.Clearance.SignedMm:+0.0;-0.0;0.0} mm") &&
                        vm.CsSelectionSummary.Contains($"ΔH {g.DeltaHMm:+0.0;-0.0;0.0} mm") &&
                        vm.CsAccessGapLabel == $"ΔH {g.DeltaHMm / 1000:+0.00;-0.00;0.00}m" &&
                        vm.CrossSectionCandidates[0].ClearanceText.Contains($"{g.Clearance.SignedMm:+0.0;-0.0;0.0}") &&
                        !vm.CrossSectionCandidates.Any(r => r.ClearanceText.Contains("296.4") || r.VerdictBadge == "几何通过"),
                    $"4b.ui.preview.sync-both-views-and-numeric-witness.{angle}");
                if (angle == 38)
                    Require(vm.CsCanvasCaption == "全宽 18.01 m · 示意净距 +4.9 mm · 平台-桥面 +1694 mm",
                        "4b.ui.caption.geometry-only-38");
                if (angle == 45)
                    Require(vm.CsCanvasCaption.Contains("红点为最大干涉 161.4 mm · 请调小倾角或增节数") &&
                            !vm.CsCanvasCaption.Contains("概念预览"), "4b.ui.caption.interference-only-45");
                last = Mesh(Vehicle3DPart.Chords).Positions.ToArray();
                lastEnd = Mesh(Vehicle3DPart.Tower).Bounds;
                lastOuter = vm.CsCarOuterPoints.ToArray();
            }

            image3D.SetCurrentValue(ToggleButton.IsCheckedProperty, true);
            vm.CsArmAngleDeg = 38;
            var patterns = new HashSet<string>();
            var solids = new List<Point3D[]>();
            foreach (var topology in vm.CsBraceTopologies)
            {
                vm.CsBraceTopology = topology;
                await layout();
                var vertices = Mesh(Vehicle3DPart.Braces).Positions.ToArray();
                Require(ValidMesh(Mesh(Vehicle3DPart.Braces)) && solids.All(old => !old.SequenceEqual(vertices)) &&
                        patterns.Add(vm.CsCarTrussWebGeometry.ToString(CultureInfo.InvariantCulture)) &&
                        vm.CsShowPreview3D && envelope.Visibility == Visibility.Collapsed && image2D.IsChecked == false &&
                        preview.Preview?.BraceTopology == topology && ReferenceEquals(large.Preview, preview.Preview),
                    "4b.ui.preview.distinct-2d-and-3d-topology." + topology);
                solids.Add(vertices);
            }
            vm.CsBraceTopology = "K_BRACE";
            await layout();
            Require(((TextBlock)badge.Child).Text == "概念三维简模 · 38° · K型撑（仅方案预览与概念静力复核）" &&
                    vm.CsPreviewHint.Contains("150 mm") && !vm.CsCanUseNativeTemplate &&
                    modes.Children.OfType<FrameworkElement>().All(el => el.TranslatePoint(new Point(el.ActualWidth, 0), modes).X <= modes.ActualWidth + 1) &&
                    scroll.ScrollableHeight < 1, "4b.ui.preview.38-k-no-crop-and-honest-warning");
            var steel = Ink(Vehicle3DPart.Chords);
            var portal = Ink(Vehicle3DPart.Portal);
            var deck = Ink(Vehicle3DPart.Walkway);
            var stable = Mesh(Vehicle3DPart.Chords);
            vm.ApplyMaterialPresetCommand.Execute("STEEL_TRUSS_AL_DECK");
            await layout();
            Require(Ink(Vehicle3DPart.Chords) == steel && Ink(Vehicle3DPart.Walkway).R > deck.R + 80 &&
                    Ink(Vehicle3DPart.Platform16) == Ink(Vehicle3DPart.Walkway) &&
                    Paint(large, Vehicle3DPart.Walkway) == Ink(Vehicle3DPart.Walkway),
                "4b.ui.preview.steel-truss-and-al-walkway");
            vm.ApplyMaterialPresetCommand.Execute("AL_TRUSS_STEEL_PORTAL");
            await layout();
            Require(Ink(Vehicle3DPart.Chords) == Color.FromRgb(203, 213, 225) && Ink(Vehicle3DPart.Tower) == Ink(Vehicle3DPart.Chords) &&
                    Ink(Vehicle3DPart.Portal) == portal && Ink(Vehicle3DPart.Guardrail).R > 180 &&
                    Paint(large, Vehicle3DPart.Chords) == Ink(Vehicle3DPart.Chords) &&
                    ReferenceEquals(stable, Mesh(Vehicle3DPart.Chords)), "4b.ui.preview.AL_TRUSS_STEEL_PORTAL.recolor-only");
            vm.SelectedPortalMaterialCode = "6061-T6";
            vm.SelectedGuardrailMaterialCode = "Q355B";
            vm.SelectedPlateMaterialCode = "Q355B";
            await layout();
            Require(Ink(Vehicle3DPart.Portal).R > portal.R + 80 && Ink(Vehicle3DPart.Guardrail).R < 100 &&
                    Ink(Vehicle3DPart.Walkway) == deck && vm.CsPreviewHint.Contains("草稿") &&
                    vm.ActiveProject?.FiveDomainState?.PortalMaterialCode == "Q355B",
                "4b.ui.preview.zone-draft-live-keeps-applied-material");
            vm.ApplyMaterialPresetCommand.Execute("ALL_STEEL_Q355B");
            vm.CsChordB = 80;
            await layout();
            Require(Ink(Vehicle3DPart.Chords) == steel && Ink(Vehicle3DPart.Portal) == portal &&
                    Mesh(Vehicle3DPart.Chords).Positions.All(p => Math.Abs(Math.Abs(p.Z) - 550) == 40) &&
                    large.ChordWidthMm == 80, "4b.ui.preview.all-steel-and-80-wide-chord");
            vm.CsChordB = 70;
            vm.CsAngleMode = vm.CsAngleModes[0];
            await layout();
            await vm.RefreshSectionSupportAsync();
            Require(!vm.CsFrozenLayout.IsConcept && vm.CsFaultLayerBadge.Contains("L4") &&
                    vm.CsCarOuterPoints.SequenceEqual(beforeOuter) && vm.CsPreview3DBadge.Contains("K型撑") &&
                    vm.CsCadSupportVerdict is { SupportedBySwCompiler: true, RequiresLiveSwReadback: true } &&
                    vm.CsCanRunCadRebuild && vm.CsCanRunSectionAnalysis && vm.CsCanRunCrossLayerRepair &&
                    !vm.CsCanUseNativeTemplate, "4b.ui.preview.k-brace-l4-compiler-only");
            vm.CsBraceTopology = "standard";
            await layout();
            Require(vm.CsUse3D && vm.CsCarOuterPoints.SequenceEqual(beforeOuter) &&
                    vm.CsCarTrussWebGeometry.ToString(CultureInfo.InvariantCulture) == beforeWeb &&
                    vm.CsWalkwayGeometry.ToString(CultureInfo.InvariantCulture) == beforeWalk &&
                    Mesh(Vehicle3DPart.Chords).Positions.SequenceEqual(originalMesh.Positions) &&
                    vm.CsSelectionSummary.Contains("296.4") && !vm.CsFaultLayerBadge.Contains("概念"),
                "4b.ui.preview.mother-drawing-and-3d-restored");
        }
        finally { popup.Close(); }
    }

    private static async Task CheckAngleControls(MainWindow win, MainViewModel vm)
    {
        var mode = (ComboBox)win.FindName("CsAngleModeSelector");
        var braces = (ComboBox)win.FindName("CsTopologySelector");
        var slider = (Slider)win.FindName("CsArmAngleSlider");
        var input = (TextBox)win.FindName("CsArmAngleInput");
        var minus = (Button)win.FindName("CsArmAngleMinus");
        var plus = (Button)win.FindName("CsArmAnglePlus");
        Require(new Control[] { mode, braces, slider, minus, plus }.All(c => c.FocusVisualStyle == null && c.IsEnabled) &&
                slider.Minimum == 30 && slider.Maximum == 45 && slider.IsSnapToTickEnabled &&
                slider.TickFrequency == .5 && slider.SmallChange == .5 && !input.IsReadOnly,
            "4b.ui.angle-controls.enabled-snap-half-degree-no-dotted-focus");
        Require(mode.SelectedIndex == 0 && vm.CsAngleMode == "母型默认 32°" &&
                vm.CsAngleSemanticText == "标准母型倾角 32° · 支持完整仿真与 SolidWorks 原生三维重建" &&
                vm.CsFrozenLayout == CrossSectionLayout.Mother, "4b.ui.angle-copy.mother-and-measured-freeze");

        slider.SetCurrentValue(Slider.ValueProperty, 33.5);
        await Dispatcher.Yield(DispatcherPriority.DataBind);
        Require(mode.SelectedIndex == 1 && input.Text == "33.5" && vm.CsPreviewGeometry?.ArmAngleDeg == 33.5,
            "4b.ui.angle-slider.direct-from-mother");
        mode.SetCurrentValue(ComboBox.SelectedIndexProperty, 0);
        Require(vm.CsFrozenLayout == CrossSectionLayout.Mother && plus.Command == vm.StepArmAngleCommand &&
                minus.Command == vm.StepArmAngleCommand, "4b.ui.angle-step.bound-from-mother");
        plus.Command.Execute(plus.CommandParameter);
        Require(vm.CsArmAngleDeg == 33 && vm.CsIsCustomAngleMode && input.Text == "33",
            "4b.ui.angle-step.plus-one-from-mother");
        minus.Command.Execute(minus.CommandParameter);
        Require(vm.CsFrozenLayout == new CrossSectionLayout(32, "standard", true) && input.Text == "32",
            "4b.ui.angle-step.minus-one-preserves-concept-32");

        mode.SetCurrentValue(ComboBox.SelectedIndexProperty, 0);
        input.SetCurrentValue(TextBox.TextProperty, "33");
        Require(vm.CsFrozenLayout == CrossSectionLayout.Mother, "4b.ui.angle-input.waits-for-commit");
        using var source = new System.Windows.Interop.HwndSource(new System.Windows.Interop.HwndSourceParameters("AngleInput")
            { WindowStyle = 0, Width = 1, Height = 1 });
        var enter = new System.Windows.Input.KeyEventArgs(System.Windows.Input.Keyboard.PrimaryDevice, source,
            Environment.TickCount, System.Windows.Input.Key.Enter) { RoutedEvent = UIElement.PreviewKeyDownEvent };
        input.RaiseEvent(enter);
        Require(enter.Handled && vm.CsFrozenLayout == new CrossSectionLayout(33, "standard", true) &&
                vm.CsAngleSemanticText == "概念倾角 33° · 仅支持概念静力复核，暂不开放原生三维重建",
            "4b.ui.angle-input.33-enter-from-mother");
        foreach (var (text, expected) in new[] { ("33.5", 33.5), ("33.25", 33.25), ("38.125", 38.125),
                     ("abc", 38.125), ("NaN", 38.125), ("1e999", 38.125), ("29", 30d), ("46", 45d) })
        {
            input.SetCurrentValue(TextBox.TextProperty, text);
            input.RaiseEvent(new RoutedEventArgs(UIElement.LostFocusEvent, input));
            await Dispatcher.Yield(DispatcherPriority.DataBind);
            Require(vm.CsArmAngleDeg == expected && input.Text == expected.ToString(CultureInfo.InvariantCulture) &&
                    vm.CsPreviewGeometry?.ArmAngleDeg == expected, "4b.ui.angle-input.blur." + text);
        }
        mode.SetCurrentValue(ComboBox.SelectedIndexProperty, 0);
        Require(vm.CsFrozenLayout == CrossSectionLayout.Mother && input.Text == "32" && slider.Value == 32,
            "4b.ui.angle-input.explicit-return-to-mother");
    }

    private static async Task Wave4BDesignCanvasRegression()
    {
        var win = MainWindow.CreateOfflinePreview(Path.Combine(Output, "design-canvas"));
        var vm = (MainViewModel)win.DataContext;
        var root = (FrameworkElement)win.Content;
        var drawing = (BridgeSectionSchematic)win.FindName("SectionDrawing");
        var fine = (Expander)win.FindName("SectionFineTuning");
        var scroll = (ScrollViewer)win.FindName("CrossSectionDrawerScrollViewer");

        async Task Layout(int width = 1920, int height = 1200)
        {
            var size = new Size(width, height);
            root.Measure(size);
            root.Arrange(new Rect(size));
            root.UpdateLayout();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            root.UpdateLayout();
            new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32).Render(root);
        }

        void CaptureElement(FrameworkElement element, string name)
        {
            // The detached window content has a transparent outer margin outside its RenderSize.
            var size = element == root ? LayoutInformation.GetLayoutSlot(root).Size : element.RenderSize;
            var bmp = new RenderTargetBitmap((int)size.Width * 2, (int)size.Height * 2, 192, 192, PixelFormats.Pbgra32);
            if (element == root)
            {
                var background = new DrawingVisual();
                using (var dc = background.RenderOpen()) dc.DrawRectangle(win.Background, null, new Rect(size));
                bmp.Render(background);
            }
            bmp.Render(element);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(element == root ? new TransformedBitmap(bmp, new ScaleTransform(.5, .5)) : bmp));
            using var stream = File.Create(Path.Combine(Output, "design-canvas", name + ".png"));
            encoder.Save(stream);
        }

        bool SelectionFits(string name, string expected)
        {
            var combo = (ComboBox)win.FindName(name);
            var site = Field<ContentPresenter>(combo, "ContentSite");
            var label = Field<TextBlock>(site, "");
            var line = new FormattedText(expected, CultureInfo.CurrentCulture, label.FlowDirection,
                new Typeface(label.FontFamily, label.FontStyle, label.FontWeight, label.FontStretch),
                label.FontSize, label.Foreground, VisualTreeHelper.GetDpi(label).PixelsPerDip);
            return label.Text == expected && label.TextWrapping == TextWrapping.NoWrap &&
                line.Width <= combo.ActualWidth - site.Margin.Left - site.Margin.Right;
        }

        void AuditLabels(string label, int count)
        {
            CaptureElement(drawing, label);
            var rects = drawing.LabelBounds.Values.ToArray();
            Require(rects.Length == count && rects.All(b => new Rect(drawing.RenderSize).Contains(b)) &&
                rects.SelectMany((b, i) => rects.Skip(i + 1).Select(other => b.IntersectsWith(other))).All(v => !v),
                "4b.ui.dimensions.in-bounds." + label);
        }

        async Task Send(string userInput)
        {
            vm.UserInput = userInput;
            await vm.PrimaryActionCommand.ExecuteAsync();
            await Layout();
        }

        try
        {
            await Layout();
            Require(!vm.IsDesignCanvasOpen && !fine.IsExpanded && vm.WelcomeDashboard.ScenarioCards.Count == 4 &&
                    vm.WelcomeDashboard.ScenarioCards[0].Title == "按新桥梁断面智能设计检查车" &&
                    vm.WelcomeDashboard.ScenarioCards[0].Tag == "跨断面智能设计" &&
                    ((FrameworkElement)win.FindName("DesignHome")).Visibility == Visibility.Visible &&
                    vm.SectionExamples.Count == 5, "4b.ui.home.four-cards-five-chips");
            Require(vm.CsKnowledgeReady == "9 本规范 / 272 条知识已就绪" && vm.CsCleanCaseCount == "42 条已校验实算案例",
                "4b.ui.home.inventory-from-bundled-sources");
            var appRoot = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(BridgeService.DefaultParametricApdlScript)!, "..", "..", "LlmWpfPrototype"));
            var xaml = XDocument.Load(Path.Combine(appRoot, "MainWindow.xaml"));
            XNamespace x = "http://schemas.microsoft.com/winfx/2006/xaml";
            XElement Named(string name) => xaml.Descendants().Single(e => (string?)e.Attribute(x + "Name") == name);
            var header = Named("ChatHeader").Parent!;
            var canvas = Named("CrossSectionDrawerRoot");
            var importButton = Named("ImportSectionButton");
            var prohibited = new[] { "ToggleReleasePanelCommand", "ToggleMaterialConfigPanelCommand", "ToggleParameterWorkbenchCommand",
                "ToggleDatabaseCenterCommand", "ToggleCrossSectionPanelCommand", "ToggleSideChat", "侧边追问", "探索优化中" };
            Require(prohibited.All(p => !header.ToString().Contains(p)) && header.Descendants().All(e => e.Name.LocalName != "ComboBox") &&
                    Named("SchemeSummary") != null && Named("CanvasSwitch") != null, "4b.ui.header.compact");
            Require(!header.ToString().Contains("简明") && !header.ToString().Contains("专家") &&
                    header.ToString().Contains("ChatGPT") && xaml.ToString().Contains("AdvancedDebugButtonText") &&
                    !xaml.ToString().Contains("SectionShortcuts") && !xaml.ToString().Contains("重新解析") &&
                    !new[] { "15m 普通箱梁", "17.6m 固定轨", "25kN 重载", "28m 扁平风嘴", "缺参引导示例" }.Any(x => xaml.ToString().Contains(x)) &&
                    importButton.Parent?.Name.LocalName == "WrapPanel" && importButton.Parent.Parent?.Name.LocalName == "DockPanel" &&
                    ((string?)xaml.Descendants().Single(e => (string?)e.Attribute("Text") is string t && t.StartsWith("直接描述桥梁条件即可开始设计", StringComparison.Ordinal)).Attribute("Text"))?.Contains("16米宽箱梁") == true,
                "4b.ui.polish.header-composer-contract");
            Require(!xaml.Descendants().Where(e => e.Name.LocalName is "ComboBox" or "ListBox").Any(e =>
                System.Text.RegularExpressions.Regex.IsMatch(e.ToString(), "LlmModel|ModelSelector|SwitchModel|SelectedModel|模型切换|选择模型",
                    System.Text.RegularExpressions.RegexOptions.IgnoreCase)), "4b.ui.no-model-picker");
            var forbidden = new[] { "实测", "atan2", "APDL_CONCEPT", "cad_verified_domain" };
            Require(!xaml.ToString().Contains("APDL_CONCEPT") && !xaml.ToString().Contains("cad_verified_domain") &&
                    vm.CsAngleModes.Concat(vm.CsBraceTopologyOptions.Select(o => o.Label))
                        .All(label => !forbidden.Any(label.Contains)), "4b.ui.angle-copy.no-internal-code-names");
            Require(new[] { "OpenSectionLab", "SectionLabWindow", "桥梁断面智能设计工作台", "CsPromptText",
                    "ParseCrossSectionNlCommand", "UpdateCrossSectionNlCommand" }.All(t => !canvas.ToString().Contains(t)) &&
                    xaml.Descendants().Count(e => e.Name.LocalName == "TextBox" &&
                        ((string?)e.Attribute("Text"))?.StartsWith("{Binding UserInput,") == true) == 1 &&
                    typeof(MainWindow).GetMethod("OpenSectionLab", BindingFlags.Instance | BindingFlags.NonPublic) == null,
                "4b.ui.single-chat.no-lab-launcher");
            Require(vm.CurrentSchemeSummary == "默认母型就绪 · 请输入桥梁条件" && !vm.CurrentSchemeSummary.Contains("(4,6)"),
                "4b.ui.summary.empty-neutral");
            var clearButton = (Button)win.FindName("ClearCrossSectionButton");
            var startButton = (Button)win.FindName("StartSmartSelectionButton");
            Require(clearButton.Command == vm.NewCrossSectionCommand && startButton.Command == vm.ReviewSectionCommand &&
                    !xaml.ToString().Contains("自适应选型") && !xaml.ToString().Contains("断面初筛 →"),
                "4b.ui.step1.two-actions");
            await Send("把角度改成 33 度");
            Require(vm.IsCanvasLayout && vm.CsArmAngleDeg == 33 && vm.CsPreviewGeometry != null &&
                    vm.ChatMessages.Last().Text.Contains("示意净距") && vm.ChatMessages.Last().SourceBadgeText == "断面交互",
                "4b.ui.dialogue.angle-on-fresh-default");
            CaptureElement(root, "chat_33deg_standard");
            await vm.ShowDesignStepCommand.ExecuteAsync("1");
            vm.NewCrossSectionCommand.Execute(null);
            Require(vm.HasCsDefinitionFeedback && vm.CsDefinitionFeedback.Contains("已清空为新断面") && vm.IsCanvasDefinition,
                "4b.ui.step1.clear-feedback");
            var twelve = Named("SectionFineTuning").Descendants().Where(e => e.Name.LocalName == "TextBox").ToList();
            Require(twelve.Count == 12 && twelve.Select(e => (string?)e.Attribute("Tag")).Distinct().Count() == 12 &&
                    twelve.All(e => ((string?)e.Attribute("Text"))?.StartsWith("{Binding Cs") is true) &&
                    (string?)Named("SectionFineTuning").Attribute("IsExpanded") == "False", "4b.ui.fine-tuning.12");
            await Send("有一座 16 米宽的箱梁桥，桥底既有 4.2 米老轨道不能改，额定载重 2 吨，帮我设计检查车");
            var reply = vm.ChatMessages.Last(m => !m.IsUser);
            var expected = new[] { "bottom_width_mm", "web_top_width_mm", "girder_height_mm", "walkway_to_soffit_mm" };
            Require(vm.IsDesignCanvasOpen && vm.IsCanvasDefinition && vm.CsMissingFieldKeys.SetEquals(expected) &&
                    !fine.IsExpanded && vm.CrossSectionCandidates.Count == 0, "4b.ui.dialogue.missing-keys");
            Require(vm.CsDeckTotalWidthText == "16000" && vm.CsRailGaugeText == "4200" && vm.CsIsFixedRail &&
                    vm.CsRatedLoadKnText == "19.61" && vm.CsHardLocks.Contains("rail_gauge"),
                "4b.ui.dialogue.detect-load-old-rail");
            Require(reply.RoleDisplay == "智能设计助手" && reply.SourceKind == "LocalEngine" && reply.HasSourceBadge &&
                    new[] { "✅ 已识别参数", "❓ 还需补充的关键参数", "Wb", "W_web", "Hg", "踏板净高 h", "右侧红色高亮",
                        "💬 一句话补充示范", "上传 DXF" }.All(reply.Text.Contains), "4b.ui.dialogue.guidance");
            AuditLabels("box", 8);
            var back = (Button)win.FindName("NarrowCanvasBack");
            var chat = (FrameworkElement)win.FindName("ChatWorkspace");
            await Layout(760, 680);
            Require(back.Visibility == Visibility.Visible && back.Command == vm.ToggleDesignCanvasCommand &&
                chat.Visibility == Visibility.Collapsed && scroll.ScrollableHeight > 0, "4b.ui.narrow.reachable-single-canvas");
            await vm.ToggleDesignCanvasCommand.ExecuteAsync();
            await Layout(760, 680);
            Require(chat.Visibility == Visibility.Visible && chat.ActualWidth >= 700 &&
                back.Visibility == Visibility.Collapsed, "4b.ui.narrow.chat-restored");
            await vm.ToggleDesignCanvasCommand.ExecuteAsync();
            await Layout(1220, 850);
            Require(!vm.IsProjectSidebarVisible && chat.ActualWidth > 650 &&
                Grid.GetRow((FrameworkElement)win.FindName("HeaderActions")) == 1, "4b.ui.narrow.responsive-header");
            await Layout();
            Require(vm.IsProjectSidebarVisible && chat.ActualWidth > 950 &&
                Grid.GetRow((FrameworkElement)win.FindName("HeaderActions")) == 0, "4b.ui.narrow.restore-sidebar");
            Require(expected.All(key => drawing.LabelColors[key] == "#FFDC2626") &&
                drawing.LabelColors["rail_gauge_mm"] == "#FF08785F" && drawing.LabelColors["wing_root_thick_mm"] == "#FF51667C",
                "4b.ui.dimensions.actual-red-green-grey");
            vm.CsFocusedFieldKey = expected[0];
            await Layout();
            Require(drawing.LabelColors[expected[0]] == "#FF1644A0", "4b.ui.dimensions.focus");
            vm.CsFocusedFieldKey = null;
            typeof(MainWindow).GetMethod("SectionDrawing_DimensionChosen", BindingFlags.NonPublic | BindingFlags.Instance)!
                .Invoke(win, [expected[0]]);
            await Layout();
            Require(fine.IsExpanded, "4b.ui.dimensions.click-opens-editors");
            fine.IsExpanded = false;
            await Send("底板宽 7.4 米，腹板顶宽 11 米，梁高 3.4 米，踏板净高 2 米，翼缘根厚 450 毫米，端厚 250 毫米，全断面检修。");
            Require(vm.IsCanvasLayout && vm.CsMissingFieldKeys.Count == 0 && vm.CsRailGaugeText == "4200" &&
                    vm.CsDeckTotalWidthText == "16000" && vm.CsRatedLoadKnText == "19.61" &&
                    vm.CrossSectionCandidates.Count >= 2 && vm.ChatMessages.Last().Text.Contains("断面初筛推荐"),
                    "4b.ui.dialogue.merge-and-screen");
            var badge = (Border)win.FindName("CsConceptPreviewBadge");
            var badgeText = (TextBlock)badge.Child;
            CheckPreviewGeometry();
            await CheckVehiclePreview(win, vm, () => Layout());
            await Send("把斜臂调成 38 度，腹杆换成 K 型撑");
            Require(vm.CsFrozenLayout == new CrossSectionLayout(38, "K_BRACE", true) &&
                    vm.ChatMessages.Last().Text.Contains("示意净距 +4.9 mm") &&
                    vm.ChatMessages.Last().Text.Contains("低于 150 mm") && vm.ChatMessages.Last().Text.Contains("K型撑"),
                "4b.ui.dialogue.angle-and-brace-low-clearance");
            await Send("斜臂 45°");
            Require(vm.CsArmAngleDeg == 45 && vm.CsBraceTopology == "K_BRACE" &&
                    vm.ChatMessages.Last().Text.Contains("最大干涉 161.4 mm"), "4b.ui.dialogue.angle-interference");
            vm.CsBraceTopology = "standard";
            vm.CsAngleMode = vm.CsAngleModes[0];
            var mode2D = (ToggleButton)win.FindName("CsEnvelope2DTab");
            mode2D.SetCurrentValue(ToggleButton.IsCheckedProperty, true);
            await Layout();
            CaptureElement((Canvas)win.FindName("CsEnvelopeCanvas"), "mother-2d-final");
            var choices = (ItemsControl)win.FindName("LayoutChoices");
            var chips = new[] { 0, 1 }.Select(i => Field<TextBlock>(choices.ItemContainerGenerator.ContainerFromIndex(i), "")).ToArray();
            Require(chips[0].Text == "中跨4节·斜臂5节" && chips[1].Text == "中跨4节·斜臂6节" &&
                    Math.Abs(chips[0].TranslatePoint(new Point(), choices).Y - chips[1].TranslatePoint(new Point(), choices).Y) < 1 &&
                    vm.CsSectionSpecLine.StartsWith("当前方案：中跨4节·斜臂5节") && badge.Visibility == Visibility.Collapsed,
                "4b.ui.layout.readable-candidates-and-mother-no-badge");
            await vm.ShowDesignStepCommand.ExecuteAsync("1");
            await vm.ReviewSectionCommand.ExecuteAsync();
            Require(vm.IsCanvasLayout && vm.CsDefinitionFeedback.Contains("已完成断面选型"),
                "4b.ui.step1.smart-selection-jumps-step2");
            Require(scroll.ScrollableHeight < 1 && vm.CsHasBridgePreview && vm.CsCarOuterPoints.Count > 5,
                "4b.ui.layout.uncropped-1200");
            var previousModel = vm.CsPreviewGeometry;
            var second = vm.CrossSectionCandidates[1];
            vm.SelectCrossSectionCandidateCommand.Execute(second);
            await Layout();
            Require(!ReferenceEquals(previousModel, vm.CsPreviewGeometry) &&
                    ((Vehicle3DPreviewControl)win.FindName("CsVehicle3D")).Preview?.Car.N2 == second.Candidate.N2 &&
                    vm.CurrentSchemeSummary.Contains($"中跨{second.Candidate.N1}节·斜臂{second.Candidate.N2}节") &&
                    vm.CsSelectionSummary.Contains($"中跨{second.Candidate.N1}节·斜臂{second.Candidate.N2}节") &&
                    vm.CsSectionSpecLine.StartsWith($"当前方案：{second.DisplayConfigLabel}") &&
                    vm.CsCanvasCaption.StartsWith("全宽") &&
                    (vm.CsCanvasCaption.Contains("净距") || vm.CsCanvasCaption.Contains("红点为最大干涉")),
                "4b.ui.layout.candidate-selection");
            await vm.SendQuickPromptCommand.ExecuteAsync(vm.SectionExamples[1].Prompt);
            Require(vm.IsCanvasLayout && vm.CsSelectedN1 == 4 && vm.CsSelectedN2 == 6 &&
                vm.CsDeckTotalWidthText == "17600" && vm.CsRatedLoadKnText == "15", "4b.ui.chip.fresh-bridge");
            Require(vm.CsUse3D, "4b.ui.preview.new-section-defaults-to-3d");
            mode2D.SetCurrentValue(ToggleButton.IsCheckedProperty, true);
            var basePreview = vm.CsCarOuterPoints.ToArray();
            vm.CsAngleMode = vm.CsAngleModes[1];
            vm.CsArmAngleDeg = 38;
            vm.CsBraceTopology = "K_BRACE";
            await Layout();
            Require(vm.CsFrozenLayout.IsConcept && vm.CsHasConflictMarker &&
                    vm.CsCanvasCaption == "全宽 19.93 m · 红点为最大干涉 142.7 mm · 请调小倾角或增节数" &&
                    !basePreview.SequenceEqual(vm.CsCarOuterPoints), "4b.ui.layout.live-angle-topology-preview");
            Require(SelectionFits("CsAngleModeSelector", "概念变倾角（30°–45° 连续可调）") &&
                    SelectionFits("CsTopologySelector", "K 型撑 (K_BRACE)"), "4b.ui.layout.angle-and-k-brace-fit");
            var envelope = (Grid)badge.Parent;
            var figure = (Canvas)((Viewbox)envelope.Children[0]).Child;
            var badgeBottom = badge.TranslatePoint(new Point(0, badge.ActualHeight), envelope).Y;
            Require(badge.Visibility == Visibility.Visible && envelope.Visibility == Visibility.Visible &&
                    badgeText.Text == "概念预览 · 38° · K型撑（仅静力复核）" &&
                    badgeBottom < figure.TranslatePoint(vm.CsCarGuardrailGeometry.Bounds.TopLeft, envelope).Y &&
                    (!vm.CsHasAccessGapWarning || badgeBottom < figure.TranslatePoint(new Point(0, vm.CsAccessGapLabelY), envelope).Y),
                "4b.ui.layout.concept-badge-clear-of-figure-and-delta-h");
            vm.CsArmAngleDeg = 37.5;
            vm.CsBraceTopology = "FRXFR";
            await Layout();
            Require(SelectionFits("CsTopologySelector", "交叉加强腹杆 (FRXFR)") &&
                    badgeText.Text == "概念预览 · 37.5° · 交叉加强腹杆（仅静力复核）",
                "4b.ui.layout.frxfr-fits-and-badge-refreshes");
            CaptureElement((FrameworkElement)win.FindName("LayoutStep"), "layout-frxfr");
            await Send("有一座 18 米宽箱梁，底板 7.4 米，梁高 3.4 米，既有轨距 4.2 米，怎么设计检查车？能顺便减重吗？");
            Require(vm.IsCanvasDefinition && vm.CsMissingFieldKeys.Count > 0 && vm.ChatMessages.Last().SourceKind == "LocalEngine",
                "4b.ui.dialogue.dimension-question-keeps-section-route");
            await vm.SendQuickPromptCommand.ExecuteAsync(vm.SectionExamples[1].Prompt);
            await Layout();
            Require(vm.IsCanvasLayout && vm.CsFrozenLayout == CrossSectionLayout.Mother &&
                badge.Visibility == Visibility.Collapsed && badgeText.Text.Length == 0, "4b.ui.dialogue.restore-mother-layout");
            await CheckAngleControls(win, vm);
            await vm.ShowDesignStepCommand.ExecuteAsync("1");
            var beforeReply = vm.ChatMessages.Count(m => !m.IsUser);
            await Send("把角度改成 33 度");
            var angleReply = vm.ChatMessages.Last();
            Require(vm.IsCanvasLayout && vm.CsFrozenLayout == new CrossSectionLayout(33, "standard", true) &&
                    vm.CsPreviewGeometry is { ArmAngleDeg: 33 } g && vm.CsDeckTotalWidthText == "17600" &&
                    vm.ChatMessages.Count(m => !m.IsUser) == beforeReply + 1 && !angleReply.IsUser &&
                    angleReply.SourceKind == "LocalEngine" && angleReply.SourceBadgeText == "断面交互" &&
                    angleReply.Text.Length < 120 && angleReply.Text.Contains("33° · 标准斜腹杆") &&
                    angleReply.Text.Contains($"示意净距 {g.Clearance.SignedMm:+0.0;-0.0;0.0} mm") &&
                    angleReply.Text.Contains($"平台高差 ΔH {g.DeltaHMm:+0.0;-0.0;0.0} mm"),
                "4b.ui.dialogue.angle-33-direct-confirmation");
            await Send("角度改成 33.25°");
            Require(vm.CsArmAngleDeg == 33.25 && vm.ChatMessages.Last().Text.Contains("33.25°"),
                "4b.ui.dialogue.fractional-angle");
            await Send("想要 33 度");
            Require(vm.CsArmAngleDeg == 33 && vm.ChatMessages.Last().SourceBadgeText == "断面交互",
                "4b.ui.dialogue.wanted-angle");
            await Send("倾角 33.5 度");
            Require(vm.CsArmAngleDeg == 33.5 && vm.ChatMessages.Last().SourceBadgeText == "断面交互",
                "4b.ui.dialogue.explicit-angle");
            await Send("把斜臂调成 33 度");
            Require(vm.CsArmAngleDeg == 33 && vm.ChatMessages.Last().SourceBadgeText == "断面交互",
                "4b.ui.dialogue.change-arm-angle");
            foreach (var (prompt, code) in new[] { ("交叉加强", "FRXFR"), ("换成X型撑", "X_BRACE"),
                         ("改用K型撑", "K_BRACE"), ("标准腹杆", "standard") })
            {
                await Send(prompt);
                Require(vm.CsBraceTopology == code && vm.CsArmAngleDeg == 33 &&
                        vm.ChatMessages.Last().SourceBadgeText == "断面交互", "4b.ui.dialogue.brace-only." + code);
            }
            await Send("斜臂 46° 和 K型撑");
            Require(vm.CsFrozenLayout == new CrossSectionLayout(33, "standard", true) &&
                    vm.ChatMessages.Last().Text.Contains("保留原值"), "4b.ui.dialogue.out-of-range-no-partial-edit");
            var onlyLayout = typeof(MainViewModel).GetMethod("IsAngleTopologyOnlyTurn", BindingFlags.NonPublic | BindingFlags.Static)!;
            Require(new[] { "不要把斜臂调成 33 度", "斜臂 6 节", "K型撑和X型撑有什么区别？", "33度安全吗？",
                    "角度改成 33° 后运行 ANSYS", "桥面宽 16 米，倾角 33 度", "倾角 33 度能减重吗", "斜臂 33° 或倾角 34°" }
                    .All(q => !(bool)onlyLayout.Invoke(null, [q])!), "4b.ui.dialogue.excludes-unrelated-or-ambiguous-turns");
            await CheckDesktopLayoutTransmission(vm);
            await Send("额定载重改为 20 kN");
            await vm.ShowDesignStepCommand.ExecuteAsync("3");
            Require(vm.CsOodGateStatus.StartsWith("域内高置信") && vm.CsOodGateFgHex == "#FF166534" &&
                vm.CsOodGateStatus.Contains("须实算"), "4b.ui.clean.20kn-domain-still-requires-verification");
            await vm.SendQuickPromptCommand.ExecuteAsync(vm.SectionExamples[1].Prompt);
            var rail = (System.Windows.Controls.Primitives.UniformGrid)win.FindName("DesignStepper");
            Require(rail.Children.Count == 4, "4b.ui.stepper.four-buttons");
            for (var index = 0; index < 4; index++)
            {
                var button = (Button)rail.Children[index];
                Require(button.Command == vm.ShowDesignStepCommand &&
                    button.CommandParameter.ToString() == (index + 1).ToString(), $"4b.ui.stepper.binding.{index+1}");
                await vm.ShowDesignStepCommand.ExecuteAsync(button.CommandParameter.ToString());
                await Layout();
                var steps = new[] { "DefinitionStep", "LayoutStep", "SimulationStep", "DeliveryStep" };
                Require(vm.DesignCanvasStep == index + 1 && steps.Select((n, i) =>
                    ((FrameworkElement)win.FindName(n)).Visibility == (i == index ? Visibility.Visible : Visibility.Collapsed)).All(b => b)
                    && scroll.VerticalOffset == 0, $"4b.ui.stepper.navigation.{index+1}");
            }
            Require(vm.CsOodGateStatus.Contains("代理拒判") && vm.CsOodGateFgHex == "#FF991B1B" &&
                    !vm.CsOodGateStatus.Contains("不可用") && vm.CsBudgetLockStatus.Contains("7 次评估") &&
                    vm.CsBudgetLockStatus.Contains("轨距"), "4b.ui.clean.real-15kn-ood-budget-and-lock");
            Require(vm.CsKnowledgeRows.Count == 6 && vm.CsKnowledgeRows.Sum(k => k.Stock) == 272 &&
                vm.CsKnowledgeRows.All(k => k.Hits == 0 || k.Evidence.Length > 0) &&
                vm.CsWebStatus.Contains("已禁用"), "4b.ui.delivery.knowledge-sources");
            vm.ToggleMaterialConfigPanelCommand.Execute(null);
            Require(vm.IsCanvasLayout && vm.IsDesignCanvasOpen, "4b.ui.legacy.material");
            vm.ToggleParameterWorkbenchCommand.Execute(null);
            Require(vm.IsCanvasLayout && ((Expander)win.FindName("ParameterDetails")).IsExpanded, "4b.ui.legacy.specifications");
            await Layout();
            var details = (Expander)win.FindName("ParameterDetails");
            vm.DraftUpperWallMm = vm.DraftLowerWallMm = 6;
            vm.DraftWindPressurePa = 180;
            details.IsExpanded = false;
            details.IsExpanded = true;
            Require(vm.DraftUpperWallMm == 6 && vm.DraftWindPressurePa == 180, "4b.ui.spec.preserve-on-collapse");
            vm.ApplySectionDraftCommand.Execute(null);
            var gate = (byte[])typeof(MainViewModel).GetMethod("CurrentGateRequest", BindingFlags.NonPublic | BindingFlags.Instance)!.Invoke(vm, null)!;
            using (var request = JsonDocument.Parse(gate))
                Require(vm.CsChordT == 6 && vm.CurrentSchemeSummary.Contains("70×70×6") &&
                    request.RootElement.GetProperty("bridge").GetProperty("wind_q_pa").GetDouble() == 180 &&
                    request.RootElement.GetProperty("chord_mm")[2].GetDouble() == 6 && vm.CsRatedLoadKnText == "15",
                    "4b.ui.spec.linked-wind-dimensions-and-load");
            vm.CsChordT = 5;
            vm.ToggleDatabaseCenterCommand.Execute(null);
            Require(vm.IsCanvasDelivery && ((Expander)win.FindName("DatabaseDetails")).IsExpanded, "4b.ui.legacy.database");
            vm.ToggleReleasePanelCommand.Execute(null);
            Require(vm.IsCanvasDelivery && ((Expander)win.FindName("ReleaseDetails")).IsExpanded, "4b.ui.legacy.delivery");
            vm.ToggleCrossSectionPanelCommand.Execute(null);
            Require(vm.IsCanvasDefinition && vm.IsDesignCanvasOpen, "4b.ui.legacy.section");
            await vm.ToggleDesignCanvasCommand.ExecuteAsync();
            Require(!vm.IsDesignCanvasOpen, "4b.ui.canvas.collapse");
            vm.ToggleSideChatPanelCommand.Execute(null);
            Require(vm.IsSideChatPanelExpanded && !vm.IsDesignCanvasOpen, "4b.ui.canvas-sidechat.side-opens-alone");
            await vm.ToggleDesignCanvasCommand.ExecuteAsync();
            Require(vm.IsDesignCanvasOpen && !vm.IsSideChatPanelExpanded, "4b.ui.canvas-sidechat.canvas-wins");
            await vm.ToggleDesignCanvasCommand.ExecuteAsync();
            foreach (var example in new[] { 0, 2, 3 })
            {
                await vm.SendQuickPromptCommand.ExecuteAsync(vm.SectionExamples[example].Prompt);
                Require(vm.CsMissingFieldKeys.Count == 0 && vm.IsCanvasLayout && vm.CsIsStreamlinedBox == (example == 3),
                    $"4b.ui.chip.complete.{example}");
            }
            await vm.ShowDesignStepCommand.ExecuteAsync("1");
            await Layout();
            AuditLabels("streamlined", 6);
            Require(drawing.LabelColors.ContainsKey("nose_tip_height_mm") && vm.CsNoseTipHeightText == "2400", "4b.ui.dimensions.nose");
            await vm.SendQuickPromptCommand.ExecuteAsync(vm.SectionExamples[4].Prompt);
            await Send("Wb=7.4m，W_web=11m，Hg=3.4m，h=2000mm，t_root=450mm，t_tip=250mm，全断面检修，采用概念倾角 37.5° 和 K_BRACE。");
            Require(vm.IsCanvasLayout && vm.CsMissingFieldKeys.Count == 0 && vm.CsWingRootText == "450" &&
                vm.CsWingTipText == "250" && vm.CsFrozenLayout == new CrossSectionLayout(37.5, "K_BRACE", true),
                "4b.ui.dialogue.symbol-aliases-and-layout");
            var nativeSnapshot = vm.ActiveProject?.CrossSectionDesign;
            vm.CsChordH = 80;
            await vm.ShowDesignStepCommand.ExecuteAsync("3");
            await Layout();
            Require(!vm.CsCanRunCrossLayerRepair && !vm.CsCanRunCadRebuild &&
                    !((Button)win.FindName("CrossLayerRepairButton")).IsEnabled &&
                    !((Button)win.FindName("CadRebuildButton")).IsEnabled &&
                    vm.CsStep3ActionHint.Contains("连续自定义倾角") && vm.CsStep3ActionHint.Contains("恢复锁定倾角"),
                "4b.ui.step3.concept-honest-disabled-actions");
            var apdlStatus = vm.CsApdlStatusText;
            var repairStatus = vm.CsRepairStatusText;
            vm.CsApdlStatusText = "APDL_CONCEPT · 仅静力包络";
            vm.CsRepairStatusText = CrossSectionLayout.CadBlock;
            Require(vm.CsApdlStatusDisplay == "概念静力方案 · 仅静力包络" &&
                    !forbidden.Any(vm.CsRepairStatusDisplay.Contains) && vm.CsRepairStatusText == CrossSectionLayout.CadBlock,
                "4b.ui.step3.plain-status-retains-technical-values");
            vm.CsApdlStatusText = apdlStatus;
            vm.CsRepairStatusText = repairStatus;
            vm.ExportCrossSectionSummaryCommand.Execute(null);
            var exported = File.ReadAllText(vm.CsLastSummaryExportPath);
            Require(exported.Contains("- 适用边界：APDL_CONCEPT · 概念净距仅供初筛，未进入 cad_verified_domain。") &&
                    exported.Contains("engineering_release: false") && exported.Contains("whole_vehicle_verified: false") &&
                    vm.CsEvidenceScope.Contains("概念静力方案") && !forbidden.Any(vm.CsEvidenceScope.Contains),
                "4b.ui.step4.concept-summary-export");
            await vm.ShowDesignStepCommand.ExecuteAsync("4");
            await Layout();
            Require(!vm.CsCanUseNativeTemplate && !((FrameworkElement)win.FindName("NativeProjectExports")).IsEnabled &&
                !((FrameworkElement)win.FindName("ReleaseDetails")).IsEnabled && vm.CsReportScope.Contains("概念静力方案") &&
                !vm.CsReportScope.Contains("APDL_CONCEPT") && !vm.CsReportScope.Contains("cad_verified_domain") &&
                ReferenceEquals(nativeSnapshot, vm.ActiveProject?.CrossSectionDesign), "4b.ui.scope.no-concept-to-native-snapshot");
            vm.NewCrossSectionCommand.Execute(null);
            Require(vm.CsFrozenLayout == CrossSectionLayout.Mother && vm.CsCanUseNativeTemplate &&
                !vm.CsHasProfilePreview && vm.CsMissingFieldKeys.Count > 0, "4b.ui.reset.new-section-clear-concept");
            foreach (var kind in new[] { "分离双箱梁", "五肋 T 梁" })
            {
                await Send($"有一座{kind}，桥面总宽 18 米，梁高 3.2 米，帮我设计检查车。");
                Require(vm.IsCanvasDefinition && vm.CsBridgeKind == kind && vm.CsNeedsProfile && vm.CrossSectionCandidates.Count == 0,
                    "4b.ui.profile.no-symmetric-substitution." + kind);
                AuditLabels(kind, 4);
            }
            const string csvHeader = "侧别,点号,向外距离_mm,相对梁底高度_mm,到达该点的段名,桥缘相对梁底高度_mm\n";
            const string left = "左侧,0,0,0,起点,3400\n左侧,1,3700,0,梁底,3400\n左侧,2,5500,2950,腹板,3400\n左侧,3,8220,3150,翼缘底,3400\n";
            await vm.ImportSectionDrawingAsync(csvHeader + left + left.Replace("左侧", "右侧"), ".csv");
            await Layout();
            Require(vm.IsCanvasDefinition && vm.ImportedContours.Count == 1 && vm.CsDeckTotalWidthText == "16440" &&
                vm.CsGirderHeightText == "" && vm.CsMissingFieldKeys.Contains("girder_height_mm") &&
                vm.ChatMessages.Last().Text.Contains("梁高"), "4b.ui.csv.original-polyline-no-inherited-height");
            AuditLabels("polyline", 4);
            await Send("梁高 3400 mm，既有轨距 4200 mm，踏板净高 2 米，载重 15 kN，全断面检修。");
            var profileFigure = (BridgeFigure)win.FindName("ProfileMatchFigure");
            Require(vm.IsCanvasLayout && vm.CsHasProfilePreview && vm.CsProfileSolution!["selected"] != null &&
                profileFigure.Visibility == Visibility.Visible && vm.CsSelectionSummary.Contains("图纸断面初筛") &&
                !vm.CsCanShowVehicle && !vm.CsShowPreview3D && !vm.CsShowEnvelope2D &&
                ((DockPanel)win.FindName("CsPreviewToolbar")).Visibility == Visibility.Collapsed &&
                vm.ChatMessages.Last().Text.Contains("独立轮廓初筛") && !vm.CsCanUseNativeTemplate,
                "4b.ui.csv.continue-and-show-real-profile-envelope");
            await vm.RefreshSectionSupportAsync();
            Require(vm.CsCanRunSectionAnalysis && vm.CsCanRunCadRebuild && vm.CsRoutesToL4 &&
                !vm.CsCanUseNativeTemplate, "4b.ui.csv.l4-routes-without-native-template");
            await vm.OpenSectionL4Command.ExecuteAsync();
            Require(vm.L4.IsOpen && vm.L4.IsPolygon && vm.L4.HasPreview && vm.L4.Span == "16.44" &&
                vm.L4.RailSeats == "[-2100,2100]", "4b.ui.csv.actual-contour-and-rail-transfer." + vm.L4.Status);
            vm.L4.CloseCommand.Execute(null);
            await Layout();
            CaptureElement(profileFigure, "profile-match");
            vm.CsAngleMode = vm.CsAngleModes[1];
            await Layout();
            Require(vm.CsFrozenLayout.IsConcept && !vm.CsShowBoxEnvelope && envelope.Visibility == Visibility.Collapsed &&
                    badgeText.Text.Length == 0, "4b.ui.profile.no-box-concept-badge");
            vm.CsAngleMode = vm.CsAngleModes[0];
            static string Poly(string layer, bool closed, params (int x, int y)[] points) =>
                $"0\nLWPOLYLINE\n8\n{layer}\n90\n{points.Length}\n70\n{(closed ? 1 : 0)}\n" +
                string.Concat(points.Select(pt => $"10\n{pt.x}\n20\n{pt.y}\n"));
            var dxf = "0\nSECTION\n2\nHEADER\n9\n$INSUNITS\n70\n4\n0\nENDSEC\n0\nSECTION\n2\nENTITIES\n" +
                Poly("HANGER_AXIS", false, (-2100,0), (-2100,-400)) + Poly("HANGER_AXIS", false,(2100,0),(2100,-400)) +
                Poly("BRIDGE", true, (-3700,0), (3700,0), (5500,2950), (8220,3150), (8220,3400),
                    (-8220,3400), (-8220,3150), (-5500,2950)) + "0\nENDSEC\n0\nEOF\n";
            await vm.ImportSectionDrawingAsync(dxf, ".dxf");
            await Layout();
            Require(vm.IsCanvasDefinition && vm.CsProfileNote.Contains("DXF") &&
                vm.ChatMessages.Last().Text.Contains("未标注") && !vm.CsHasProfilePreview && vm.CrossSectionCandidates.Count == 0 &&
                vm.ImportedContours.Count == 1 && double.Parse(vm.CsGirderHeightText, CultureInfo.InvariantCulture) == 3400,
                "4b.ui.dxf.no-geometry-pass-for-untagged-surfaces");
            await vm.SendQuickPromptCommand.ExecuteAsync(vm.SectionExamples[1].Prompt);
            Require(vm.IsCanvasLayout && !vm.CsNeedsProfile && vm.ImportedContours.Count == 0 &&
                vm.CsSelectedN1 == 4 && vm.CsSelectedN2 == 6, "4b.ui.drawing.back-to-single-box");
        }
        finally { win.Close(); }
    }

    private static async Task CheckDesktopLayoutTransmission(MainViewModel vm)
    {
        var previous = Environment.GetEnvironmentVariable("JC_APDL_RUNS_ROOT");
        var isolated = Path.Combine(Output, "cli");
        Environment.SetEnvironmentVariable("JC_APDL_RUNS_ROOT", isolated);
        var macroHashes = new HashSet<string>();
        try
        {
            var flags = BindingFlags.NonPublic | BindingFlags.Instance;
            var snapshot = typeof(MainViewModel).GetMethod("BuildBridgeInputFromFields", flags)!;
            var freeze = typeof(MainViewModel).GetMethod("FreezeCurrentDesign", flags)!;
            foreach (var (mode, angle, topology) in new[] { (0, 32d, "standard"), (1, 32d, "standard"),
                (1, 37.5, "standard"), (0, 32d, "FRXFR"), (1, 38.125, "K_BRACE"), (0, 32d, "X_BRACE") })
            {
                var name = $"{mode}.{angle}.{topology}";
                vm.CsAngleMode = vm.CsAngleModes[mode];
                vm.CsArmAngleDeg = angle;
                vm.CsBraceTopology = topology;
                var layout = vm.CsFrozenLayout;
                var file = (string)freeze.Invoke(vm, [snapshot.Invoke(vm, null)])!;
                using var frozen = JsonDocument.Parse(File.ReadAllBytes(file));
                var payload = frozen.RootElement;
                var actualAngle = mode == 0 ? 31.890791801845708 : angle;
                Require(Path.GetFullPath(file).StartsWith(isolated + Path.DirectorySeparatorChar) &&
                    Hash(file).Equals(Path.GetFileNameWithoutExtension(file), StringComparison.OrdinalIgnoreCase) &&
                    payload.GetProperty("arm_angle_deg").GetDouble() == actualAngle &&
                    payload.GetProperty("custom_angle_mode").GetBoolean() == (mode == 1) &&
                    payload.GetProperty("brace_topology").GetString() == topology, "4b.ui.freeze." + name);
                var preview = BridgeService.BuildFrozenApdlArguments(file, "probe", layout, run: false, modal: true);
                var live = BridgeService.BuildFrozenApdlArguments(file, "probe", layout, run: true, modal: true);
                Require(preview.Contains("build_parametric_apdl.py") && preview.Contains("--arm-angle-deg " +
                    actualAngle.ToString("R", CultureInfo.InvariantCulture)) && preview.Contains("--brace-topology " + topology) &&
                    preview.Contains("--custom-angle") == (mode == 1) && !preview.Contains("--run") && live == preview + " --run",
                    "4b.ui.cli.arguments." + name);
                var start = new ProcessStartInfo(BridgeService.DefaultAnsysPythonExe, "-B -X utf8 " + preview)
                {
                    UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = isolated,
                    RedirectStandardOutput = true, RedirectStandardError = true, StandardOutputEncoding = System.Text.Encoding.UTF8,
                    StandardErrorEncoding = System.Text.Encoding.UTF8
                };
                using var process = Process.Start(start)!;
                var stdout = process.StandardOutput.ReadToEndAsync();
                var stderr = process.StandardError.ReadToEndAsync();
                await process.WaitForExitAsync();
                var output = await stdout;
                var error = await stderr;
                if (process.ExitCode != 0) throw new InvalidDataException($"Macro generation {name} failed. {error} {output}");
                using var response = JsonDocument.Parse(output);
                var report = response.RootElement;
                Require(report.GetProperty("arm_angle_deg").GetDouble() == actualAngle &&
                        report.GetProperty("brace_topology").GetString() == topology &&
                        report.GetProperty("concept_only").GetBoolean() == layout.LegacyStaticOnly &&
                        report.GetProperty("lines").GetInt32() > 0 && !report.GetProperty("engineering_release").GetBoolean() &&
                        !report.GetProperty("whole_vehicle_verified").GetBoolean() &&
                        macroHashes.Add(report.GetProperty("macro_sha256").GetString()!),
                    "4b.ui.cli.actual-macro." + name);
                if (layout.IsMotherTemplate) continue;
                await vm.RefreshSectionSupportAsync();
                var support = vm.CsCadSupportVerdict ?? throw new InvalidDataException(vm.CsL4SupportText);
                Require(!support.EngineeringRelease && support.SupportedBySwCompiler ==
                    (!layout.CustomAngleMode && topology != "FRXFR") &&
                    vm.CsCanRunCadRebuild == support.SupportedBySwCompiler, "4b.ui.cad.domain." + name);
                if (!layout.CustomAngleMode) continue;
                await vm.RunCrossSectionCadRebuildCommand.ExecuteAsync();
                Require(vm.CsCadStatusText == CrossSectionLayout.CadBlock && vm.CsCadStatusText.Contains("APDL_CONCEPT") &&
                    vm.CsCadStatusText.Contains("cad_verified_domain") && vm.CsCadStatusDisplay.Contains("恢复锁定倾角") &&
                    !vm.CsCadStatusDisplay.Contains("APDL_CONCEPT") && !vm.CsCadStatusDisplay.Contains("cad_verified_domain"),
                    "4b.ui.cad.vm-block." + name);
                var blocked = await BridgeService.RunSolidWorksRebuildAsync(4, 6, 70, 70, 5, 5, 5, designFile: file);
                Require(!blocked.Succeeded && blocked.ErrorMessage == CrossSectionLayout.CadBlock, "4b.ui.cad.service-block." + name);
                var rejected = false;
                try { BridgeService.BuildFrozenApdlArguments(file, "bad", CrossSectionLayout.Mother, false); }
                catch (InvalidDataException) { rejected = true; }
                Require(rejected, "4b.ui.freeze.layout-mismatch." + name);
            }
            Require(Directory.GetDirectories(isolated).Length == 1 && !Directory.GetFiles(isolated, "*.rst", SearchOption.AllDirectories).Any(),
                "4b.ui.cli.no-solver-case");
        }
        finally
        {
            vm.CsBraceTopology = "standard";
            vm.CsAngleMode = vm.CsAngleModes[0];
            Environment.SetEnvironmentVariable("JC_APDL_RUNS_ROOT", previous);
        }
    }
}
