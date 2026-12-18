using System.Diagnostics;
using System.IO;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using LlmWpfPrototype;
using static LlmWpfPrototype.Research.Paired.PairedSource;
using Button = System.Windows.Controls.Button;
using ComboBox = System.Windows.Controls.ComboBox;
using TextBox = System.Windows.Controls.TextBox;
using TabControl = System.Windows.Controls.TabControl;
using CheckBox = System.Windows.Controls.CheckBox;
using Brush = System.Windows.Media.Brush;
using BrushConverter = System.Windows.Media.BrushConverter;
using Label = System.Windows.Controls.Label;
using Color = System.Windows.Media.Color;
using Orientation = System.Windows.Controls.Orientation;
namespace LlmWpfPrototype.Research.Paired;


internal sealed partial class Desk
{
    // The existing window owns the input handlers, visual styles and figure.
    // Mount only its content in an isolated host. Do not trigger its Loaded calculation.
    private readonly SectionLabWindow lab=new();
    private readonly Grid root;
    private readonly JsonNode orig,figures,evidence;
    private readonly JsonNode bridges;
    private readonly JsonArray history;
    private readonly double[] source;
    private readonly TextBox[] fields;
    private readonly TextBox pressure=new(){Text="125"};
    private readonly CheckBox newLoad=new(){Content="新工况预检允许修改载荷和风压",Margin=new Thickness(0,7,0,4)};
    private readonly ComboBox choices=new(){Margin=new Thickness(0,5,0,10)};
    private readonly ComboBox load=new(),mode=new();
    private readonly Button run,save,undo,shorter,longer,other,examine,viewCad,viewField,nextHistory;
    private readonly TextBlock info=new(){TextWrapping=TextWrapping.Wrap,FontSize=12.3,LineHeight=19};
    private readonly List<Option> options=[];
    private readonly Stack<int> previous=new();
    private Option? active;
    private bool changed=false,quiet=true,busy=false;
    public DeskMode Mode => DeskMode.HistoricalReplay;
    internal bool Busy => busy;
    private bool original=true;
    private int generation;
    internal static readonly string[] BridgeKeys=["rail_gauge_mm","deck_total_width_mm","bottom_width_mm","web_top_width_mm","girder_height_mm",
        "walkway_to_soffit_mm","wing_root_thick_mm","wing_tip_thick_mm","max_reach_mm","min_clearance_mm","rated_load_kn"];
    private static bool Testing => false;
    private sealed record Option(int Id,int Size,int Arm,int Mid,int Sides,string Hash,JsonNode Data,JsonNode? Computed);
    private T Element<T>(string name)where T:FrameworkElement => (root.FindName(name)??lab.FindName(name))as T??throw new InvalidDataException(name);
    private void Set(string k,string s)=>Element<TextBlock>(k).Text=s;
    private static Brush Color(string value)=>(Brush)new BrushConverter().ConvertFromString(value)!;
    private static Button ActionButton(string text,Action action){
        var b=new Button{Content=text,Padding=new Thickness(11,5,11,5),Margin=new Thickness(0,0,7,0),MinHeight=32,FontSize=12.5};
        b.Click+=(_,_)=>action();
        return b;
    }
    private static TextBlock Label(string text,double size=12.5)=>new(){Text=text,FontSize=size,TextWrapping=TextWrapping.Wrap,
        Margin=new Thickness(0,8,0,4),Foreground=Color("#354B60"),LineHeight=size*1.55};
    private static T Parent<T>(FrameworkElement x)where T:FrameworkElement {
        for(var p=x.Parent as FrameworkElement;p!=null;p=p.Parent as FrameworkElement)
            if(p is T t)return t;
        throw new InvalidDataException("原界面布局有变。");
    }
    public Desk(JsonNode initial,JsonNode section,JsonArray history,JsonNode data)
    {
        orig=initial;figures=section;this.history=history;evidence=data;
        bridges=Read("bridges");
        Check(!B(bridges["release"])&&I(bridges["calls"])==0&&S(bridges["source"])==S(evidence["signature"])&&
            S(bridges["anchor"]!["study"])==S(data["vehicles"]![0]!["study"])&&
            bridges["vehicles"]!.AsArray().Count==2&&S(bridges["protocol"])==S(bridges["anchor"]!["protocol"]),
            "换桥实算与主研究记录不对应。");
        source=orig["brief"]!.AsArray().Take(12).Select(D).ToArray();
        root=(Grid)lab.Content;
        fields=BridgeKeys.Select(Element<TextBox>).Append(pressure).ToArray();
        pressure.Name="PairedPressure";
        choices.Name="PairedVariants";info.Name="PairedNotice";
        Element<ComboBox>("Examples").SelectedIndex=0;
        Element<TextBox>("Prompt").Clear();
        Element<TextBox>("CaseName").Text="本地断面诊断";
        foreach(var k in new[]{"Shape","RailMode","Section","Objective"})Element<ComboBox>(k).SelectedIndex=0;
        foreach(var k in new[]{"Soffit","WebTarget","WingTarget","AllowArm","RequireCorner"})Element<CheckBox>(k).IsChecked=true;
        foreach(string k in new[]{"step_mm","max_arm_mm"})Element<TextBox>(k).Text=k=="step_mm"?"10":"100";
        var inputs=Element<StackPanel>("Inputs");
        var keep=new HashSet<UIElement>();
        foreach(var box in fields.Take(11)){
            FrameworkElement e=box;
            while(e.Parent!=inputs)e=(FrameworkElement)e.Parent;
            keep.Add(e);
        }
        foreach(UIElement e in inputs.Children)if(!keep.Contains(e))e.Visibility=Visibility.Collapsed;
        Element<ComboBox>("RailMode").IsEnabled=false;
        var top=Element<StackPanel>("TopActions");top.Children.Clear();
        top.Children.Add(ActionButton("还原原桥",()=>Restore(3)));
        nextHistory=ActionButton("回放原决策",AdvanceHistory);
        nextHistory.Name="PairedNextDecision";
        nextHistory.ToolTip="仅复现原桥 ChatGPT 已采用的选择。请先还原原桥并选三种端载及两档偏载。";
        top.Children.Add(nextHistory);
        top.Children.Add(ActionButton("ChatGPT 六次记录",()=>Open("history")));
        top.Children.Add(ActionButton("实算对照",()=>Open(original?"report":"bridges")));
        var title=Label("1. 方案调整与复核",16);title.FontWeight=FontWeights.SemiBold;
        var front=new StackPanel();front.Children.Add(title);
        // These three selectors operate on solved variants. The native form should only
        // invalidate a calculation when an actual engineering input changes.
        front.AddHandler(System.Windows.Controls.Primitives.Selector.SelectionChangedEvent,
            new SelectionChangedEventHandler((_,e)=>e.Handled=true));
        front.Children.Add(choices);
        var changes=new WrapPanel();
        shorter=ActionButton("缩短 10",()=>Change(-10,false));
        longer=ActionButton("加长 10",()=>Change(10,false));
        other=ActionButton("换截面",()=>Change(0,true));
        undo=ActionButton("撤回",Undo);
        undo.Name="PairedUndo";
        foreach(var x in new[]{shorter,longer,other,undo})changes.Children.Add(x);
        front.Children.Add(changes);
        front.Children.Add(Label("每侧伸臂调节量以 mm 计。撤回可查看上一个方案。",11.8));
        var boxes=new Grid{Margin=new Thickness(0,4,0,7)};
        boxes.ColumnDefinitions.Add(new(){Width=new GridLength(1.3,GridUnitType.Star)});
        boxes.ColumnDefinitions.Add(new());
        foreach(var text in new[]{"三种端载取包络","原端部节点","塔脚等分","塔顶板面压"})mode.Items.Add(text);
        foreach(var text in new[]{"两档偏载","15 kN","20 kN"})load.Items.Add(text);
        mode.Margin=new Thickness(0,0,8,0);mode.SelectedIndex=load.SelectedIndex=0;
        boxes.Children.Add(mode);Grid.SetColumn(load,1);boxes.Children.Add(load);front.Children.Add(boxes);
        info.Foreground=Color("#205D65");front.Children.Add(new Border{Background=Color("#EAF5F4"),CornerRadius=new CornerRadius(5),Padding=new Thickness(10,7,10,7),Child=info});
        front.Children.Add(Label("修改普通箱梁断面",15));
        front.Children.Add(newLoad);
        newLoad.Checked+=(_,e)=>{e.Handled=true;fields[10].IsReadOnly=fields[11].IsReadOnly=false;};
        newLoad.Unchecked+=(_,e)=>{
            e.Handled=true;fields[10].IsReadOnly=fields[11].IsReadOnly=true;
            if(!quiet){fields[10].Text=source[10].ToString("R");fields[11].Text=source[11].ToString("R");}
        };
        inputs.Children.Insert(0,front);
        var windRow=new Grid();
        windRow.ColumnDefinitions.Add(new());
        windRow.ColumnDefinitions.Add(new());
        var windLabel=Label("工作风压 (Pa)");
        windLabel.Margin=new Thickness(0,4,0,4);
        pressure.Margin=new Thickness(5,3,0,3);
        Grid.SetColumn(pressure,1);
        windRow.Children.Add(windLabel);windRow.Children.Add(pressure);
        inputs.Children.Add(windRow);
        inputs.Children.Add(Label("固定轨距、双臂对称、壁厚 5 mm。换桥后重新初筛，只有输入、构型和命令流全部一致才显示本桥实算。"));
        var quick=new WrapPanel{Margin=new Thickness(0,7,0,3)};
        foreach((int g,int b) in new[]{(4200,16410),(4500,16410),(4200,16800),(4500,16800)}){
            var link=ActionButton($"{g} / {b}",()=>FillPair(g,b));link.ToolTip="仅替换轨距与桥宽，保留其他字段。";
            link.Width=144;link.Margin=new Thickness(0,0,7,5);quick.Children.Add(link);
        }
        inputs.Children.Add(Label("快速填写轨距 / 桥宽 (mm)"));inputs.Children.Add(quick);
        var old=Element<Button>("SolveBtn");
        run=ActionButton("重新初筛并预检 APDL",()=>_=Replan(false));run.Style=old.Style;run.Height=38;
        run.Name="PairedPreview";
        Parent<Border>(old).Child=run;
        var bottom=Parent<Border>(Element<Button>("NativeBtn"));
        var strip=new WrapPanel();bottom.Child=strip;
        examine=ActionButton("查看工况",()=>Open("cases"));
        viewCad=ActionButton("三维装配",()=>Open("cad"));viewField=ActionButton("梁位移",()=>Open("field"));
        examine.Name="PairedResults";viewCad.Name="PairedCad";viewField.Name="PairedField";
        mode.Name="PairedEndMode";load.Name="PairedEccentric";
        save=ActionButton("保存名义命令流",()=>_=Replan(true));
        save.Name="PairedSave";
        strip.Children.Add(examine);strip.Children.Add(viewCad);strip.Children.Add(viewField);strip.Children.Add(save);
        strip.Children.Add(ActionButton("改型数据",()=>Open(original?"data":"bridgeData")));
        strip.Children.Add(ActionButton("决策复核",()=>Open("audit")));
        var tabs=Element<TabControl>("Details");tabs.Height=174;
        var names=new[]{"反馈与限制","端载对照","三维与网格","决策出处"};
        for(int i=0;i<4;i++)((TabItem)tabs.Items[i]).Header="  "+names[i]+"  ";
        AttachRecheck(tabs);
        AttachAdvice(tabs);
        AttachMass(tabs);
        // This workbench never opens the active user's model or reads chat history.
        foreach(var field in fields)field.TextChanged+=(_,e)=>{e.Handled=true;Invalidate();};
        choices.SelectionChanged+=(_,_)=>{if(!quiet&&choices.SelectedIndex>=0)Choose(choices.SelectedIndex,true);};
        mode.SelectionChanged+=(_,_)=>{if(!quiet&&!changed){Display();UpdateButtons();}};
        load.SelectionChanged+=(_,_)=>{if(!quiet&&!changed){Display();UpdateButtons();}};
        lab.Content=null;
        Restore(3);
    }
    public void Adopt(double[] values){
        Check(values.Length==BridgeKeys.Length && !busy,"断面参数不完整。");
        quiet=true;generation++;
        newLoad.IsChecked=true;newLoad.IsEnabled=false;
        for(int i=0;i<values.Length;i++)fields[i].Text=values[i].ToString("R",CultureInfo.InvariantCulture);
        pressure.Clear();quiet=false;
        changed=true;original=false;
        Empty("来自当前断面的 11 项输入","请补填工作风压 (Pa) 后重新预检。按普通箱梁、固定轨距、两侧对称、两端参考半径和双截面筛选，当前未加载原桥受力结果。");
        Element<ScrollViewer>("EditorScroll").ScrollToEnd();
        pressure.Focus();
    }
    public Window HostWindow(bool qa){
        var area=SystemParameters.WorkArea;
        var scroll=new ScrollViewer{HorizontalScrollBarVisibility=ScrollBarVisibility.Auto,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,Content=root};
        root.MinWidth=1060;root.MinHeight=732;
        scroll.SizeChanged+=(_,_)=>{
            bool low=scroll.ActualHeight<root.MinHeight,thin=scroll.ActualWidth<root.MinWidth;
            root.Width=Math.Max(root.MinWidth,Math.Floor(scroll.ActualWidth)-(low?20:0));
            root.Height=Math.Max(root.MinHeight,Math.Floor(scroll.ActualHeight)-(thin?20:0));
        };
        var window=new Window{Title="桥梁检查车 · 断面工作台 | 改型、换桥与实算复核 · 本地研究扩展",Resources=lab.Resources,
            Content=scroll,FontFamily=lab.FontFamily,FontSize=lab.FontSize,
            MinWidth=Math.Min(area.Width,1090),MinHeight=Math.Min(area.Height,793),Width=Math.Min(area.Width,1440),
            Height=Math.Min(area.Height,925),WindowStartupLocation=WindowStartupLocation.CenterScreen,UseLayoutRounding=true};
        if(area.Height<850||area.Width<1100)window.WindowState=WindowState.Maximized;
        if(qa){window.Opacity=0;window.ShowInTaskbar=false;window.ShowActivated=false;}
        window.Closing+=(_,e)=>{if(busy){e.Cancel=true;Set("Status",archiving?"本机正在归档，请等待原路径核对完成。":solving?
            "本机正在复算，请等待结果核对完成。":asking?"请等待本次方案建议返回。":"本地预检正在收尾，请稍候。");}};
        return window;
    }
}
