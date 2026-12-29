using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Encodings.Web;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using Microsoft.Win32;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.ViewModels;
using Button = System.Windows.Controls.Button;
using TextBox = System.Windows.Controls.TextBox;
using ComboBox = System.Windows.Controls.ComboBox;
using CheckBox = System.Windows.Controls.CheckBox;
using Color = System.Windows.Media.Color;
using OpenFileDialog = Microsoft.Win32.OpenFileDialog;
using SaveFileDialog = Microsoft.Win32.SaveFileDialog;
using Application = System.Windows.Application;
namespace LlmWpfPrototype;

public partial class SectionLabWindow : Window
{
    private readonly ILlmService? _model;
    private readonly L4WorkbenchViewModel _workbench = new();
    private bool _busy, _loading=true, _executing, _promptDirty;
    private JsonNode? _response;
    private string? _case, _sideBmpPath, _isoBmpPath;
    private readonly string[] _examples;
    private static readonly string[] Objectives=["compact","reserve","access","landing"];
    private static readonly string[] Sections=["auto","S0","S1","S2","S3"];
    private static readonly string[] Dims=["girder_height_mm","rail_gauge_mm","walkway_to_soffit_mm","rated_load_kn",
        "min_clearance_mm","max_reach_mm","deck_total_width_mm","bottom_width_mm","web_top_width_mm",
        "wing_root_thick_mm","wing_tip_thick_mm","nose_tip_height_mm"];
    private static readonly string[] Extra=["step_mm","max_arm_mm","min_reserve_mm","max_width_mm","max_platform_delta_mm",
        "rail_margin_mm","n1","n2","arm_mm","deflection_reserve_pct"];
    private static readonly JsonSerializerOptions Pretty=new() {WriteIndented=true,Encoder=JavaScriptEncoder.UnsafeRelaxedJsonEscaping, TypeInfoResolver=new System.Text.Json.Serialization.Metadata.DefaultJsonTypeInfoResolver()};
    private static readonly CultureInfo Inv=CultureInfo.InvariantCulture;
    private static readonly string Root=LocateRoot();
    private static readonly string Engine=Path.Combine(Root,"ThesisExperiments","Ch5_CrossSectionDesign");
    private static string LocateRoot() => AppPaths.RepositoryRoot ?? AppContext.BaseDirectory;
    private static string Value(JsonNode? node,string key,string fallback="")=>node?[key]?.ToString()??fallback;
    private static double N(JsonNode? node,string key)=>node?[key]?.GetValue<double>()??0;
    private static bool B(JsonNode? node,string key,bool fallback=false)=>node?[key]?.GetValue<bool>()??fallback;
    private static string F(JsonNode? node,string key,string format="0.##")=>node?[key]==null?"—":N(node,key).ToString(format,Inv);
    private static string Num(JsonNode? n)=>n==null?"":n.GetValue<double>().ToString("0.########",Inv);
    private static string Pair(JsonNode? a)=>a is JsonArray lines ? string.Join(" ",lines.Select(Num)):"";
    private static string Size(JsonNode? a)=>a is JsonArray lines ? string.Join("×",lines.Select(Num)):"—";
    private static string Sign(double n)=>n.ToString("+0.##;-0.##;0",Inv);
    private static SolidColorBrush Ink(string rgb)=>new((Color)System.Windows.Media.ColorConverter.ConvertFromString(rgb));
    private TextBox Field(string key)=>(TextBox)FindName(key);
    private static string Lines(JsonNode? rows)=>rows is JsonArray a?
        string.Join(Environment.NewLine,a.Select(n=>string.Join(" ",n!.AsArray().Select(v=>v!.GetValueKind()==JsonValueKind.Number?Num(v):v.ToString() switch {"soffit"=>"梁底","web"=>"腹板","wing_soffit"=>"翼缘底","skip"=>"仅避让",_=>v.ToString()})))):"";
    public SectionLabWindow(ILlmService? model=null) : this(model, autoCalculateExample: true) { }

