using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Design;
using static LlmWpfPrototype.Research.Paired.PairedSource;
using Button = System.Windows.Controls.Button;
using ComboBox = System.Windows.Controls.ComboBox;
using CheckBox = System.Windows.Controls.CheckBox;
using TabControl = System.Windows.Controls.TabControl;
using TextBox = System.Windows.Controls.TextBox;

namespace LlmWpfPrototype.Research.Paired;

internal sealed partial class Desk
{
    private LlmService? model;
    private bool asking;
    private readonly ComboBox adviceType=new(){Name="PairedAdviceType",Width=135,Margin=new(0,0,7,0)};
    private readonly ComboBox objective=new(){Name="PairedGoal",Width=106,Margin=new(0,0,7,0)};
    private readonly CheckBox registeredOnly=new(){Name="PairedKnownOnly",Content="只选有实算的车",Margin=new(0,0,10,0),
        VerticalAlignment=VerticalAlignment.Center};
    private readonly TextBlock adviceLine=Label("");
    private readonly TextBlock adviceAnswer=Label("");
    private Button previewAdvice=null!,adopt=null!;
    private AdviceData? plan;
    private VehicleAnswer? suggestion;
    private string? acceptedKey;

    internal void Connect(ILlmService? host)
    {
        model=host as LlmService;
        UpdateButtons();
    }

    private void AttachAdvice(TabControl tabs)
    {
        var panel=new StackPanel{Margin=new Thickness(7,2,4,0)};
        var bar=new WrapPanel{Margin=new Thickness(0,4,0,0)};
        foreach(var caption in new[]{"几何初选","按当前反馈改型","比较已有实算"})adviceType.Items.Add(caption);
        foreach(var caption in new[]{"质量最小","下挠最小","净距最大"})objective.Items.Add(caption);
        adviceType.SelectedIndex=1;
        objective.SelectedIndex=0;
        previewAdvice=ActionButton("预览请求",PreviewAdvice);
        previewAdvice.Style=(Style)lab.Resources["primary"];
        previewAdvice.Name="PairedPreviewAdvice";
        adopt=ActionButton("切换到建议车",ApplySuggestion);
        adopt.Name="PairedAdopt";
        adviceLine.Name="PairedAdviceSummary";
        adviceAnswer.Name="PairedAnswer";
        adviceAnswer.Margin=new Thickness(0,2,0,2);
        foreach(var e in new FrameworkElement[]{adviceType,objective,registeredOnly,previewAdvice,adopt})bar.Children.Add(e);
        panel.Children.Add(bar);
        panel.Children.Add(adviceLine);
        panel.Children.Add(adviceAnswer);
        tabs.Items.Add(new TabItem{Header="  配置模型建议  ",Content=new ScrollViewer{
            Content=panel,VerticalScrollBarVisibility=ScrollBarVisibility.Auto}});
        void Refresh(){if(!quiet && !busy)UpdateButtons();}
        objective.SelectionChanged+=(_,_)=>Refresh();
        adviceType.SelectionChanged+=(_,_)=>Refresh();
        registeredOnly.Checked+=(_,_)=>Refresh();
        registeredOnly.Unchecked+=(_,_)=>Refresh();
    }

    private void RefreshAdvice(bool ready)
    {
        adviceType.IsEnabled=objective.IsEnabled=ready;
        registeredOnly.IsEnabled=ready && adviceType.SelectedIndex!=2;
        previewAdvice.IsEnabled=adopt.IsEnabled=false;
        if(asking)return;
        string reason="没有完成预检的构型。";
        AdviceData? input=null;
        if(ready){
            try{input=PrepareAdvice();}
            catch(InvalidDataException ex){reason=ex.Message;}
            catch(Exception){reason="本次输入和候选记录不一致，无法生成数值请求。";}
        }
        plan=input;
        if(input==null || acceptedKey!=input.Key){
            suggestion=null;
            acceptedKey=null;
            adviceAnswer.Foreground=Color("#40566A");
            adviceAnswer.Text=input==null?"":model?.DesignTarget()==null?
                "离线预览。需从主程序进入并选择已配置的模型服务才能手动发送。":
                "仅预览不会发送。模型提出候选，程序另行检查状态、改型动作和适用范围。";
        }
        adviceLine.Text=input==null?reason:input.Title+"。\n"+input.Scope+"。";
        previewAdvice.IsEnabled=input!=null;
        adopt.IsEnabled=input!=null && suggestion is {id:>0} && suggestion.id!=active?.Id;
    }

