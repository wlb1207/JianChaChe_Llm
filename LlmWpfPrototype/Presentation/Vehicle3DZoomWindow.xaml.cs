using System.Windows;

namespace LlmWpfPrototype.Presentation;

public partial class Vehicle3DZoomWindow : Window
{
    public Vehicle3DZoomWindow() => InitializeComponent();

    private void View_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: VehicleView view }) ZoomVehicle3D.SetView(view);
    }
}
