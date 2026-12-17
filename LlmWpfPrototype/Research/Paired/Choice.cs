using System.IO;
using System.Globalization;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Services.Design;
using System.Windows;
using System.Windows.Controls;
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
    private void Restore(int id)
    {
        if(busy)return;
        preferredOrigin=3;
        quiet=true;
        newLoad.IsEnabled=true;newLoad.IsChecked=false;fields[10].IsReadOnly=fields[11].IsReadOnly=true;
        generation++;
        for(int i=0;i<12;i++)fields[i].Text=source[i].ToString("R",CultureInfo.InvariantCulture);
        mode.SelectedIndex=load.SelectedIndex=0;
        var verified=evidence["vehicles"]!.AsArray().Select(n=>n!).ToDictionary(n=>I(n["id"]));
        var byId=orig["candidates"]!.AsArray().Select(n=>n!).ToDictionary(n=>I(n["id"]));
        var order=verified.Keys.Concat(byId.Keys.Where(i=>!verified.ContainsKey(i)).OrderBy(i=>D(byId[i]["section"])).ThenBy(i=>D(byId[i]["arm"])));
        var all=order.Select(i=>{
            var n=byId[i];var q=figures[i.ToString()]!;var calc=verified.GetValueOrDefault(i);string hash=S(n["design"]);
            Check(S(q["selected"]!["design_sha256"])==hash&&(calc==null||S(calc["design"])==hash),"构型与断面不对应。");
            return new Option(i,(int)D(n["section"]),(int)D(n["arm"]),I(n["n1"]),I(n["n2"]),hash,q,calc);
        }).ToArray();
        Populate(all,id,true);
    }
    private void FillPair(int gauge,int deck){
        if(busy)return;
        fields[0].Text=gauge.ToString();fields[1].Text=deck.ToString();
        Element<ScrollViewer>("EditorScroll").ScrollToHome();
    }
    private void Populate(IEnumerable<Option> vals,int preferred,bool origCase){
        quiet=true;original=origCase;previous.Clear();active=null;
        choices.Items.Clear();options.Clear();options.AddRange(vals);
        foreach(var o in options){
            var marker=o.Computed==null?"仅预检":!original?"本桥实算":B(o.Computed["model_selected"])?"原试算":"本地对照";
            choices.Items.Add($"{(original?"":"新 ")}{o.Id} 号　{o.Size}×{o.Size}×5　每臂 {o.Arm:+0;-0;0} mm　· {marker}");
        }
        changed=false;
        int idx=options.FindIndex(o=>o.Id==preferred);
        if(options.Count>0)Choose(Math.Max(0,idx),false);
        quiet=false;
        Element<ScrollViewer>("EditorScroll").ScrollToHome();
        UpdateButtons();
    }
    private void Choose(int ix,bool remember)
    {
        if(changed||ix<0||ix>=options.Count)return;
        if(remember&&active!=null&&active.Id!=options[ix].Id)previous.Push(options.IndexOf(active));
        active=options[ix];bool prev=quiet;quiet=true;choices.SelectedIndex=ix;quiet=prev;
        Display();UpdateButtons();
    }
    private int Seek(int step,bool section) =>active is null?-1:options.FindIndex(o=>
        o.Mid==active.Mid&&o.Sides==active.Sides&&o.Size==(section?(active.Size==70?80:70):active.Size)&&o.Arm==active.Arm+step);
    private void Change(int step,bool section){
        int index=Seek(step,section);
        if(index>=0&&!busy)Choose(index,true);
    }
    private void Undo(){if(!busy&&!changed&&previous.Count>0)Choose(previous.Pop(),false);}
    private sealed record Move(JsonNode Row,int Index,double[] Feedback);
    private Move? NextMove(){
        if(changed||busy||!original||active?.Computed==null||!B(active.Computed["model_selected"])||
            mode.SelectedIndex!=0||load.SelectedIndex!=0)return null;
        foreach(var n in history.Select(x=>x!).Where(r=>B(r["used"])&&B(r["valid"])&&!B(r["reversed"])&&I(r["depth"])>0)){
            var numbers=ChatGptVehicleChoice.Read(System.Text.Encoding.UTF8.GetBytes(S(n["numbers"])));
            var x=numbers.results[^1];
            if(x[0]!=active.Id)continue;
            int next=I(n["decision"]!["id"]);
            int j=options.FindIndex(o=>o.Id==next&&o.Computed!=null&&B(o.Computed["model_selected"]));
            if(j<0||!numbers.brief.Take(12).SequenceEqual(source))return null;
            return new(n,j,x);
        }
        return null;
    }
    private void AdvanceHistory(){
        if(NextMove() is not Move move||active?.Computed==null)return;
        var q=move.Row;var sent=move.Feedback;
        var current=Assess(active.Computed);
        var final=S(q["phase"])=="final";
        string label=final?"当时的终选":"当时提出的下一辆试算车";
        var decision=q["decision"]!;
        int from=active.Id;
        string first=$"ChatGPT 原始记录 · 第 {I(q["slot"])} 次请求　{from} → {I(decision["id"])} 号　{label}";
        string feedback=$"当时收到的 {from} 号下挠 {sent[2]:0.000} mm，受载净距 {sent[3]:0.000} mm。该车修正后含加密为 {current.Down:0.000} 和 {current.Gap:0.000} mm。";
        Choose(move.Index,true);
        Set("History",first+"\n"+feedback+"\n原回复　"+S(decision["why"])+"\n上方为目标车修正后的复核数据。修正值未发回模型。");
        Set("Status",final?"原试验回到 3 号，终选减重 0 kg。可撤回或从头回放。":"原决策离线回放　｜　未请求模型，未启动新求解　｜　可撤回");
        Element<TabControl>("Details").SelectedIndex=3;
        Element<ScrollViewer>("LogScroller").ScrollToHome();
    }
    private void UpdateButtons(){
        bool ready=!busy&&!changed&&active!=null;
        var move=NextMove();
        nextHistory.IsEnabled=move!=null;
        nextHistory.Content=move==null?"回放原决策":(S(move.Row["phase"])=="final"?"回放终选":"回放")+ $" {active!.Id} → {options[move.Index].Id} 号";
        bool physical=ready&&active!.Computed!=null;
        choices.IsEnabled=ready;shorter.IsEnabled=ready&&Seek(-10,false)>=0;
        longer.IsEnabled=ready&&Seek(10,false)>=0;other.IsEnabled=ready&&Seek(0,true)>=0;
        undo.IsEnabled=ready&&previous.Count>0;
        examine.IsEnabled=viewCad.IsEnabled=viewField.IsEnabled=physical;
        mode.IsEnabled=load.IsEnabled=physical;save.IsEnabled=ready;
        run.IsEnabled=!busy;run.Content=busy&&!solving&&!asking&&!archiving?"本地命令流预检中…":"重新初筛并预检 APDL";
        RefreshRecheck(physical);
        RefreshAdvice(ready);
        RefreshMass(physical);
    }
    private void Empty(string heading,string text){
        active=null;previous.Clear();options.Clear();choices.Items.Clear();
        Element<TextBlock>("Verdict").Foreground=Color("#52657A");
        foreach(int i in Enumerable.Range(0,4))Element<TextBlock>("Metric"+i).Foreground=Color("#102B40");
        Element<BridgeFigure>("Figure").Display(null);
        Set("Heading",heading);Set("Verdict","无受力结论");Set("Status",text);Set("Caption",text);
        for(int i=0;i<4;i++){Set("Metric"+i,"—");Set("Label"+i,new[]{"投影净距 (mm)","有限元质量 (kg)","下挠 (mm)","受载净距 (mm)"}[i]);}
        foreach(string k in new[]{"Decision","SideResults","Sizing","History"})Set(k,"");
        Set("Decision",text);info.Text=text;Element<TabControl>("Details").SelectedIndex=0;UpdateButtons();
    }
    private void Invalidate(){
        if(quiet)return;
        generation++;changed=true;original=false;
        Empty("输入已变更","旧断面和实算数据已清空。请核对 12 项输入，再点击下方预检。");
    }
    private JsonNode[] Groups(JsonNode a){
        string prefix=new[]{"","nodes","feet","plate"}[mode.SelectedIndex];
        int kn=new[]{0,15,20}[load.SelectedIndex];
        return a["groups"]!.AsArray().Select(x=>x!).Where(g=>S(g["group"]).StartsWith(prefix,StringComparison.Ordinal)&&
              (kn==0||D(g["kn"])==kn)).ToArray();
    }
    private sealed record Outcome(double Down,double Gap,bool Basic,bool Qualified,bool Refined,JsonNode Worst,JsonNode Narrow);
    private Outcome Assess(JsonNode car){
        var groups=Groups(car);
        var high=groups.MaxBy(g=>D(g["down"]))!;var low=groups.MinBy(g=>D(g["gap"]))!;
        double d=D(high["down"]),g=D(low["gap"]);bool ok=DecisionAudit.Status(d,g)==4;
        bool apply=groups.Any(x=>S(x["group"])=="plate100");
        if(apply){
            var grids=car["grids"]!.AsArray();Check(grids.Count==2,"缺少网格对照。");
            d=Math.Max(d,grids.Max(x=>D(x!["down"])));g=Math.Min(g,grids.Min(x=>D(x!["gap"])));
        }
        return new(d,g,ok,DecisionAudit.Status(d,g)==4,apply,high,low);
    }
    private static string LoadText(JsonNode x)=>S(x["group"]).TrimEnd('0','1','5','7') switch {
        "nodes"=>"原节点","feet"=>"塔脚等分","plate"=>"顶板面压",_=>throw new InvalidDataException()};
    private void Display()
    {
        if(changed||active is not Option o)return;
        Element<BridgeFigure>("Figure").Display(o.Data);var pick=o.Data["selected"]!;
        Set("Heading",$"{(original?"":"新断面 ")}{o.Id} 号   ·   {o.Size}×{o.Size}×5　中跨 {o.Mid} 节　单臂 {o.Sides} 节　每臂 {o.Arm:+0;-0;0} mm");
        for(int i=0;i<4;i++)Element<TextBlock>("Metric"+i).Foreground=Color("#102B40");
        Set("FigureTitle","桥车横断面");Set("Caption",$"轨距 {fields[0].Text} mm　桥宽 {fields[1].Text} mm　额定载荷 {fields[10].Text} kN　风压 {pressure.Text} Pa　图中标注为初筛几何，受载净距见上方实算栏。");
        var heading=o.Computed==null?new[]{"静态投影 (mm)","最远检修 (mm)","径向余量 (mm)","预估车宽 (mm)"}:
            new[]{"历史质量 (kg)","历史下挠 (mm)","历史净距 (mm)","下挠余量 (mm)"};
        for(int i=0;i<4;i++)Set("Label"+i,heading[i]);
        if(o.Computed==null){
            Element<TextBlock>("Verdict").Foreground=Color("#52657A");
            Set("Verdict","仅几何和命令流预检");
            foreach(var t in new[]{("Metric0","clearance_mm"),("Metric1","worst_reach_mm"),("Metric2","radial_margin_mm"),("Metric3","width_mm")})
                Set(t.Item1,D(pick[t.Item2]).ToString("0.00"));
            info.Text=$"本断面有 {options.Count} 个候选。该项只完成几何和名义 APDL 预检，尚无整车实算。";
            Set("Decision","可更换截面、缩短或加长伸臂。按钮仅指向同一断面内通过预检的相邻构型。保存后得到设计参数和名义命令流。");
            Set("SideResults","当前没有真实受载结果。更换桥梁后必须重新核实装配、支承、风力和工况。");
            Set("Sizing","投影净距为初筛值。径向余量不能代替人员登临检查。");
            Set("History",original?"已进入原桥的 23 个候选。模型未选它驱动三维试算，也未做追加对照。":"本机重新初筛。未向模型发送新断面，未调用 SolidWorks 或 ANSYS。");
            Set("Status","仅供预选　·　未获得受载净距、下挠或整车质量。");return;
        }
        var c=o.Computed;var result=Assess(c);
        var sameBridge=options.Where(x=>x.Computed!=null).Select(x=>x.Computed!).ToList();
        var all=sameBridge.Where(x=>Assess(x).Qualified).OrderBy(x=>D(x["mass"])).ToList();
        string verdict=result.Qualified?"满足当前研究条件":result.Basic?"加密后超限":result.Down>48&&result.Gap<=150.01?"两项超限":result.Down>48?"下挠超限":"受载净距不足";
        Set("Verdict",verdict);Element<TextBlock>("Verdict").Foreground=Color(result.Qualified?"#126255":"#973A1A");
        Set("Metric0",D(c["mass"]).ToString("0.00"));Set("Metric1",result.Down.ToString("0.000"));
        Set("Metric2",result.Gap.ToString("0.000"));Set("Metric3",(48-result.Down).ToString("+0.000;-0.000;0.000"));
        if(result.Down>48)foreach(var k in new[]{"Metric1","Metric3"})Element<TextBlock>(k).Foreground=Color("#A43B18");
        if(result.Gap<=150.01)Element<TextBlock>("Metric2").Foreground=Color("#A43B18");
        string how=result.Refined?"含顶板 20 kN 加密对照":"仅主网格，未加密所选工况";
        string light=sameBridge.Count==1?$"本桥仅实算 1 项，记录 {I(c["id"])}":all.Count==0?"已算车无满足项":$"已算车中 {I(all[0]["id"])} 号最轻";
        info.Text=$"当前筛选　{light}。{how}。\n条件为下挠 ≤ 48 mm、受载内柱净距 > 150.01 mm。";
        double md=D(c["mass"])-D(evidence["vehicles"]![0]!["mass"]);
        string explain=!result.Qualified?(result.Basic?"主网格达到两项要求，梁网格加密后结论改变。本地复核不保留该项。":
            result.Gap<=150.01?"缩臂受到受载净距约束。先核对净距，再比较减重。":"当前下挠超过暂定上限。可对照同臂长的大截面，或检查缩臂后的净距。"):
            "仅满足当前两项筛选条件。还要按项目条件复核承载位置、支承连接和干涉。";
        string delta=original?$"相对 3 号，有限元质量变化 {md:+0.000;-0.000;0} kg。":$"相对原桥 3 号，有限元质量变化 {md:+0.000;-0.000;0} kg。桥梁条件已变。";
        Set("Decision",$"{explain}\n{delta}{how}。\n另按平台原节点 15 kN 的 LC2 参考项，下挠 {D(c["reference_down"]):0.000} mm，L′/400 为 {D(c["reference_limit"]):0.000} mm。此参考项独立于上方筛选。");
        Set("SideResults",string.Join("\n",Groups(c).Select(q=>$"{LoadText(q)} {D(q["kn"])} kN   ｜   主网格下挠 {D(q["down"]):0.000} mm  LC{I(q["lc_down"])}    净距 {D(q["gap"]):0.000} mm  LC{I(q["lc_gap"])}")));
        Set("Sizing",$"三维回读车宽 {D(c["actual_width"]):0.00} mm，静态投影净距下界 {D(c["static"]):0.000} mm。共 {I(c["bodies"])} 个实体，记录 {I(c["pairs"])} 对相交构件。\n顶板面压 20 kN，梁网格 150 / 75 / 40 mm 下挠依次为 {D(c["groups"]![5]!["down"]):0.000} / {D(c["grids"]![0]!["down"]):0.000} / {D(c["grids"]![1]!["down"]):0.000} mm。");
        if(!original){
            Set("History",$"本断面 {o.Id} 号，跨桥实算记录 {I(c["id"])}。输入 12 项、设计摘要和名义 APDL 摘要一致。\n从 v3 测试窗口导出，另行批处理完成装配、回读和求解。未交给模型决策，未执行本轮联网。");
            Set("Status",$"本桥实算 {I(c["id"])}　｜　仅一辆车有实算数据　｜　工程未放行");
            return;
        }
        var events=history.Select(r=>r!).Where(r=>B(r["used"])&&I(r["decision"]!["id"])==o.Id);
        Set("History",B(c["model_selected"])?"以下为原始决策。上方显示后续修正结果，未回传模型。\n"+
           string.Join("\n",events.Select(r=>$"第 {I(r["slot"])} 次　{S(r["decision"]!["why"])}")):
           "本地追加的对照车，未计入模型三辆试算预算。原在线试验仍以 3 号终选。");
        Set("Status",$"{(B(c["model_selected"])?"原试算车 · 修正后复核":"追加对照 · 未由模型选取")}　｜　仅本地查询与初筛　｜　工程未放行");
    }
}