    internal SectionLabWindow(ILlmService? model, bool autoCalculateExample)
    {
        _model=model;
        InitializeComponent();
        LabWorkbench.DataContext = _workbench;
        Width=Math.Max(MinWidth,Math.Min(Width,SystemParameters.WorkArea.Width-24));
        Height=Math.Max(MinHeight,Math.Min(Height,SystemParameters.WorkArea.Height-30));
        _examples=Directory.GetFiles(Path.Combine(Engine,"examples"),"*.json").OrderBy(f=>f,StringComparer.Ordinal).ToArray();
        Examples.Items.Add("新建空白需求");
        foreach(var path in _examples) Examples.Items.Add("示例  "+Path.GetFileNameWithoutExtension(path).Replace('_',' '));
        Examples.SelectedIndex=1;
        Inputs.AddHandler(System.Windows.Controls.Primitives.TextBoxBase.TextChangedEvent,new TextChangedEventHandler(InputChanged));
        Inputs.AddHandler(Selector.SelectionChangedEvent,new SelectionChangedEventHandler(SelectionEdited));
        Inputs.AddHandler(ToggleButton.CheckedEvent,new RoutedEventHandler(CheckEdited));
        Inputs.AddHandler(ToggleButton.UncheckedEvent,new RoutedEventHandler(CheckEdited));
        ApplyRequest(ReadExample(1));
        Prompt.Text="普通箱梁，桥宽16.44m，梁底宽7.4m，腹板顶宽11m，梁高3.4m，翼缘根厚450mm，端厚250mm，固定轨距4.2m，走道距梁底2m，载荷15kN，检修梁底、腹板和翼缘底，净距至少150mm，检修距离不超过3.3m。";
        _loading=false;
        if (autoCalculateExample)
            Loaded+=async (_,_)=>{if(_response==null&&!_busy&&!_workbench.IsOpen) await CalculateCore();};
        Closed+=(_,_)=>_workbench.CloseCommand.Execute(null);
        Closing+=(_,e)=>{if(_executing){e.Cancel=true;Status.Text="本机程序正在计算，请等待本次作业完成。";}};
    }
    private JsonNode ReadExample(int index)=>JsonNode.Parse(File.ReadAllText(_examples[index-1],Encoding.UTF8))!;
    private void InputChanged(object sender,TextChangedEventArgs e)
    {
        if(e.OriginalSource is not TextBox box || _loading || _busy)return;
        if(box==Prompt)
        {
            InvalidateProposal();
            _promptDirty=!string.IsNullOrWhiteSpace(Prompt.Text);
            SourceInfo.Text=_promptDirty?"文字已编辑。请先提取，或清空文字后使用表单。":"计算使用下方表单。";
            Status.Text=SourceInfo.Text;
            return;
        }
        InvalidateProposal();
    }
    private void CheckEdited(object sender,RoutedEventArgs e)
    {
        if(_loading || _busy || e.OriginalSource is not CheckBox c || c==PatchMode)return;
        InvalidateProposal();
    }
    private void SelectionEdited(object sender,SelectionChangedEventArgs e)
    {
        if(_loading || _busy || e.OriginalSource is not ComboBox c || c==Examples)return;
        InvalidateProposal();
    }
    private void UpdateVisibility()
    {
        Visibility Show(bool ok)=>ok?Visibility.Visible:Visibility.Collapsed;
        BoxGeometry.Visibility=Show(Shape.SelectedIndex!=2);
        Web.Visibility=Wings.Visibility=Show(Shape.SelectedIndex==0);
        Nose.Visibility=Show(Shape.SelectedIndex==1);
        Custom.Visibility=Show(Shape.SelectedIndex==2);
        rail_gauge_mm.IsEnabled=RailMode.SelectedIndex==0;
        arm_mm.IsEnabled=max_arm_mm.IsEnabled=step_mm.IsEnabled=AllowArm.IsChecked==true;
        SearchSummary.Text=AllowArm.IsChecked==true?
            $"每侧 ±{max_arm_mm.Text} mm，步长 {step_mm.Text} mm。净距额外余量 {min_reserve_mm.Text} mm。":"限制为整节斜臂。";
    }
    private void InvalidateProposal()
    {
        UpdateVisibility();
        _response=null; _case=null; _sideBmpPath=null; _isoBmpPath=null;
        FigureViewBar.Visibility=Visibility.Collapsed;
        SetFigureMode(0);
        MeshBtn.Visibility=TryBtn.Visibility=Visibility.Collapsed;
        FeBtn.IsEnabled=NativeBtn.IsEnabled=FolderBtn.IsEnabled=ExportBtn.IsEnabled=false;
        Heading.Text="2. 桥车适配方案";
        foreach(var v in new[]{Metric0,Metric1,Metric2,Metric3})v.Text="—";
        Verdict.Text="等待计算";Pill.Background=Ink("#FFF1F5F9");Verdict.Foreground=Ink("#FF475569");
        Decision.Text=SideResults.Text=Sizing.Text=History.Text="";
        Figure.Display(null);Caption.Text="输入已更新，请重新计算。";
        Status.Text="上次结果已失效。请核对输入后重新计算。";
        Details.SelectedIndex=0;
    }
    private void ExampleChanged(object sender, SelectionChangedEventArgs e)
    {
        if(_loading || _busy || Examples.SelectedIndex<0)return;
        if(Examples.SelectedIndex==0){ClearInputs(sender,e);return;}
        ApplyRequest(ReadExample(Examples.SelectedIndex));
        _loading=true; Prompt.Clear();_loading=false;
        SourceInfo.Text="已载入示例，可用文字补充条件。";
        InvalidateProposal();Status.Text="已载入示例。可修改参数后重新选型。";
    }
    private void ClearInputs(object sender, RoutedEventArgs e)
    {
        _loading=true; Examples.SelectedIndex=0; Prompt.Clear();PatchMode.IsChecked=false;
        ApplyRequest(new JsonObject { ["bridge"]=new JsonObject() });
        _loading=false; Shape.SelectedIndex=-1;RailMode.SelectedIndex=-1;
        InvalidateProposal();TextEntry.IsExpanded=true;EditorScroll.ScrollToHome();
        SourceInfo.Text="先输入带单位的需求，或手工填入下方参数。";
        Status.Text="已清空断面和需求。研究参数保留在搜索范围中，可自行修改。";
    }
    private void ApplyRequest(JsonNode request)
    {
        bool old=_loading;_loading=true;_promptDirty=false;
        try
        {
            var b=request["bridge"]!;var o=request["outline"];var p=request["options"];
            ShapeNote.Text="";
            CaseName.Text=Value(b,"name","新桥梁方案");
            foreach(var k in Dims) Field(k).Text=Num(b[k]);
            Shape.SelectedIndex=o?["left"]!=null?2:b["is_streamlined_box"]==null?-1:B(b,"is_streamlined_box")?1:0;
            RailMode.SelectedIndex=Value(b,"rail_mode") switch { "fixed"=>0,"free"=>1,_=>-1 };
            var targets=b["inspection_targets"]?.AsArray().Select(x=>x!.ToString()).ToArray()??[];
            Soffit.IsChecked=targets.Contains("soffit"); WebTarget.IsChecked=targets.Contains("web");WingTarget.IsChecked=targets.Contains("wing_soffit");
            LeftPts.Text=Lines(o?["left"]); RightPts.Text=Lines(o?["right"]);
            LeftDeck.Text=Num(o?["deck_edges_mm"]?[0]??b["girder_height_mm"]);RightDeck.Text=Num(o?["deck_edges_mm"]?[1]??b["girder_height_mm"]);
            Obstacles.Text=Lines(o?["obstacles"]);
            LeftLand.Text=Pair(p?["landing_mm"]?["left"]);RightLand.Text=Pair(p?["landing_mm"]?["right"]);
            WalkMin.Text=Num(p?["walkway_range_mm"]?[0]);WalkMax.Text=Num(p?["walkway_range_mm"]?[1]);
            Limits.IsExpanded=WalkMin.Text!=""||p?["deflection_reserve_pct"]!=null||p?["arm_mm"]!=null||p?["max_width_mm"]!=null;
            Boarding.IsExpanded=o?["obstacles"]!=null||p?["landing_mm"]!=null;
            foreach(var k in Extra)Field(k).Text=p?[k]!=null?Num(p[k]):k switch {"step_mm"=>"10","max_arm_mm"=>"100","min_reserve_mm"=>"0","rail_margin_mm"=>"600",_=>""};
            Objective.SelectedIndex=Array.IndexOf(Objectives,Value(p,"objective","compact"));
            Section.SelectedIndex=Array.IndexOf(Sections,Value(p,"spec","auto"));
            AllowArm.IsChecked=B(p,"allow_arm",true);RequireCorner.IsChecked=B(p,"require_corner");
            UpdateVisibility();
        }
        finally{_loading=old;}
    }

