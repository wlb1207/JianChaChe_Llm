using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using static LlmWpfPrototype.Research.Paired.PairedSource;
using Button = System.Windows.Controls.Button;
using ComboBox = System.Windows.Controls.ComboBox;
using TabControl = System.Windows.Controls.TabControl;

namespace LlmWpfPrototype.Research.Paired;

internal sealed partial class Desk
{
    private bool solving, archiving;
    private readonly ComboBox mesh = new(){Name="PairedMesh",Width=132,Margin=new(0,0,10,0)};
    private readonly TextBlock caseLine = Label("");
    private readonly TextBlock resultLine = Label("");
    private Button solveOne=null!,openRun=null!,retryArchive=null!;
    private ArchiveWindow? archiveWindow;
    private Calculation? shownCase;
    private Receipt? latestReceipt;
    private string? resultFolder;

    private void AttachRecheck(TabControl tabs)
    {
        var panel=new StackPanel{Margin=new Thickness(7,2,4,0)};
        var bar=new WrapPanel{Margin=new Thickness(0,4,0,0)};
        caseLine.Name="PairedGroup";
        resultLine.Name="PairedRunResult";
        resultLine.Margin=new Thickness(0,2,0,2);
        mesh.Items.Add("梁网格 150 mm");
        mesh.Items.Add("梁网格 75 mm");
        mesh.Items.Add("梁网格 40 mm");
        mesh.SelectedIndex=0;
        mesh.SelectionChanged+=(_,_)=>{
            if(!quiet && !busy){
                Display();
                UpdateButtons();
            }
        };
        solveOne=ActionButton("本机 ANSYS 复算",()=>_=SolveSelected());
        solveOne.Name="PairedRunSolver";
        solveOne.Style=(Style)lab.Resources["primary"];
        solveOne.ToolTip="调用本机 MAPDL 一次。使用已登记的实算输入，保存本轮 12 个结果步。";
        openRun=ActionButton("打开本次结果",OpenResult);
        openRun.Name="PairedOpenRun";
        bar.Children.Add(mesh);
        bar.Children.Add(solveOne);
        bar.Children.Add(openRun);
        retryArchive=ActionButton("补归档",()=>_=RetryArchive());
        retryArchive.Name="PairedRetryArchive";
        retryArchive.ToolTip="连接 WLB 后，重试本机待归档的仿真结果。不会重新求解或请求模型。";
        bar.Children.Add(retryArchive);
        var records=ActionButton("归档记录",ShowArchive);
        records.Name="PairedArchiveRecords";
        records.ToolTip="按算例或路径查找历史和新结果，核对存储位置与文件校验值。";
        bar.Children.Add(records);
        panel.Children.Add(bar);
        panel.Children.Add(caseLine);
        panel.Children.Add(resultLine);
        tabs.Items.Add(new TabItem{Header="  ANSYS 复算  ",Content=new ScrollViewer{
            Content=panel,VerticalScrollBarVisibility=ScrollBarVisibility.Auto}});
    }

    private Calculation? SelectedCase()
    {
        if(changed || active?.Computed is not {} c || mode.SelectedIndex is <1 or >3 ||
           load.SelectedIndex is <1 or >2 || mesh.SelectedIndex is <0 or >2)return null;
        var group=Groups(c).Single();
        string tag=S(group["group"]);
        int mm=new[]{150,75,40}[mesh.SelectedIndex];
        if(mm!=150 && tag!="plate100")return null;
        var row=mm==150?group:c["grids"]!.AsArray().Single(g=>I(g!["beam"])==mm)!;
        if(mm!=150)tag+="_"+mm;
        return new Calculation(I(c["id"]),S(c["study"]),S(c["design"]),tag,S(row["deck"]),
            D(c["mass"]),D(row["down"]),D(row["gap"]),mm,
            $"记录 {I(c["id"])}　{LoadText(group)} {D(group["kn"]):0} kN　梁网格 {mm} mm");
    }

    private void RefreshRecheck(bool physical)
    {
        retryArchive.IsEnabled=!busy;
        retryArchive.Content=archiving?"正在归档…":"补归档";
        solveOne.Content=solving?"本机复算中…":"本机 ANSYS 复算";
        solveOne.IsEnabled=openRun.IsEnabled=mesh.IsEnabled=false;
        if(solving)return;
        bool fine=mode.SelectedIndex==3 && load.SelectedIndex==2;
        if(!fine && mesh.SelectedIndex!=0){
            bool wasQuiet=quiet;
            quiet=true;
            mesh.SelectedIndex=0;
            quiet=wasQuiet;
        }
        var job=SelectedCase();
        if(job!=shownCase || job==null){
            shownCase=job;
            resultFolder=null;
            latestReceipt=null;
            resultLine.Foreground=Color("#40566A");
            resultLine.Text=job==null?"仅可复算已完成三维回读且命令流匹配的记录。输入变更后需重新预检。":
                $"同组历史值　偏载下挠 {job.Down:0.000} mm，内柱净距 {job.Gap:0.000} mm。上方为历史筛选值。";
        }
        caseLine.Text=job!=null?job.Label+"　·　1 次求解，12 步，E 盘运行，校验后将大文件归档至 WLB":
            active?.Computed==null?"当前没有匹配的整车实算，请选择有实算记录的方案。":
            "在左侧各选一种端载位置和偏载值。塔顶板面压 20 kN 另有 75 和 40 mm 两档加密网格。";
        solveOne.IsEnabled=physical && job!=null;
        openRun.IsEnabled=physical && resultFolder!=null && job!=null;
        mesh.IsEnabled=physical && fine;
    }

