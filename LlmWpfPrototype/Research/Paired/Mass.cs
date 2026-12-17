using System.Text.Json.Nodes;
using System.Windows;
using System.Windows.Controls;
using static LlmWpfPrototype.Research.Paired.PairedSource;
using ComboBox=System.Windows.Controls.ComboBox;
using TabControl=System.Windows.Controls.TabControl;

namespace LlmWpfPrototype.Research.Paired;

internal sealed partial class Desk
{
    private readonly JsonArray massPairs=Read("mass-pairs").AsArray();
    private readonly ComboBox origin=new(){Name="PairedMassFrom",Width=195};
    private readonly TextBlock massReport=Label("");
    private readonly List<JsonNode> references=[];
    private bool fillingOrigin;
    private int preferredOrigin=3;

    private void AttachMass(TabControl tabs)
    {
        var panel=new StackPanel{Margin=new(7,4,4,0)};
        var row=new WrapPanel();
        var caption=Label("比较基准");
        caption.Margin=new(0,0,12,0);
        row.Children.Add(caption);
        row.Children.Add(origin);
        massReport.Name="PairedMassReport";
        panel.Children.Add(row);panel.Children.Add(massReport);
        tabs.Items.Add(new TabItem{Header="  质量变化  ",Content=new ScrollViewer{
            VerticalScrollBarVisibility=ScrollBarVisibility.Auto,Content=panel}});
        origin.SelectionChanged+=(_,_)=>{
            if(fillingOrigin || origin.SelectedIndex<0)return;
            if(original)preferredOrigin=I(references[origin.SelectedIndex]["id"]);
            DescribeMass();
        };
    }

    private void RefreshMass(bool physical)
    {
        origin.IsEnabled=physical;
        if(active?.Computed is not {} c || changed){
            if(changed)preferredOrigin=3;
            references.Clear();
            origin.Items.Clear();
            massReport.Text="缺少当前方案的装配回读或受力结果，暂不能核对变化构件的质量。";
            return;
        }
        int id=I(c["id"]);
        fillingOrigin=true;
        origin.Items.Clear();
        references.Clear();
        var candidates=original?evidence["vehicles"]!.AsArray().Select(x=>x!):
            new[]{id==301?bridges["anchor"]!:bridges["vehicles"]![0]!};
        foreach(var x in candidates.Where(x=>I(x["id"])!=id)){
            references.Add(x);
            origin.Items.Add(original?$"{I(x["id"])} 号　{D(x["section"])} 方管　臂 {D(x["arm"]):+0;-0;0} mm":
                $"记录 {I(x["id"])}　{D(x["inputs"]![0])} / {D(x["inputs"]![1])}");
        }
        origin.SelectedIndex=Math.Max(0,references.FindIndex(x=>I(x["id"])==preferredOrigin));
        fillingOrigin=false;
        DescribeMass();
    }

    private void DescribeMass()
    {
        if(active?.Computed is not {} c || origin.SelectedIndex<0)return;
        var baseline=references[origin.SelectedIndex];
        int a=I(baseline["id"]),b=I(c["id"]);
        double baseKg=D(baseline["equivalent"]),volumeDelta=D(c["equivalent"])-baseKg;
        double feDelta=D(c["mass"])-D(baseline["mass"]);
        double affected;
        int count,kinds;
        string match;
        if(original){
            var row=massPairs.Select(x=>x!).Single(r=>(I(r["a"])==a && I(r["b"])==b) || (I(r["b"])==a && I(r["a"])==b));
            bool forward=I(row["a"])==a;
            affected=D(row[forward?"kg_a":"kg_b"]);
            Check(Math.Abs(D(row[forward?"kg_b":"kg_a"])-affected-volumeDelta)<.00001,"构件差分与装配折算不符。");
            count=I(row["na"]);kinds=I(row["types"]);match="逐一匹配装配实例";
        }else{
            var row=bridges["shares"]!.AsArray().Single(x=>I(x!["before"])==a && I(x["after"])==b)!;
            Check(Math.Abs(D(row["base_kg"])-baseKg)<.00001 && Math.Abs(D(row["change_kg"])-volumeDelta)<.00001,
                "换桥体积对照有误。");
            affected=D(row["affected_before_kg"]);
            count=I(row["count"]);kinds=I(row["kinds"]);match="按同类零件体积分组估算";
        }
        massReport.Text=$"记录 {a} → {b}　{match}。体积发生变化的实体共 {count} 个，涉及 {kinds} 类。\n"+
            $"变化实体改前折算质量 {affected:0.00} kg，占基准整车 {baseKg:0.00} kg 的 {100*affected/baseKg:0.00}%。"+
            $"整车体积折算净差 {volumeDelta:+0.00;-0.00;0.00} kg，有限元质量净差 {feDelta:+0.00;-0.00;0.00} kg。\n"+
            "占比按统一密度折算，仅反映本次体积变化。位置移动、整车可设计范围和实际称重需另行核对。";
    }
}