    private static double Number(string s)
    {
        if(!double.TryParse(s.Trim(),NumberStyles.Float,Inv,out var d)||!double.IsFinite(d))
            throw new InvalidDataException("请输入数字，所有长度用毫米，载荷用千牛。");
        return d;
    }
    private static string[] Split(string row)=>row.Split([' ', '\t',',','，','、'],StringSplitOptions.RemoveEmptyEntries|StringSplitOptions.TrimEntries);
    private static JsonArray Coords(string s, int count)
    {
        var tokens=Split(s);
        if(tokens.Length!=count)throw new InvalidDataException($"请逐行填写 {count} 个坐标数值。");
        var row=new JsonArray();
        foreach(var t in tokens)row.Add(Number(t));
        return row;
    }
    private static JsonArray ReadLines(string text,bool labels)
    {
        var rows=new JsonArray();
        foreach(var row in text.Split(['\r','\n',';','；'],StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries))
        {
            if(!labels)rows.Add(Coords(row,4));
            else if(rows.Count==0)rows.Add(Coords(row,2));
            else
            {
                var a=Split(row);
                if(a.Length!=3)throw new InvalidDataException("每个轮廓点需给出向外距离、相对梁底高度、段名。");
                rows.Add(new JsonArray(Number(a[0]),Number(a[1]),a[2]));
            }
        }
        return rows;
    }
    private JsonObject Collect()
    {
        var b=new JsonObject {["name"]=CaseName.Text.Trim(),["rail_mode"]=RailMode.SelectedIndex switch {0=>"fixed",1=>"free",_=>null}};
        if(Shape.SelectedIndex>=0&&Shape.SelectedIndex<2)b["is_streamlined_box"]=Shape.SelectedIndex==1;
        var target=new JsonArray();
        if(Soffit.IsChecked==true)target.Add("soffit");if(WebTarget.IsChecked==true)target.Add("web");if(WingTarget.IsChecked==true)target.Add("wing_soffit");
        b["inspection_targets"]=target;
        foreach(var k in Dims)
        {
            if(k=="rail_gauge_mm"&&RailMode.SelectedIndex!=0) continue;
            if(k=="nose_tip_height_mm"&&Shape.SelectedIndex!=1)continue;
            if(k=="web_top_width_mm"&&Shape.SelectedIndex!=0)continue;
            if((k is "wing_root_thick_mm" or "wing_tip_thick_mm")&&Shape.SelectedIndex!=0&&
                (Shape.SelectedIndex!=1||string.IsNullOrWhiteSpace(Field(k).Text)))continue;
            if((k is "bottom_width_mm" or "deck_total_width_mm")&&Shape.SelectedIndex==2)continue;
            var val=Field(k).Text;
            b[k]=string.IsNullOrWhiteSpace(val)?null:Number(val);
        }
        if(Section.SelectedIndex<0 || Objective.SelectedIndex<0)throw new InvalidDataException("请选择计算目标和截面规格。");
        var opts=new JsonObject {["spec"]=Sections[Section.SelectedIndex],["objective"]=Objectives[Objective.SelectedIndex],
                                 ["allow_arm"]=AllowArm.IsChecked==true,["require_corner"]=RequireCorner.IsChecked==true};
        foreach(var k in Extra)
        {
            if((k is "max_arm_mm" or "arm_mm" or "step_mm")&&AllowArm.IsChecked!=true)continue;
            if(!string.IsNullOrWhiteSpace(Field(k).Text))opts[k]=Number(Field(k).Text);
            else if(k is "max_arm_mm" or "step_mm" or "rail_margin_mm" or "min_reserve_mm")
                throw new InvalidDataException("请补齐搜索上限、步长、净距余量和布轨退距。");
        }
        if(!string.IsNullOrWhiteSpace(WalkMin.Text)||!string.IsNullOrWhiteSpace(WalkMax.Text))
            opts["walkway_range_mm"]=new JsonArray(Number(WalkMin.Text),Number(WalkMax.Text));
        var land=new JsonObject();
        if(!string.IsNullOrWhiteSpace(LeftLand.Text))land["left"]=Coords(LeftLand.Text,2);
        if(!string.IsNullOrWhiteSpace(RightLand.Text))land["right"]=Coords(RightLand.Text,2);
        if(land.Count>0)opts["landing_mm"]=land;
        var o=new JsonObject();
        if(Shape.SelectedIndex==2)
        {
            o["left"]=ReadLines(LeftPts.Text,true);o["right"]=ReadLines(RightPts.Text,true);
            o["deck_edges_mm"]=new JsonArray(Number(LeftDeck.Text),Number(RightDeck.Text));
        }
        if(!string.IsNullOrWhiteSpace(Obstacles.Text))o["obstacles"]=ReadLines(Obstacles.Text,false);
        var req=new JsonObject {["bridge"]=b,["options"]=opts};
        if(o.Count>0)req["outline"]=o;
        return req;
    }