    private void ShowArchive()
    {
        if(archiveWindow!=null){
            if(archiveWindow.WindowState==WindowState.Minimized)archiveWindow.WindowState=WindowState.Normal;
            archiveWindow.Activate();
            return;
        }
        var host=Window.GetWindow(root);
        if(host==null || !host.IsVisible)return;
        archiveWindow=new ArchiveWindow{Owner=host,Opacity=host.Opacity,ShowActivated=host.ShowActivated};
        archiveWindow.Closed+=(_,_)=>archiveWindow=null;
        archiveWindow.Show();
    }

    private async Task RetryArchive()
    {
        if(busy)return;
        var inputs=Element<StackPanel>("Inputs");
        var top=Element<StackPanel>("TopActions");
        var progress=Element<System.Windows.Controls.ProgressBar>("Progress");
        busy=archiving=true;
        inputs.IsEnabled=top.IsEnabled=false;
        progress.Visibility=Visibility.Visible;
        UpdateButtons();
        Set("Status","正在核对 E 盘待归档文件和 WLB。原路径验证通过后会释放本地副本。");
        try{
            var message=await Task.Run(Services.Simulation.SolverResultArchive.RetryAsync);
            Set("Status",message);
        }
        finally{
            progress.Visibility=Visibility.Collapsed;
            inputs.IsEnabled=top.IsEnabled=true;
            busy=archiving=false;
            UpdateButtons();
        }
    }

    private void OpenResult()
    {
        try{
            if(!busy && resultFolder!=null && shownCase==SelectedCase() && Directory.Exists(resultFolder))
                Process.Start(new ProcessStartInfo(resultFolder){UseShellExecute=true});
        }
        catch(Exception){Set("Status","无法打开目录，请核对 E 盘是否可用。");}
    }

    private async Task SolveSelected()
    {
        if(busy || changed || !solveOne.IsEnabled || SelectedCase() is not {} job || shownCase!=job)return;
        int revision=generation;
        var inputs=Element<StackPanel>("Inputs");
        var top=Element<StackPanel>("TopActions");
        var progress=Element<System.Windows.Controls.ProgressBar>("Progress");
        busy=solving=true;
        resultFolder=null;
        latestReceipt=null;
        inputs.IsEnabled=top.IsEnabled=false;
        progress.Visibility=Visibility.Visible;
        UpdateButtons();
        resultLine.Foreground=Color("#205D65");
        resultLine.Text="正在核对命令流、求解并读取新的 RST 文件。上方仍为历史数据。";
        Set("Status",job.Label+"　｜　本机复算中，请等待本组 12 步核验完成。");
        try{
            var result=await Task.Run(()=>CalculateRegistered(job));
            if(revision!=generation || job!=SelectedCase())return;
            resultFolder=result.Folder;
            latestReceipt=result;
            var dd=result.Down-job.Down;
            var dg=result.Gap-job.Gap;
            bool repeat=Math.Max(Math.Abs(dd),Math.Abs(dg))<0.00002;
            bool uplift=result.MinReaction<0;
            resultLine.Foreground=Color(repeat && !uplift?"#126255":"#9D4218");
            resultLine.Text=$"本次 12 步　质量 {result.Mass:0.00} kg　偏载下挠 {result.Down:0.000} mm (LC{result.LcDown})　内柱净距 {result.Gap:0.000} mm (LC{result.LcGap})\n"+
                (repeat?"与同网格历史值相差均小于 0.00002 mm。":$"较同组历史值，下挠差 {dd:G5} mm，净距差 {dg:G5} mm，请复核。")+
                (uplift?"存在负反力，请核查支承。":"")+"上方历史值未改动。";
            Set("Status",$"单组复算耗时 {result.Seconds:0.0} 秒，工程未放行。{result.Storage} {result.Folder}");
        }
        catch(Exception ex){
            if(revision!=generation || job!=SelectedCase())return;
            resultLine.Foreground=Color("#973A1A");
            resultLine.Text=ex is InvalidDataException?ex.Message:
                "本次复算未完成，请检查本机 E 盘的命令流、求解器、读取程序和可用空间。";
            Set("Status","本次未取得有效的新结果。上方历史值保持不变。");
        }
        finally{
            progress.Visibility=Visibility.Collapsed;
            inputs.IsEnabled=top.IsEnabled=true;
            busy=solving=false;
            UpdateButtons();
        }
    }
}