    // The user sees exactly the system text and numeric JSON before a single explicit request.
    private void PreviewAdvice()
    {
        if(busy || plan is not {} input)return;
        var target=model?.DesignTarget();
        var owner=Window.GetWindow(root)!;
        var dialog=new Window{
            Name="PairedConsent",Owner=owner,WindowStartupLocation=WindowStartupLocation.CenterOwner,
            Width=Math.Min(810,SystemParameters.WorkArea.Width),Height=Math.Min(640,SystemParameters.WorkArea.Height),
            Title="预览本轮模型选车请求",FontFamily=lab.FontFamily,FontSize=13,Resources=lab.Resources,
            ShowInTaskbar=false,UseLayoutRounding=true
        };
        if(owner.Opacity==0){dialog.Opacity=0;dialog.ShowActivated=false;}
        var body=new DockPanel();
        var title=Label(input.Title+"\n"+input.Scope,14);
        title.FontWeight=FontWeights.SemiBold;
        DockPanel.SetDock(title,Dock.Top);body.Children.Add(title);
        var explain=Label("研究筛选条件为偏载下挠 ≤ 48 mm，内柱净距 > "+(input.Values.brief[13]+.01).ToString("0.00####")+
            " mm。可核对完整的数值和指令。候选编号仅在本断面有效，不传原始对话、文件、图片或路径。");
        DockPanel.SetDock(explain,Dock.Top);body.Children.Add(explain);
        var footer=new StackPanel();
        var route=Label(target==null?"离线预览，未连接主程序的模型服务。":
            $"将通过现有配置发送给 {target.Model}（{target.Host}）。本次最多一次请求，可能计费。不自动切换方案或启动求解。");
        route.Name="PairedTarget";
        var buttons=new WrapPanel{Margin=new Thickness(0,8,0,0)};
        var cancel=ActionButton("关闭预览",()=>dialog.DialogResult=false);
        cancel.Name="PairedCancel";cancel.IsCancel=true;
        var send=ActionButton("确认发送 1 次",()=>dialog.DialogResult=true);
        send.Name="PairedSend";send.IsEnabled=target!=null;
        buttons.Children.Add(cancel);buttons.Children.Add(send);
        footer.Children.Add(route);footer.Children.Add(buttons);
        DockPanel.SetDock(footer,Dock.Bottom);body.Children.Add(footer);
        var messages=new TabControl{Margin=new(0,10,0,0)};
        var summary=new StackPanel{Margin=new Thickness(14,3,14,8)};
        var b=input.Values.brief;
        summary.Children.Add(Label($"轨距 {b[0]} mm　桥面宽度 {b[1]} mm　额定载荷 {b[10]} kN　风压 {b[11]} Pa",14));
        foreach(var row in input.Values.results)
            summary.Children.Add(Label($"反馈 {row[0]} 号　有限元质量 {row[1]:0.00} kg　偏载下挠 {row[2]:0.000} mm　内柱净距 {row[3]:0.000} mm"));
        var note=Label("候选几何　·　下列净距为静态投影，不代表受载结果。");
        note.Foreground=Color("#0F6663");note.FontWeight=FontWeights.SemiBold;
        summary.Children.Add(note);
        foreach(var c in input.Values.candidates)
        {
            var line=Label($"{c[0],2} 号　{c[1]}×{c[1]}×{c[2]}　中跨 {c[3]} 节　单臂 {c[4]} 节　臂 {c[5]:+0;-0;0} mm　静态净距 {c[7]:0.00} mm");
            line.Margin=new Thickness(0,3,0,2);
            summary.Children.Add(line);
        }
        messages.Items.Add(new TabItem{Header="  本次方案  ",Content=new ScrollViewer{
            Content=summary,VerticalScrollBarVisibility=ScrollBarVisibility.Auto}});
        foreach(var (caption,name,text) in new[]{("脱敏数值","PairedNumbers",input.Numbers),
            ("固定指令与字段含义","PairedInstructions",input.Instructions)}){
            messages.Items.Add(new TabItem{Header=caption,Content=new TextBox{Name=name,Text=text,IsReadOnly=true,
                TextWrapping=TextWrapping.Wrap,AcceptsReturn=true,VerticalContentAlignment=VerticalAlignment.Top,
                VerticalScrollBarVisibility=ScrollBarVisibility.Auto,Padding=new Thickness(10)}});
        }
        body.Children.Add(messages);
        dialog.Content=new Border{Background=Color("#F5F8FB"),Padding=new Thickness(20,14,20,16),Child=body};
        if(dialog.ShowDialog()==true && target!=null && model!=null)_=AskOnce(input,model,target);
    }