    private async Task<JsonNode> CallAsync(object payload,bool report=false)
    {
        string py=new[]{@"E:\python3.12.0\python.exe",@"E:\ANSYS_APDL_Workspace\.venv\Scripts\python.exe","python.exe"}.First(p=>File.Exists(p)||p=="python.exe");
        var info=new ProcessStartInfo(py){CreateNoWindow=true,UseShellExecute=false,WorkingDirectory=Engine,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardOutputEncoding=Encoding.UTF8,StandardInputEncoding=new UTF8Encoding(false),StandardErrorEncoding=Encoding.UTF8};
        foreach(var token in new[]{"-B","-X","utf8","-u",Path.Combine(Engine,"profile_cli.py")})info.ArgumentList.Add(token);
        using var child=Process.Start(info)??throw new InvalidOperationException("无法启动本地设计引擎。");
        var errors=child.StandardError.ReadToEndAsync();
        await child.StandardInput.WriteAsync(JsonSerializer.Serialize(payload,Pretty));
        child.StandardInput.Close();
        string? output=null;
        while(await child.StandardOutput.ReadLineAsync() is string line)
        {
            if(line.StartsWith("@@BRIDGE@@",StringComparison.Ordinal))output=line[10..];
            else if(report)
            {
                History.Text+=line+Environment.NewLine;LogScroller.ScrollToEnd();
                if(line.Length<180)Status.Text=line;
            }
        }
        await child.WaitForExitAsync();
        var err=await errors;
        if(child.ExitCode!=0 || output==null)throw new InvalidDataException("本机计算引擎未完成。"+(err.Split('\n',StringSplitOptions.RemoveEmptyEntries).LastOrDefault()??""));
        var obj=JsonNode.Parse(output)!;
        if(!B(obj,"ok"))throw new InvalidDataException(Value(obj,"error"));
        return obj["data"]!;
    }
    private void Busy(bool on)
    {
        _busy=on; Progress.Visibility=on?Visibility.Visible:Visibility.Collapsed;
        Inputs.IsEnabled=TopActions.IsEnabled=SolveBtn.IsEnabled=!on;
        NativeBtn.IsEnabled=FeBtn.IsEnabled=ExportBtn.IsEnabled=!on&&_response?["selected"]!=null;
        FolderBtn.IsEnabled=!on&&_case!=null;
        TryBtn.IsEnabled=MeshBtn.IsEnabled=!on;
    }
    private async Task Run(Func<Task> work)
    {
        if(_busy)return;
        Busy(true);
        try{await work();}
        catch(Exception ex){Status.Text="未完成  ·  "+ex.Message;}
        finally{_executing=false;Busy(false);}
    }
    private async void Calculate(object sender,RoutedEventArgs e)=>await CalculateCore();
    private Task CalculateCore()=>Run(async ()=>{
        if(_promptDirty){TextEntry.IsExpanded=true;throw new InvalidDataException("文字已修改，请先提取或清空后再计算。");}
        InvalidateProposal();Status.Text="正在逐侧比较轨距、净距、检修可达性和登临位置…";
        _response=await CallAsync(new {op="solve",request=Collect()});
        DisplayResult(_response);
    });
    private async void ExtractLocal(object sender,RoutedEventArgs e)=>await Extract(false);
    private async void ExtractModel(object sender,RoutedEventArgs e)=>await Extract(true);
    private Task Extract(bool live)=>Run(async ()=>{
        var text=Prompt.Text.Trim();
        if(text.Length==0)throw new InvalidDataException("请先输入需求并注明尺寸单位。");
        string? model=null;
        if(live)
        {
            Status.Text="正在调用已配置的大模型，仅发送上方需求文字。";
            var service=_model??new LlmService(AppConfigLoader.LoadSettings().Llm,new ParameterDictionaryService(new TrussChordSectionConfigService()));
            if(!service.IsLiveLlmAvailable)throw new InvalidDataException("当前没有可用模型，请检查原程序配置或选择本地规则提取。");
            var context=await CallAsync(new {op="prompt"});
            try{model=await service.CompleteAgentPromptAsync(Value(context,"system"),text);}
            catch{throw new InvalidDataException("大模型调用未完成。未切换为本地规则，请检查配置。");}
            if(string.IsNullOrWhiteSpace(model))throw new InvalidDataException("模型返回为空，未修改字段。");
        }
        var result=await CallAsync(new{op="extract",text,model});
        ApplyExtraction(result);
    });
    private void ApplyExtraction(JsonNode result)
    {
        var alerts=result["review"]!.AsArray();
        var source=Value(result,"source")=="LOCAL_RULES"?"本地规则":"大模型提取与本地核对";
        if(B(result,"conflict")||alerts.Count>0)
        {
            SourceInfo.Text=source+"，未写入  ·  "+string.Join("。",alerts.Select(x=>x!.ToString()));
            Status.Text="存在歧义或尚未处理的条件。请核对文字或改用表单。";
            return;
        }
        if(result["evidence"]!.AsArray().Count==0)throw new InvalidDataException("没有识别到明确的尺寸或目标，原表单保留。");
        var next=PatchMode.IsChecked==true?Collect():new JsonObject {["bridge"]=new JsonObject{["name"]="文字需求"},["options"]=new JsonObject()};
        foreach(var group in new[]{"bridge","options"})foreach(var field in result[group]!.AsObject())
            next[group]![field.Key]=field.Value?.DeepClone();
        if(PatchMode.IsChecked==true&&Shape.SelectedIndex==2&&new[]{"is_streamlined_box","deck_total_width_mm","bottom_width_mm","web_top_width_mm","nose_tip_height_mm","wing_root_thick_mm","wing_tip_thick_mm"}.Any(k=>result["bridge"]![k]!=null))
            throw new InvalidDataException("自定义折线的桥宽和线形由坐标决定，请直接修改坐标。");
        if(Value(next["bridge"],"rail_mode")=="free")next["bridge"]!["rail_gauge_mm"]=null;
        if(B(next["bridge"],"is_streamlined_box") && new[]{"web_top_width_mm","wing_root_thick_mm","wing_tip_thick_mm"}.Any(k=>result["bridge"]![k]!=null))
            throw new InvalidDataException("风嘴与普通箱梁给出了不同类型的尺寸，请核实。");
        ApplyRequest(next);
        _loading=true;Examples.SelectedIndex=0;_loading=false; InvalidateProposal();
        SourceInfo.Text=$"{source}  ·  已提取 {result["evidence"]!.AsArray().Count} 项。请核对表单，缺项需补充。";
        Status.Text="提取结果已写入表单。确认数值和检修目标后可计算。";
    }

