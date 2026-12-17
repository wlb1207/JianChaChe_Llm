using System.IO;
using System.Windows;
using LlmWpfPrototype.Research.Paired;
using TextBox = System.Windows.Controls.TextBox;

namespace LlmWpfPrototype;

// Additional commands of the existing v3 SectionLabWindow.
public partial class SectionLabWindow
{
    private Window? _paired;
    private void OpenPairedStudy(object sender, RoutedEventArgs e) => ReviewPaired(false);
    private void ImportPairedStudy(object sender, RoutedEventArgs e) => ReviewPaired(true);

    private double[] PairedNumbers()
    {
        if (_busy || _executing || _loading)
            throw new InvalidDataException("请等当前断面计算结束。");
        if (_promptDirty)
            throw new InvalidDataException("文字需求已修改。请先提取或清空文字，避免带入旧表单。");
        if (Shape.SelectedIndex != 0 || RailMode.SelectedIndex != 0)
            throw new InvalidDataException("预检限普通箱梁和固定轨距。当前断面保留在原工作台。");
        if (Soffit.IsChecked != true || WebTarget.IsChecked != true || WingTarget.IsChecked != true)
            throw new InvalidDataException("检修范围与复核模板不同。当前范围已保留，不自动替换。");
        if (new TextBox[] { Obstacles, LeftLand, RightLand, WalkMin, WalkMax, max_width_mm, max_platform_delta_mm,
                n1, n2, arm_mm, deflection_reserve_pct }.Any(t => !string.IsNullOrWhiteSpace(t.Text)) ||
            Section.SelectedIndex != 0 || Objective.SelectedIndex != 0 || AllowArm.IsChecked != true ||
            Number(step_mm.Text) != 10 || Number(max_arm_mm.Text) != 100 || Number(min_reserve_mm.Text) != 0)
            throw new InvalidDataException("当前有单独的检修、构型或搜索约束，不能直接套用双截面预检模板。原设置保留。");
        var values = Desk.BridgeKeys.Select(k => Number(Field(k).Text)).ToArray();
        if (values.Any(v => v <= 0 || v >= 1e7 || Math.Round(v, 6) != v) ||
            values[0] >= values[1] || values[2] > values[3] || values[3] > values[1] ||
            values[7] > values[6] || values[6] >= values[4])
            throw new InvalidDataException("请核对断面和载荷，数值需大于零并最多保留六位小数。");
        return values;
    }

    private void ReviewPaired(bool import)
    {
        try
        {
            if (_paired?.IsVisible == true)
            {
                if (_paired.WindowState == WindowState.Minimized) _paired.WindowState = WindowState.Normal;
                _paired.Activate();
                Status.Text = "已有独立复核窗口。关闭后可重新带入表单，原输入不受影响。";
                return;
            }
            var fields = import ? PairedNumbers() : null;
            var desk = PairedSource.Create();
            desk.Connect(_model);
            if (fields != null) desk.Adopt(fields);
            var window = desk.HostWindow(Opacity == 0);
            window.Owner = this;
            window.Title = import ? "断面预检 · 改型与复算" : "同桥改型 · 实算与方案建议";
            void WaitForWork(object? s, System.ComponentModel.CancelEventArgs args)
            {
                if (!desk.Busy) return;
                args.Cancel = true;
                Status.Text = "请等待复核窗口中的任务结束。";
            }
            Closing += WaitForWork;
            window.Closed += (_, _) => { Closing -= WaitForWork; _paired = null; };
            _paired = window;
            window.Show();
            Status.Text = import ? "已带入 11 项数值，预检快照独立于当前表单。未发送文字或图片。" :
                "正在查看单桥历史记录。当前表单未改动。";
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or System.Text.Json.JsonException
            or UnauthorizedAccessException or ArgumentException or InvalidOperationException)
        {
            Status.Text = ex is InvalidDataException ? ex.Message :
                "未能读取本地研究数据，请核对资料版本和路径。现有断面功能仍可用。";
        }
    }
}
