using System.Diagnostics;
using System.IO;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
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
    private double[] Numbers()
    {
        var vals=new double[12];
        for(int i=0;i<12;i++)
            Check(double.TryParse(fields[i].Text.Trim(),NumberStyles.Float,CultureInfo.InvariantCulture,out vals[i])&&
              double.IsFinite(vals[i])&&vals[i]<1e7&&(i==11?vals[i]>=0:vals[i]>0)&&Math.Round(vals[i],6)==vals[i],
              $"请核对第 {i+1} 项数值，最多保留六位小数。");
        Check(vals[0]<vals[1]&&vals[2]<=vals[3]&&vals[3]<=vals[1]&&vals[7]<=vals[6]&&vals[6]<vals[4],"轨距、梁宽或厚度不匹配。");
        return vals;
    }
    internal static ProcessStartInfo LocalPython(string file, bool includePackages, DeskMode mode = DeskMode.HistoricalReplay)
    {
        var start=new ProcessStartInfo(Python){WorkingDirectory=Path.GetDirectoryName(file)!,CreateNoWindow=true,UseShellExecute=false,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardInputEncoding=new UTF8Encoding(false),StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
        start.ArgumentList.Add("-I");
        if(!includePackages)start.ArgumentList.Add("-S");
        foreach(var s in new[]{"-B","-X","utf8",file})start.ArgumentList.Add(s);
        bool dynamicCase = mode == DeskMode.NewDesign;
        var temp = dynamicCase ? Services.Simulation.SolverResultArchive.RequireLocal(Path.Combine(RunsRoot, "_v4_tmp")) : TempDir;
        Directory.CreateDirectory(temp);
        var runtime = dynamicCase ? temp : Path.Combine(Base, "runtime");
        Services.Simulation.SolverResultArchive.UseLocalScratch(start, temp);
        start.Environment["MPLCONFIGDIR"]=Path.Combine(runtime, "mpl");
        start.Environment["LOCALAPPDATA"]=runtime;
        if (dynamicCase) start.Environment["JC_APDL_RUNS_ROOT"] = RunsRoot;
        start.Environment["PYTHONDONTWRITEBYTECODE"]="1";
        start.Environment["PYTHONIOENCODING"]="utf-8";
        foreach(string k in start.Environment.Keys.ToArray())
            if(new[]{"SANLIU_LLM_","OPENAI_","JC_LLM_","AZURE_OPENAI_","DASHSCOPE_"}.Any(p=>k.StartsWith(p,StringComparison.OrdinalIgnoreCase))
                || k.EndsWith("_API_KEY",StringComparison.OrdinalIgnoreCase)
                || k.ToUpperInvariant() is "PYTHONPATH" or "PYTHONHOME" or "OUTDIR" or "JC_PAIRED_REAL_RECHECK"
                    or "HTTP_PROXY" or "HTTPS_PROXY" or "ALL_PROXY")
                start.Environment.Remove(k);
        return start;
    }
    private static async Task<JsonNode> Preview(double[] values,string save,bool newLoad)
    {
        VerifyPreview();
        var start=LocalPython(Script,includePackages:false);
        using var process=Process.Start(start)??throw new IOException("无法启动本地预检程序。");
        var output=process.StandardOutput.ReadToEndAsync();
        var errors=process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(JsonSerializer.Serialize(new{values,save,newLoad}));
        process.StandardInput.Close();
        using var token=new CancellationTokenSource(TimeSpan.FromMinutes(3));
        try{await process.WaitForExitAsync(token.Token);}
        catch(OperationCanceledException){if(!process.HasExited)process.Kill(false);throw new IOException("本地预检超时。");}
        var json=await output;await errors;
        Check(process.ExitCode==0&&json.Length>0&&json.Length<12_000_000,"本地预检未能完成，请检查 E 盘环境。");
        var answer=JsonNode.Parse(json)!;
        if(!B(answer["ok"]))throw new InvalidDataException(S(answer["error"]));
        return answer["report"]!;
    }
    private JsonNode? MatchingEvidence(double[] values,JsonNode ready)
    {
        var found=bridges["vehicles"]!.AsArray().Select(n=>n!).Where(n=>
            n["inputs"]!.AsArray().Select(D).SequenceEqual(values)&&S(n["design"])==S(ready["design"])&&
            S(n["macro"])==S(ready["macro"])).SingleOrDefault();
        if(found==null)return null;
        Check(!B(found["release"])&&!B(found["model_selected"])&&!B(found["model_saw_corrections"])&&
            S(found["protocol"])==S(bridges["protocol"])&&S(found["study"]).Length==64&&I(found["id"]) is 301 or 302&&
            D(found["arm"])==D(ready["arm"])&&D(found["section"])==D(ready["section"])&&
            I(ready["n1"])==4&&I(ready["n2"])==5&&Math.Abs(D(found["gauge_read"])-values[0])<.0001&&
            found["groups"]!.AsArray().Count==6&&found["grids"]!.AsArray().Count==2,"相同构型下，换桥实算的来源或范围异常。");
        return found;
    }
    private async Task Replan(bool export)
    {
        if(busy)return;
        int ticket=generation;
        busy=true;UpdateButtons();
        try{
            var old=active;
            if(export)Check(old!=null&&!changed,"输入已更新，请重新计算。");
            var values=Numbers();
            if(!export){changed=true;Empty("正在预检","根据当前断面重新生成候选，核对名义 APDL 以及支承路径。");}
            Set("Status",export?"保存所选方案的名义命令流…":"本地预检中，不会请求网络或启动求解器。");
            var reply=await Preview(values,export?old!.Hash:"",newLoad.IsChecked==true);
            if(ticket!=generation||!values.SequenceEqual(Numbers())){Invalidate();return;}
            if(export){
                string folder=Path.GetFullPath(S(reply["path"]));
                Check(folder.StartsWith(Artifact+@"\replan\",StringComparison.OrdinalIgnoreCase)&&Path.GetFileName(folder)==old!.Hash&&
                    Hash(Path.Combine(folder,"nominal.mac"))==S(reply["macro"])&&I(reply["solves"])==0&&I(reply["requests"])==0&&
                    S(reply["scope"])=="nominal_only"&&!B(reply["engineering_release"]),"输出校验不符。");
                if(!Testing&&Window.GetWindow(root)?.Opacity>0)Process.Start(new ProcessStartInfo(folder){UseShellExecute=true});
                Set("Status","已保存名义命令流和设计参数。本次未启动装配或求解。 "+folder);return;
            }
            Check(!B(reply["cad_built"])&&!B(reply["engineering_release"])&&I(reply["model_calls"])==0&&I(reply["solves"])==0
                &&reply["inputs"]!.AsArray().Select(D).SequenceEqual(values),"预检结果错配。");
            var fresh=reply["ready"]!.AsArray().Select((n,i)=>new Option(i+1,I(n!["section"]),(int)D(n["arm"]),I(n["n1"]),
                I(n["n2"]),S(n["design"]),n["figure"]!,MatchingEvidence(values,n))).ToArray();
            Check(fresh.All(x=>S(x.Data["selected"]!["design_sha256"])==x.Hash)&&fresh.Select(o=>o.Hash).Distinct().Count()==fresh.Length,"候选有误。");
            if(values.SequenceEqual(source)){
                var lines=orig["candidates"]!.AsArray().ToDictionary(n=>S(n!["design"]),n=>S(n!["apdl"]));
                Check(lines.Count==fresh.Length&&reply["ready"]!.AsArray().All(n=>lines[S(n!["design"])]==S(n["macro"])),"原桥预检规则有变，无法载入历史响应。");
                busy=false;Restore(old!=null&&original?old.Id:3);
            }
            else if(fresh.Length>0){
                quiet=true;mode.SelectedIndex=load.SelectedIndex=0;quiet=false;
                Populate(fresh,fresh.FirstOrDefault(x=>x.Computed!=null)?.Id??1,false);
            }
            else{
                string detail=string.Join("，",reply["issues"]!.AsArray().Take(4).Select(n=>S(n!["reason"])+" "+I(n["count"])+" 次"));
                Empty("当前模板没有入围方案","同一方案可能触发多项限制。"+detail+"。请核对桥梁输入和布轨条件。");
                Element<ScrollViewer>("EditorScroll").ScrollToHome();
            }
            int solved=options.Count(x=>x.Computed!=null);
            Set("Status",$"几何初筛 {I(reply["tried"])} 组，几何通过 {I(reply["geometry"])} 组，命令流预检通过 {fresh.Length} 组。"+
                (solved>0?$"其中 {solved} 项匹配本桥既有实算，未发起新求解。":"无匹配实算，不沿用其他桥的受力结论。"));
        }catch(Exception e){
            if(ticket!=generation){Invalidate();return;}
            if(Testing)throw;
            if(export)Set("Status",e.Message);else Empty("请核对输入",e.Message);
        }finally{busy=false;UpdateButtons();}
    }
    private string FileFor(string name)
    {
        string home=ReviewHome;int id=active?.Computed is JsonNode result?I(result["id"]):0;
        if(name=="history")return Path.GetFullPath(Path.Combine(home,@"..\桥检车_ChatGPT实算复核\index.html"));
        string file=name switch{
            "report"=>"index.html","data"=>@"data\vehicles.csv",
            "bridges"=>"bridges.html","bridgeData"=>@"data\bridges.csv","audit"=>"decisions.html",
            "cases" or "cad" or "field" when !changed&&id>0=>
                Path.Combine("view",(name=="cases"?"v":name=="cad"?"c":"f")+id+".html"),
            _=>throw new InvalidOperationException("当前构型没有可用的受力记录。")};
        return Path.GetFullPath(Path.Combine(home,file));
    }
    private void Open(string name)
    {
        try{
            string dest=FileFor(name);Check(File.Exists(dest),"复核文件不完整，请保留两个相邻资料目录。");
            if(!Testing)Process.Start(new ProcessStartInfo(dest){UseShellExecute=true});
        }
        catch(Exception ex){Set("Status",ex.Message);}
    }
}