    private void DisplayResult(JsonNode data)
    {
        var valid=data["selected"]!=null;
        var picked=data["selected"]??data["nearest"];
        var state=Value(data,"status");
        var success=state=="GEOMETRY_CANDIDATE";
        TryBtn.Visibility=(state=="NO_LAYOUT"||state=="LAYOUT_REVIEW")&&data["request"]?["options"]?["walkway_range_mm"]==null?
                 Visibility.Visible:Visibility.Collapsed;
        Pill.Background=Ink(success?"#FFF1F5F9":valid?"#FFF8FAFC":"#FFFEE2E2");
        Verdict.Foreground=Ink(success?"#FF0F172A":valid?"#FF334155":"#FF991B1B");
        Verdict.Text=success?"二维初选":valid?"登临待调整":state=="INPUT_REQUIRED"?"缺少条件":"未找到适配布局";
        Decision.Text=Value(data,"message");
        Status.Text=Value(data,"message");
        Figure.Display(data);
        Details.SelectedIndex=0;
        if(picked==null){Caption.Text="请检查断面参数和筛选范围。";return;}
        var b=data["request"]!["bridge"]!;var opts=data["request"]!["options"]!;
        var plan=picked["plan"];
        var gap=N(picked,"clearance_mm");var reach=N(picked,"worst_reach_mm");var radius=N(picked,"radial_margin_mm");
        var lo=N(b,"min_clearance_mm")+N(opts,"min_reserve_mm");
        Label2.Text=opts["landing_mm"]==null?"桥缘半径余量 (mm)":"登临半径余量 (mm)";
        Metric0.Text=F(picked,"clearance_mm","0.00");Metric1.Text=F(picked,"worst_reach_mm","0.0");
        Metric2.Text=Sign(radius);Metric3.Text=F(picked,"rail_mm");
        Metric0.Foreground=Ink(gap<lo?"#FF991B1B":"#FF0F172A");
        Metric1.Foreground=Ink(reach>N(b,"max_reach_mm")?"#FF991B1B":"#FF0F172A");
        Metric2.Foreground=Ink(radius<0?"#FF991B1B":"#FF0F172A");
        Metric3.Foreground=Ink("#FF0F172A");
        Heading.Text=(valid?"":"最接近  ·  ")+$"中跨 {F(picked,"n1")} 节   /   斜臂 {F(picked,"n2")} 节   /   每侧 {Sign(N(picked,"arm_mm"))} mm";
        string sideName(string key)=>key=="left"?"左侧":"右侧";
        Caption.Text=$"净距下限 {lo:0.##} mm，检修上限 {F(b,"max_reach_mm")} mm。实线为按实机中跨/斜臂分节、敞开门架与阶梯踏步绘制的钢架轮廓，虚线为检修与登临参考。";
        var details=new StringBuilder();
        details.AppendLine($"对比 {F(data,"tried")} 种几何组合，{F(data,"feasible")} 种满足约束。当前采用 {Value(picked,"spec")}，额定载荷 {F(b,"rated_load_kn")} kN。");
        details.AppendLine(Value(data,"message"));
        if(valid)
        {
            foreach(var x in data["zero_adjustment"]!.AsArray())
            {
                if(x==null)continue;
                var reason=string.Join("、",x["errors"]!.AsArray().Select(v=>Value(v,"label")).Distinct().Take(2));
                if(reason=="")reason=N(x,"radial_margin_mm")<0?"桥缘超出参考半径":"二维可选";
                details.AppendLine($"同轨距 {F(x,"n2")} 节原长  ·  净距 {F(x,"clearance_mm")} mm，半径余量 {Sign(N(x,"radial_margin_mm"))} mm，{reason}。");
            }
            if(N(opts,"min_reserve_mm")>0)details.AppendLine("已把额外净距要求计入筛选。");
        }
        else
        {
            foreach(var e in picked["errors"]!.AsArray()) details.AppendLine($"·  {Value(e,"label")}，差 {F(e,"excess_mm")} mm。");
            details.AppendLine("图中方案仅用于定位约束冲突，已禁止进入建模和计算。");
        }
        Decision.Text=details.ToString().Trim();
        var sideText=new StringBuilder();
        foreach(var key in new[]{"left","right"})
        {
            var s=picked["sides"]![key]!;
            var zone=Value(s,"worst_zone").Split('_')[0] switch {"soffit"=>"梁底","web"=>"腹板","wing"=>"翼缘底",_=>"未指定"};
            var refKind=Value(s,"landing_source")=="input"?"指定登临点":"桥缘参考点";
            sideText.AppendLine($"{sideName(key)}   净距 {F(s,"clearance_mm")} mm，最远检修点在{zone}，距离 {F(s,"worst_reach_mm")} mm。");
            sideText.AppendLine($"端塔距桥缘 {F(s,"tower_edge_mm")} mm，平台高差 {Sign(N(s,"platform_deck_mm"))} mm，{refKind}半径余量 {Sign(N(s,"radial_margin_mm"))} mm。");
            if(N(s,"radial_margin_mm")<0)
            {
                if(s["reference_platform_range_mm"] is JsonArray range)
                    sideText.AppendLine($"可研究的平台标高区间约为 {range[0]!.GetValue<double>():0.0} 至 {range[1]!.GetValue<double>():0.0} mm，须另行改造并验证。");
                else sideText.AppendLine("水平距离已超出参考半径，仅改变标高无法补足。");
            }
        }
        SideResults.Text=sideText.ToString().Trim();
        var lines=new List<string>{
            $"中跨单侧内跨调整 {Sign(N(picked,"inner_delta_mm"))} mm。斜臂每侧沿轴向调整 {Sign(N(picked,"arm_mm"))} mm。",
            $"二维包络宽 {F(picked,"width_mm")} mm，高 {F(picked,"height_mm")} mm。端平台相对中央走道高 {F(picked,"platform_y_mm")} mm。"};
        if(plan!=null)
        {
            var d=picked["design"]!;
            lines.Add($"采用梁底至走道高度 {F(d["bridge"],"walkway_to_soffit_mm")} mm，轨道与吊挂位置需另核。");
            lines.Insert(0,$"弦杆 {Size(d["chord_mm"])} mm，腹杆壁厚 {F(d,"web_mm")} mm，立柱壁厚 {F(d,"col70_mm")} mm。");
            lines.Add($"梯段 {F(plan,"stair_intervals")} 个间距，节距 {F(plan,"stair_pitch_mm","0.000")} mm。悬臂计算长度 {F(plan,"apdl_cantilever_mm")} mm。");
            lines.Add("各跨尺寸  "+Size(plan["rail_bays_mm"]).Replace("×","  /  ")+" mm。实际外廓以重开测量为准。");
        }
        Sizing.Text=string.Join(Environment.NewLine,lines);
        History.Text="尚未启动本机复核。本页二维结果不表示承载合格。";
    }

