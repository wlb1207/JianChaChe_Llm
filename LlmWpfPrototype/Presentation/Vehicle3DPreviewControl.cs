using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Media3D;
using LlmWpfPrototype.Services.Design;
using Color = System.Windows.Media.Color;
using Cursors = System.Windows.Input.Cursors;
using Point = System.Windows.Point;
using MouseEventArgs = System.Windows.Input.MouseEventArgs;

namespace LlmWpfPrototype.Presentation;

public sealed record VehiclePreviewMaterials(string Truss, string Portal, string Guardrail, string Walkway)
{
    public static VehiclePreviewMaterials Steel { get; } = new("Q355B", "Q355B", "Q355B", "Q355B");

    private static bool Aluminum(string code)
    {
        if (VehicleMaterialCatalogService.TryGetMaterial(code, out var spec)) return spec!.IsAluminum;
        return code.StartsWith("AL", StringComparison.OrdinalIgnoreCase) || code.Contains("铝") ||
               code.Contains("6061") || code.Contains("5052") || code.Contains("6082") || code.Contains("3003");
    }

    public bool LightTruss => Aluminum(Truss);
    public bool LightPortal => Aluminum(Portal);
    public bool LightGuardrail => Aluminum(Guardrail);
    public bool LightWalkway => Aluminum(Walkway);
    public string TrussColor => LightTruss ? "#CBD5E1" : "#335C7D";
    public string PortalColor => LightPortal ? "#C3D0DD" : "#294761";
    public string GuardrailColor => LightGuardrail ? "#DFE8F2" : "#436A87";
    public string WalkwayColor => LightWalkway ? "#DBE5EF" : "#557D99";

    // Keep the original drafting inks for the all-steel mother. Lighter members retain a dark edge.
    public string OutlineInk => LightTruss ? "#657F94" : "#16486B";
    public string TrussInk => LightTruss ? "#95AABD" : "#5485A1";
    public string PortalFill => LightPortal ? "#EEF3F8" : "#D1D5DB";
    public string GuardrailInk => LightGuardrail ? "#8199AD" : "#6B7280";
    public string WalkwayInk => LightWalkway ? "#8BA2B6" : "#6B7280";

    internal string ColorFor(Vehicle3DPart part) => part switch
    {
        Vehicle3DPart.Portal => PortalColor,
        Vehicle3DPart.Rail28b => "#922F37",
        Vehicle3DPart.Guardrail => GuardrailColor,
        Vehicle3DPart.Walkway or Vehicle3DPart.EntryPlate or Vehicle3DPart.Platform16 => WalkwayColor,
        Vehicle3DPart.StayCable => "#64748B",
        Vehicle3DPart.Braces => LightTruss ? "#AFBFD0" : "#466F8F",
        Vehicle3DPart.CrossTies => LightTruss ? "#ACBDCE" : "#2A4C69",
        Vehicle3DPart.BridgeEdges => "#8C7292AC",
        Vehicle3DPart.Bridge => "#6DA9C5DD",
        _ => TrussColor
    };
}

public enum VehicleView { Isometric, Front, Top, Side, Reset }

/// <summary>A single native viewport. Camera interaction never reconstructs a mesh.</summary>
public sealed class Vehicle3DPreviewControl : Grid
{
    public static readonly DependencyProperty PreviewProperty = DependencyProperty.Register(nameof(Preview),
        typeof(VehiclePreviewGeometry), typeof(Vehicle3DPreviewControl),
        new PropertyMetadata(null, (d, _) => ((Vehicle3DPreviewControl)d).Rebuild()));
    public static readonly DependencyProperty ChordWidthMmProperty = DependencyProperty.Register(nameof(ChordWidthMm),
        typeof(double), typeof(Vehicle3DPreviewControl),
        new PropertyMetadata(70.0, (d, _) => ((Vehicle3DPreviewControl)d).Rebuild()));
    public static readonly DependencyProperty MaterialsProperty = DependencyProperty.Register(nameof(Materials),
        typeof(VehiclePreviewMaterials), typeof(Vehicle3DPreviewControl),
        new PropertyMetadata(VehiclePreviewMaterials.Steel, (d, _) => ((Vehicle3DPreviewControl)d).Recolor()));