    private async Task AskOnce(AdviceData input,LlmService host,LlmService.DesignRoute route)
    {
        if(busy || changed || plan?.Key!=input.Key || model!=host)return;
        var inputs=Element<StackPanel>("Inputs");
        var top=Element<StackPanel>("TopActions");
        asking=busy=true;
        inputs.IsEnabled=top.IsEnabled=false;
        acceptedKey=null;
        suggestion=null;
        UpdateButtons();
        int rev=generation;
        try{
            Check(PrepareAdvice().Key==input.Key && host.DesignTarget()==route,
                "预览已失效。");
            Set("Status",$"正在向主程序配置的 {route.Model} 请求一次选车建议。不会自动重试或启动求解。");
            adviceAnswer.Foreground=Color("#205D65");
            adviceAnswer.Text="等待本次模型回复…";
            int deltas=0;
            using var deadline=new CancellationTokenSource(TimeSpan.FromMinutes(3));
            var timer=Stopwatch.StartNew();
            string raw=await host.RequestDesignOnceAsync(route,input.Instructions,input.Numbers,
                _=>Interlocked.Increment(ref deltas),deadline.Token);
            Check(generation==rev && !changed && PrepareAdvice().Key==input.Key,"回执不对应当前断面。");
            var receipt=ReviewReply(input,route.Model,raw,deltas,checked((int)timer.ElapsedMilliseconds));
            var action=receipt.decision;
            string item=action.id==0?"建议停止":$"建议 {action.id} 号";
            var targetCar=options.SingleOrDefault(o=>o.Id==action.id);
            string scope=action.id==0?"未保留其他候选":targetCar?.Computed==null?
                "仅预检，需进一步建模验证":Assess(targetCar.Computed).Qualified?
                "有本桥实算，可另选单组复算":"该车历史筛选有超限项，仅可查看和复核";
            acceptedKey=input.Key;
            suggestion=action;
            adviceAnswer.Text=$"{route.Model} · {item}　{action.why}\n程序复核 · {scope}。模型文字仅供参考。";
            Set("Status","已核对候选编号、指标状态与动作。未自动改型、建模或求解。");
        }
        catch(Exception){
            if(generation==rev && !changed){
                acceptedKey=input.Key;
                adviceAnswer.Foreground=Color("#973A1A");
                adviceAnswer.Text="未获得可核对的建议。请核对模型配置、候选和回复，当前方案保持不变。";
                Set("Status","本轮未采纳建议，未重试或改用其他模型。");
            }
        }
        finally{
            inputs.IsEnabled=top.IsEnabled=true;
            asking=busy=false;
            UpdateButtons();
        }
    }

    private void ApplySuggestion()
    {
        if(busy || changed || suggestion is not {id:>0} pick || plan==null || acceptedKey!=plan.Key ||
            plan.Key!=PrepareAdvice().Key)return;
        var index=options.FindIndex(o=>o.Id==pick.id);
        if(index<0 || active==options[index])return;
        Choose(index,true);
        Element<TabControl>("Details").SelectedIndex=0;
        Set("Status",$"按 {model?.DesignTarget()?.Model ?? "当前模型"} 建议查看 {pick.id} 号。可撤回，未启动新求解。"+
            (active!.Computed==null?"此项尚无整车受力结果。":"上方显示已登记的历史数据。"));
    }
}