    private async void ShowMesh(object sender,RoutedEventArgs e)=>await Run(async ()=>{
        if(_response==null||_case==null)return;
        _executing=true; Details.SelectedIndex=3;History.Text+=Environment.NewLine;
        Status.Text="正在提取原生装配图形，保留原有装配窗口。";
        var answer=await CallAsync(new {op="scene",run_id=_case,request_id=Value(_response,"request_sha256")},true);
        Status.Text=$"三维图形已生成。提取 {F(answer,"mesh_components")} 件，未显示 {F(answer,"missing")} 件。图形仅用于查看。";
        Process.Start(new ProcessStartInfo{FileName=Value(answer,"file"),UseShellExecute=true});
    });
    private async void TryAlternate(object sender,RoutedEventArgs e)=>await Run(async ()=>{
        Status.Text="在原安装高度附近试算，载荷、净距及轨道要求均保持不变。";
        var alt=await CallAsync(new {op="height_study",request=Collect()});
        if(alt["range"] is not JsonArray r){Status.Text=Value(alt,"message");return;}
        string summary=$"若允许梁底至走道高度在 {Num(r[0])} 至 {Num(r[1])} mm 内调整，试算选用 {F(alt,"height")} mm。\n"+
            $"每侧斜臂 {Sign(N(alt,"arm"))} mm，轨距 {F(alt,"rail")} mm，静态净距初算 {F(alt,"clearance")} mm。\n\n"+
            "此项改变安装条件，须核对轨道和吊挂可调空间。是否将试算范围填入表单并重新选型？";
        if(System.Windows.MessageBox.Show(this,summary,"试算建议 · 尚未改变需求",System.Windows.MessageBoxButton.YesNo,
                 System.Windows.MessageBoxImage.Question,System.Windows.MessageBoxResult.No)!=System.Windows.MessageBoxResult.Yes)
        {Status.Text="保留原始安装条件，未采用试算建议。";return;}
        InvalidateProposal();
        WalkMin.Text=Num(r[0]);WalkMax.Text=Num(r[1]);Limits.IsExpanded=true;
        var current=await CallAsync(new{op="solve",request=Collect()});
        if(Value(current,"request_sha256")!=Value(alt,"request_id"))throw new InvalidDataException("采用后的参数不同，请重新核对。");
        _response=current;DisplayResult(current);
    });
    private async void RunFe(object sender,RoutedEventArgs e)=>await Native(false);
    private async void RunNative(object sender,RoutedEventArgs e)=>await Native(true);
    private Task Native(bool native)=>Run(async ()=>{
        if(_response?["selected"]==null)return;
        MeshBtn.Visibility=Visibility.Collapsed; _executing=true; Details.SelectedIndex=3;_case=null;History.Text="";
        Status.Text="正在按当前输入重新核对方案并启动本机求解。";
        var final=await CallAsync(new { op=native?"native":"fe",request=_response["request"],
                  request_id=Value(_response,"request_sha256"),design_id=Value(_response["selected"],"design_sha256") },true);
        await ApplyExecution(final);
    });
    private async Task ApplyExecution(JsonNode final)
    {
        _case=Value(final,"case");
        if(_response==null)return;
        var desc=new StringBuilder();
        foreach(var trial in final["trials"]!.AsArray())
        {
            if(trial==null)continue;
            desc.AppendLine($"{Value(trial,"spec")}   {Size(trial["chord_mm"])} mm，{F(trial,"load_kn")} kN，LC2 悬臂响应 {F(trial["key_responses"],"lc2_uytip_mm","0.000")} mm。");
            if(trial["lc5_cant_mm"]!=null)desc.AppendLine($"LC5 悬臂静挠度 {F(trial,"lc5_cant_mm","0.000")} mm，余量 {F(trial,"remaining_mm","0.000")} mm（{F(trial,"remaining_pct")}%）。");
            if(trial["violations"]!=null)foreach(var v in trial["violations"]!.AsArray())desc.AppendLine(v?.ToString());
            if(trial["native_error"]!=null)desc.AppendLine(Value(trial,"native_error"));
        }
        if(final["final_selection"]!=null)
        {
            var view=_response.DeepClone();
            view["selected"]=final["final_selection"]!.DeepClone();
            var finalBridge=view["selected"]!["design"]!["bridge"]!;
            if(Math.Abs(N(finalBridge,"walkway_to_soffit_mm")-N(view["geometry"],"datum_mm"))>1e-6)
                view["geometry"]=await CallAsync(new {op="plot",bridge=finalBridge,outline=view["request"]?["outline"]});
            view["message"]="本轮实算截面为 "+Value(view["selected"],"spec")+"。"+Value(final,"message");
            if(Value(view["selected"],"design_sha256")!=Value(_response["selected"],"design_sha256"))
            {
                view["zero_adjustment"]=new JsonArray();
                view["tried"]=_response["tried"]?.DeepClone();
            }
            DisplayResult(view);
        }
        if(final["readback"] is JsonNode m)
        {
            MeshBtn.Visibility=Visibility.Visible;
            TryBtn.Visibility=Visibility.Collapsed;
            desc.AppendLine($"重开实测轨距 {F(m,"portal_gauge_mm")} mm，宽 {F(m,"overall_width_mm")} mm，高 {F(m,"overall_height_mm")} mm，静态净距下界 {F(final["projection"],"lower_mm")} mm。");
            desc.AppendLine($"内部干涉记录 {F(final["joint"]?["cad"],"interference_count")} 条。未完成装配和登临验收。");
            AttachNativeRenders(final);
        }
        Verdict.Text=Value(final,"status") switch {"FE_PASSED_REVIEW"=>"计算完成 · 待复核","NATIVE_REVIEW"=>"三维完成 · 待复核","NO_FE_PASS"=>"未通过计算",_=>"未完成复核"};
        Pill.Background=Ink("#FFF1F5F9");Verdict.Foreground=Ink("#FF1E293B");
        History.Text=desc+Environment.NewLine+Value(final,"message");
        Details.SelectedIndex=3;LogScroller.ScrollToHome();
        Status.Text=Value(final,"message")+"   "+_case;
    }