    public VehiclePreviewGeometry? Preview
    {
        get => (VehiclePreviewGeometry?)GetValue(PreviewProperty);
        set => SetValue(PreviewProperty, value);
    }
    public double ChordWidthMm
    {
        get => (double)GetValue(ChordWidthMmProperty);
        set => SetValue(ChordWidthMmProperty, value);
    }
    public VehiclePreviewMaterials Materials
    {
        get => (VehiclePreviewMaterials)GetValue(MaterialsProperty);
        set => SetValue(MaterialsProperty, value);
    }

    private const double DefaultYaw = -24;
    private const double DefaultPitch = 16;
    private readonly Dictionary<Vehicle3DPart, GeometryModel3D> _parts = [];
    private readonly Model3DGroup _model = new();
    private readonly OrthographicCamera _camera = new();
    private Point3D[] _points = [];
    private Point _dragStart;
    private bool _pan;
    private double _yaw = DefaultYaw;
    private double _pitch = DefaultPitch;
    private double _zoom = 1;
    private double _panX, _panY;
    public IReadOnlyDictionary<Vehicle3DPart, GeometryModel3D> Parts => _parts;
    public double Yaw => _yaw;
    public double Pitch => _pitch;
    public double Zoom => _zoom;

    public Vehicle3DPreviewControl()
    {
        Focusable = true;
        ClipToBounds = true;
        Background = System.Windows.Media.Brushes.Transparent;
        Cursor = Cursors.Hand;
        var viewport = new Viewport3D { Camera = _camera, IsHitTestVisible = false };
        var lights = new Model3DGroup();
        lights.Children.Add(new AmbientLight(Color.FromRgb(148, 156, 169)));
        lights.Children.Add(new DirectionalLight(Color.FromRgb(231, 238, 247), new(.45, -.85, -.65)));
        lights.Children.Add(new DirectionalLight(Color.FromRgb(166, 182, 202), new(-.65, -.25, .85)));
        lights.Freeze();
        viewport.Children.Add(new ModelVisual3D { Content = lights });
        viewport.Children.Add(new ModelVisual3D { Content = _model });
        Children.Add(viewport);
        SizeChanged += (_, _) => FitCamera();
    }

    private void Rebuild()
    {
        _parts.Clear();
        _model.Children.Clear();
        _points = [];
        if (Preview is not { } preview || !double.IsFinite(ChordWidthMm)) return;
        var meshes = Vehicle3DSceneBuilder.Build(preview, ChordWidthMm);
        // Draw opaque steel first. The final single-sided shell shades visible bridge surfaces
        // without an opaque back face hiding the second truss or the tracks.
        foreach (var (part, mesh) in meshes)
        {
            var model = new GeometryModel3D { Geometry = mesh };
            _parts.Add(part, model);
            _model.Children.Add(model);
        }
        _points = meshes.Values.SelectMany(m => m.Positions).Distinct().ToArray();
        Recolor();
        FitCamera();
    }

    private void Recolor()
    {
        foreach (var (part, model) in _parts)
        {
            var hex = (Materials ?? VehiclePreviewMaterials.Steel).ColorFor(part);
            var color = (Color)System.Windows.Media.ColorConverter.ConvertFromString(hex);
            var surface = new DiffuseMaterial(new SolidColorBrush(color));
            surface.Freeze();
            model.Material = surface;
        }
    }

    public void SetView(VehicleView view)
    {
        (_yaw, _pitch) = view switch
        {
            VehicleView.Front => (0, 0),
            VehicleView.Top => (0, 90),
            VehicleView.Side => (90, 0),
            _ => (DefaultYaw, DefaultPitch)
        };
        _panX = _panY = 0;
        _zoom = 1;
        FitCamera();
    }

    public void Orbit(double yawDegrees, double pitchDegrees)
    {
        _yaw = Math.IEEERemainder(_yaw + yawDegrees, 360);
        _pitch = Math.Clamp(_pitch + pitchDegrees, -89, 89);
        FitCamera();
    }

    public void ZoomBy(double factor)
    {
        if (!double.IsFinite(factor) || factor <= 0) return;
        _zoom = Math.Clamp(_zoom * factor, .45, 12);
        FitCamera(animate: true);
    }

