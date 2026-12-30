using System.Windows;
using System.Windows.Controls;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;

namespace LlmWpfPrototype.Views;

public partial class L4Workbench : System.Windows.Controls.UserControl
{
    public L4Workbench()
    {
        InitializeComponent();
        Loaded += (_, _) =>
        {
            M4FacadeBridgeService.NativeBusyChanged += RefreshLiveCommands;
            RefreshLiveCommands();
        };
        Unloaded += (_, _) => M4FacadeBridgeService.NativeBusyChanged -= RefreshLiveCommands;
    }

    private void RefreshLiveCommands() =>
        Dispatcher.InvokeAsync(() => (DataContext as L4WorkbenchViewModel)?.NotifyLiveCommands());

    private int _layout;

    private void Page_Checked(object sender, RoutedEventArgs e)
    {
        Scroller?.ScrollToTop();
        if (sender == ProductionPage) (DataContext as L4WorkbenchViewModel)?.RefreshDeliveryFiles();
    }

    private void DeliveryFiles_MouseEnter(object sender, System.Windows.Input.MouseEventArgs e) =>
        (DataContext as L4WorkbenchViewModel)?.RefreshDeliveryFiles();

    private void NormAlert_IsVisibleChanged(object sender, DependencyPropertyChangedEventArgs e)
    {
        if (e.NewValue is true) Scroller.ScrollToTop();
    }

    private void Review_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        if (!e.WidthChanged || sender is not Grid grid || e.NewSize.Width <= 0) return;
        var wide = e.NewSize.Width >= 960;
        var second = grid.Children[1];
        grid.ColumnDefinitions[0].Width = wide && grid == NormPanel
            ? new GridLength(370) : new GridLength(1.14, GridUnitType.Star);
        grid.ColumnDefinitions[1].Width = new GridLength(wide ? 1 : 0, GridUnitType.Star);
        Grid.SetColumn(second, wide ? 1 : 0);
        Grid.SetRow(second, wide ? 0 : 1);
    }

    private void ClauseWarning_IsVisibleChanged(object sender, DependencyPropertyChangedEventArgs args)
    {
        if (args.NewValue is true)
            Dispatcher.InvokeAsync(() =>
            {
                if (ClauseWarning.IsVisible) ClauseWarning.BringIntoView(new Rect(0, 0, ClauseWarning.ActualWidth,
                    Math.Min(ClauseWarning.ActualHeight, Scroller.ViewportHeight)));
            }, System.Windows.Threading.DispatcherPriority.Loaded);
    }

    private void TraceScroller_PreviewMouseWheel(object sender, System.Windows.Input.MouseWheelEventArgs e)
    {
        if (e.Delta > 0 ? TraceScroller.VerticalOffset > 0 : TraceScroller.VerticalOffset < TraceScroller.ScrollableHeight)
            return;
        Scroller.ScrollToVerticalOffset(Scroller.VerticalOffset - e.Delta);
        e.Handled = true;
    }

    private void Columns_SizeChanged(object sender, SizeChangedEventArgs args)
    {
        var layout = args.NewSize.Width >= 1120 ? 3 : args.NewSize.Width >= 810 ? 2 : 1;
        if (_layout == layout) return;
        _layout = layout;
        var columns = Columns.ColumnDefinitions;
        columns[1].Width = new GridLength(layout >= 2 ? 1.35 : 0, GridUnitType.Star);
        columns[2].Width = new GridLength(layout == 3 ? 1 : 0, GridUnitType.Star);
        Grid.SetColumn(Center, layout == 1 ? 0 : 1);
        Grid.SetRow(Center, layout == 1 ? 1 : 0);
        Grid.SetColumn(Evidence, layout == 3 ? 2 : 0);
        Grid.SetColumnSpan(Evidence, layout == 2 ? 2 : 1);
        Grid.SetRow(Evidence, 3 - layout);
    }
}