    private void AttachNativeRenders(JsonNode final)
    {
        var tag=final["trials"]?.AsArray().LastOrDefault(t=>t?["tag"]!=null)?["tag"]?.ToString();
        if(string.IsNullOrWhiteSpace(tag))return;
        var exportDir=@"E:\SolidWorks_CAD_Workspace\exports\oem_span_v1";
        var side=Path.Combine(exportDir,tag+"_side.bmp");
        var iso=Path.Combine(exportDir,tag+"_iso.bmp");
        _sideBmpPath=File.Exists(side)?side:null;
        _isoBmpPath=File.Exists(iso)?iso:null;
        ViewSideBtn.IsEnabled=_sideBmpPath!=null;
        ViewIsoBtn.IsEnabled=_isoBmpPath!=null;
        FigureViewBar.Visibility=(_sideBmpPath!=null||_isoBmpPath!=null)?Visibility.Visible:Visibility.Collapsed;
        SetFigureMode(0);
    }
    private static BitmapImage LoadBitmapNoLock(string path)
    {
        var bmp=new BitmapImage();
        bmp.BeginInit();
        bmp.CacheOption=BitmapCacheOption.OnLoad;
        bmp.UriSource=new Uri(path,UriKind.Absolute);
        bmp.EndInit();
        bmp.Freeze();
        return bmp;
    }
    private void SetFigureMode(int mode)
    {
        bool show2d=mode==0 || (mode==1 && _sideBmpPath==null) || (mode==2 && _isoBmpPath==null);
        Figure.Visibility=show2d?Visibility.Visible:Visibility.Collapsed;
        FigureLegend.Visibility=show2d?Visibility.Visible:Visibility.Collapsed;
        NativePreview.Visibility=show2d?Visibility.Collapsed:Visibility.Visible;
        if(!show2d) NativePreview.Source=LoadBitmapNoLock(mode==1?_sideBmpPath!:_isoBmpPath!);
        void Mark(Button btn,bool on){btn.Background=Ink(on?"#FF1E293B":"#FFFFFFFF");btn.Foreground=Ink(on?"#FFFFFFFF":"#FF1E293B");btn.BorderBrush=Ink(on?"#FF1E293B":"#FFCBD5E1");}
        Mark(View2dBtn,show2d); Mark(ViewSideBtn,!show2d && mode==1); Mark(ViewIsoBtn,!show2d && mode==2);
    }
    private void ShowView2d(object sender,RoutedEventArgs e)=>SetFigureMode(0);
    private void ShowViewSide(object sender,RoutedEventArgs e)=>SetFigureMode(1);
    private void ShowViewIso(object sender,RoutedEventArgs e)=>SetFigureMode(2);

    private static void OpenFolder(string folder)
    {
        if(!Directory.Exists(folder))throw new DirectoryNotFoundException(folder);
        Process.Start(new ProcessStartInfo{FileName=folder,UseShellExecute=true});
    }
    private void ShowFolder(object sender,RoutedEventArgs e)
    {
        try{if(_case!=null)OpenFolder(Path.Combine(@"E:\ANSYS_APDL_Workspace\runs",_case));}
        catch(Exception x){Status.Text=x.Message;}
    }
    private async void ExportResult(object sender,RoutedEventArgs e)=>await Run(async ()=>{
        if(_response?["selected"]==null)return;
        var result=await CallAsync(new {op="export",request=_response["request"],run_id=_case,request_id=Value(_response,"request_sha256"),
                                        design_id=Value(_response["selected"],"design_sha256")});
        Status.Text="已导出方案、计算记录和图形。 "+Value(result,"folder");
        OpenFolder(Value(result,"folder"));
    });