    private void FitCamera(bool animate = false)
    {
        if (_points.Length == 0 || ActualWidth < 1 || ActualHeight < 1) return;
        var (sy, cy) = Math.SinCos(_yaw * Math.PI / 180);
        var (sp, cp) = Math.SinCos(_pitch * Math.PI / 180);
        var from = new Vector3D(sy * cp, sp, cy * cp);
        var right = new Vector3D(cy, 0, -sy);
        var up = Vector3D.CrossProduct(from, right);
        var xmin = double.PositiveInfinity;
        var xmax = double.NegativeInfinity;
        var ymin = xmin;
        var ymax = xmax;
        double far = 1;
        foreach (var point in _points)
        {
            var p = (Vector3D)point;
            double x = Vector3D.DotProduct(right, p), y = Vector3D.DotProduct(up, p);
            xmin = Math.Min(xmin, x);
            xmax = Math.Max(xmax, x);
            ymin = Math.Min(ymin, y);
            ymax = Math.Max(ymax, y);
            far = Math.Max(far, Math.Abs(Vector3D.DotProduct(from, p)));
        }
        var target = right * ((xmin + xmax) / 2 + _panX) + up * ((ymin + ymax) / 2 + _panY);
        var width = Math.Max(xmax - xmin, (ymax - ymin) * ActualWidth / ActualHeight) * 1.075 / _zoom;
        _camera.Position = (Point3D)(target + from * (far * 2));
        _camera.LookDirection = -from;
        _camera.UpDirection = up;
        _camera.NearPlaneDistance = 1;
        _camera.FarPlaneDistance = far * 4;
        var previousWidth = _camera.Width;
        _camera.BeginAnimation(OrthographicCamera.WidthProperty, null);
        _camera.Width = width;
        if (animate && IsVisible && SystemParameters.ClientAreaAnimation)
            _camera.BeginAnimation(OrthographicCamera.WidthProperty,
                new DoubleAnimation(previousWidth, width, TimeSpan.FromMilliseconds(105))
                {
                    EasingFunction = new QuadraticEase { EasingMode = EasingMode.EaseOut },
                    FillBehavior = FillBehavior.Stop
                });
    }

    public void Pan(double xPixels, double yPixels)
    {
        if (ActualWidth < 1) return;
        _panX -= xPixels * _camera.Width / ActualWidth;
        _panY += yPixels * _camera.Width / ActualWidth;
        FitCamera();
    }

    protected override void OnMouseDown(MouseButtonEventArgs e)
    {
        base.OnMouseDown(e);
        if (e.ChangedButton is not (MouseButton.Left or MouseButton.Right) || Preview == null) return;
        Focus();
        if (!CaptureMouse()) return;
        _dragStart = e.GetPosition(this);
        _pan = e.ChangedButton == MouseButton.Right;
        Cursor = _pan ? Cursors.SizeAll : Cursors.ScrollAll;
        e.Handled = true;
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (!IsMouseCaptured) return;
        var p = e.GetPosition(this);
        var delta = p - _dragStart;
        _dragStart = p;
        if (_pan) Pan(delta.X, delta.Y);
        else Orbit(-delta.X * .45, delta.Y * .38);
        e.Handled = true;
    }

    protected override void OnMouseUp(MouseButtonEventArgs e)
    {
        base.OnMouseUp(e);
        if (!IsMouseCaptured || e.ChangedButton != (_pan ? MouseButton.Right : MouseButton.Left)) return;
        ReleaseMouseCapture();
        e.Handled = true;
    }

    protected override void OnLostMouseCapture(MouseEventArgs e)
    {
        base.OnLostMouseCapture(e);
        Cursor = Cursors.Hand;
    }

    protected override void OnMouseWheel(MouseWheelEventArgs e)
    {
        base.OnMouseWheel(e);
        ZoomBy(Math.Pow(1.14, e.Delta / 120.0));
        e.Handled = true;
    }

    protected override void OnKeyDown(System.Windows.Input.KeyEventArgs e)
    {
        base.OnKeyDown(e);
        switch (e.Key)
        {
            case Key.Left: Orbit(-8, 0); break;
            case Key.Right: Orbit(8, 0); break;
            case Key.Up: Orbit(0, 6); break;
            case Key.Down: Orbit(0, -6); break;
            case Key.Add or Key.OemPlus: ZoomBy(1.14); break;
            case Key.Subtract or Key.OemMinus: ZoomBy(1 / 1.14); break;
            case Key.Home: SetView(VehicleView.Reset); break;
            default: return;
        }
        e.Handled = true;
    }
}