    private async void ReadRun(object sender,RoutedEventArgs e)
    {
        var chooser=new OpenFileDialog{Title="选择本机实算目录中的 result.json",Filter="本机复核记录|result.json",InitialDirectory=@"E:\ANSYS_APDL_Workspace\runs"};
        if(chooser.ShowDialog(this)!=true)return;
        string? name=Path.GetFileName(Path.GetDirectoryName(chooser.FileName));
        if(string.IsNullOrWhiteSpace(name))return;
        await Run(async ()=>{
            var b=await CallAsync(new {op="case",run_id=name});
            InvalidateProposal();
            ApplyRequest(b["initial"]!["request"]!);
            _loading=true; Examples.SelectedIndex=0;Prompt.Clear();_loading=false;
            _response=b["initial"]!;DisplayResult(_response);await ApplyExecution(b["outcome"]!);
            Status.Text="历史算例  ·  "+name+"。图形对应当次计算版本，请在修改条件后重新计算。";
        });
    }
    private async void ImportShape(object sender,RoutedEventArgs e)
    {
        var path=new OpenFileDialog {Filter=M4SectionAdapter.FileFilter,Title="导入桥梁断面 · 图纸 X=0 为轨道中心"};
        if(path.ShowDialog(this)!=true)return;
        if (Path.GetExtension(path.FileName).ToLowerInvariant() is ".pdf" or ".dxf" or ".json")
        {
            await _workbench.ImportSectionFileAsync(path.FileName);
            return;
        }
        await Run(async ()=>{
            if(new FileInfo(path.FileName).Length>16000000)throw new InvalidDataException("请单独导出断面轮廓，文件限 16 MB。");
            var format=Path.GetExtension(path.FileName).ToLowerInvariant();
            var imported=await CallAsync(new {op="import",format,text=await File.ReadAllTextAsync(path.FileName,Encoding.UTF8)});
            var outline=imported["outline"]!;
            _loading=true;
            try
            {
                _promptDirty=false; Shape.SelectedIndex=2;Examples.SelectedIndex=0;
                LeftPts.Text=Lines(outline["left"]);RightPts.Text=Lines(outline["right"]);
                LeftDeck.Text=Num(outline["deck_edges_mm"]![0]);RightDeck.Text=Num(outline["deck_edges_mm"]![1]);
                Obstacles.Text=Lines(outline["obstacles"]);
                CaseName.Text=Path.GetFileNameWithoutExtension(path.FileName);
                girder_height_mm.Text=Num(imported["girder_height_mm"]);
                LeftLand.Clear();RightLand.Clear();Prompt.Clear();
                ShapeNote.Text=Value(imported,"message")+" 保留了表单中的轨道、载荷和检查条件，须逐项核对。";
                EditorScroll.ScrollToHome();
            }
            finally{_loading=false;}
            InvalidateProposal();Status.Text=ShapeNote.Text;
        });
    }
    private async void ImportRequest(object sender,RoutedEventArgs e)
    {
        var path=new OpenFileDialog {Filter="断面需求 (*.json)|*.json",Title="导入断面坐标和设计要求"};
        if(path.ShowDialog(this)!=true)return;
        await Run(async ()=>{
            var body=JsonNode.Parse(File.ReadAllText(path.FileName,Encoding.UTF8))!.AsObject();
            if(body["bridge"]==null||body.Any(x=>x.Key is not ("bridge" or "options" or "outline")))
                throw new InvalidDataException("请选择本窗口保存的需求文件，或依照对应的断面 JSON 示例填写。");
            var validated=await CallAsync(new {op="validate",request=body});
            InvalidateProposal();
            ApplyRequest(validated);_loading=true;Examples.SelectedIndex=0;Prompt.Clear();_loading=false;
            Status.Text="已导入需求。请核对参数。";
        });
    }
    private async void SaveRequest(object sender,RoutedEventArgs e)=>await Run(async ()=>{
            if(_promptDirty)throw new InvalidDataException("请先提取或清空新输入的文字。");
            var data=await CallAsync(new {op="validate",request=Collect()});
            var path=new SaveFileDialog {InitialDirectory=AppPaths.ReportsDirectory,FileName="断面需求.json",Filter="断面需求 (*.json)|*.json"};
            if(path.ShowDialog(this)!=true)return;
            File.WriteAllText(AppPaths.RequireWorkPath(path.FileName),data.ToJsonString(Pretty),new UTF8Encoding(false));
            Status.Text="需求已保存。 "+path.FileName;
    });

    internal async Task RenderVerification(string directory)
    {
        Directory.CreateDirectory(directory);
        var text=Prompt.Text;
        Prompt.Text=text+" ";
        if(!_promptDirty||FeBtn.IsEnabled)throw new InvalidOperationException("编辑后仍可提交过期方案");
        await Extract(false);
        if(_promptDirty||!deck_total_width_mm.Text.Equals("16440"))throw new InvalidOperationException("文字提取异常。"+SourceInfo.Text);
        await CalculateCore();
        if(_response?["selected"]==null||!FeBtn.IsEnabled)throw new InvalidOperationException("文字转选型失败。"+Status.Text);
        rated_load_kn.Text="21";
        if(_response!=null||FeBtn.IsEnabled||NativeBtn.IsEnabled||ExportBtn.IsEnabled)throw new InvalidOperationException("修改载荷后没有清空旧结果");
        _loading=true;Prompt.Clear();_loading=false;
        int i=0;
        foreach(var order in new[]{1,3,6,7,8,9})
        {
            ApplyRequest(ReadExample(order));_loading=true;Examples.SelectedIndex=order;_loading=false;
            var state=await CallAsync(new {op="solve",request=Collect()});
            _response=state;DisplayResult(state);Busy(false);
            if(order==3 && N(state["request"]!["bridge"],"wing_root_thick_mm")!=450)throw new InvalidOperationException("风嘴历史参数丢失。");
            if(order==6){
                var advice=await CallAsync(new {op="height_study",request=Collect()});
                if(N(advice,"height")!=2010||WalkMin.Text!=""||TryBtn.Visibility!=Visibility.Visible)
                    throw new InvalidOperationException("试算建议未保持输入独立");
                Details.SelectedIndex=1;
            }
            if((order==7||order==6)&&state["selected"]!=null)throw new InvalidOperationException("深梁反例不应通过。");
            if(order!=7&&order!=6&&state["selected"]==null)throw new InvalidOperationException(Value(state,"message"));
            var element=(FrameworkElement)Content;
            int width=i==1?1090:1410,height=i==1?720:916;
            element.Measure(new System.Windows.Size(width,height));
            element.Arrange(new Rect(0,0,width,height));
            element.UpdateLayout();
            var bmp=new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
            bmp.Render(element);
            var encoder=new PngBitmapEncoder();encoder.Frames.Add(BitmapFrame.Create(bmp));
            using var stream=File.Create(Path.Combine(directory,"case_"+order+".png"));encoder.Save(stream);
            i++;
        }
    }
}
