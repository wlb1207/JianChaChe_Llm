using System.IO;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Services.Design;
using static LlmWpfPrototype.Research.Paired.PairedSource;

namespace LlmWpfPrototype.Research.Paired;

internal sealed partial class Desk
{
    private sealed record AdviceData(VehicleNumbers Values,string Phase,string Instructions,string Numbers,
        string Title,string Scope,string Key);

    private static double[] CandidateRow(Option car)
    {
        var s=car.Data["selected"]!;
        Check(S(s["design_sha256"])==car.Hash && I(s["n1"])==car.Mid && I(s["n2"])==car.Sides &&
              D(s["arm_mm"])==car.Arm,"候选几何已变。");
        double side=car.Size,inner=side-10,area=side*side-inner*inner;
        return [car.Id,side,5,car.Mid,car.Sides,car.Arm,D(s["width_mm"]),D(s["clearance_mm"]),
            D(s["worst_reach_mm"]),D(s["radial_margin_mm"]),area,
            (Math.Pow(side,4)-Math.Pow(inner,4))/12,area*.00785];
    }

    private static int LoadPosition(JsonNode row)=>S(row["group"]) switch {
        "nodes75" or "nodes100"=>1,"feet75" or "feet100"=>2,"plate75" or "plate100"=>3,
        _=>throw new InvalidDataException("端载位置未登记。")
    };

    private double[] ResultRow(Option car,double limit,double clearance)
    {
        var c=car.Computed!;
        double mass=D(c["mass"]),down,gap;
        int supportDown,percentDown,supportGap,percentGap;
        if(SelectedCase() is {} scope){
            // Compare like with like. Never mix a 150 mm rerun with 40 mm extrema.
            var group=Groups(c).Single();
            var chosen=scope.Mesh==150?group:c["grids"]!.AsArray().Single(x=>I(x!["beam"])==scope.Mesh)!;
            supportDown=supportGap=LoadPosition(group);
            percentDown=percentGap=D(group["kn"])==20?100:75;
            down=D(chosen["down"]);
            gap=D(chosen["gap"]);
            if(car==active && latestReceipt is {} value && shownCase==scope){
                mass=value.Mass;down=value.Down;gap=value.Gap;
            }
        }else{
            var x=Assess(c);
            down=x.Down;gap=x.Gap;
            bool fineDown=x.Refined && down>D(x.Worst["down"]);
            bool fineGap=x.Refined && gap<D(x.Narrow["gap"]);
            supportDown=fineDown?3:LoadPosition(x.Worst);
            percentDown=fineDown || D(x.Worst["kn"])==20?100:75;
            supportGap=fineGap?3:LoadPosition(x.Narrow);
            percentGap=fineGap || D(x.Narrow["kn"])==20?100:75;
        }
        return [car.Id,mass,down,gap,limit-down,gap-clearance-.01,supportDown,percentDown,supportGap,percentGap];
    }

    private AdviceData PrepareAdvice()
    {
        Check(!changed && active!=null && options.Count>0,"请先完成断面预检。");
        var current=active!;
        int step=adviceType.SelectedIndex;
        int goal=objective.SelectedIndex;
        Check(step is >=0 and <=2 && goal is >=0 and <=2,"请选择决策阶段和目标。");
        bool first=step==0,compare=step==2;
        var scope=SelectedCase();
        var available=options.Where(x=>x.Computed!=null).ToArray();
        Check(first || current.Computed!=null,"所选构型只有几何预检，请先做几何初选或切换到已有实算的构型。");
        Check(!compare || available.Length>=2,"当前断面只有一个可核对的实算方案，不能作多车比较。");
        bool onlyRegistered=compare || registeredOnly.IsChecked==true;
        var candidates=onlyRegistered?available:options.ToArray();
        Check(candidates.Length is >0 and <=96,"当前筛选范围没有可用构型，或超过本次 96 个候选的上限。");
        Check(first || candidates.Length>1,"当前范围只有一辆车，可取消只选已有实算的限制，再提出待验证的改型。");
        Check(!compare || available.Length<=6,"本轮最多比较六辆已算车。");
        var form=Numbers();
        double limit=48,clearance=form[9];
        var measured=first?Array.Empty<Option>():compare?
            available.Where(x=>x!=current).Append(current).ToArray():[current];
        var values=new VehicleNumbers([..form,limit,clearance,.01,6,goal],
            candidates.OrderBy(x=>x.Id).Select(CandidateRow).ToArray(),
            measured.Select(x=>ResultRow(x,limit,clearance)).ToArray(),[]);
        var phase=first?"initial":compare?"final":"feedback";
        var (system,numbers)=ChatGptVehicleChoice.Request(values,phase,false);
        // The only project data sent is the numeric JSON. The scope text is chosen
        // from fixed enums, with no user text, file names, study IDs or chat history.
        var modeText=new[]{"三种端载","原节点","塔脚等分","塔顶面压"}[mode.SelectedIndex];
        var loadText=new[]{"15 和 20 kN","15 kN","20 kN"}[load.SelectedIndex];
        var sourceName=first?"仅几何初选，不提供实算":scope==null?"历史筛选包络":
            latestReceipt!=null?"当前车使用本次复算":"同网格历史值";
        var scopeText=first?sourceName:
            $"{sourceName}，{modeText}，{loadText}，"+(scope!=null?$"梁网格 {scope.Mesh} mm":
            Groups(current.Computed!).Any(g=>S(g["group"])=="plate100")?"含顶板 20 kN 加密":"主网格");
        system+="\n本轮范围为"+scopeText+"。已算、未试均仅指本次提供的 results。"+
            (compare?"按本次同工况实算比较，当前车排在最后。":
             "本轮只展示基准车反馈或不展示反馈。其他车辆可能另有存档，不得推定其实际性能。")+
            "试算建议只供复核，不触发计算，不能表示通过工程审查。";
        string title=$"{new[]{"几何初选","依据当前车推荐下一步","比较已有实算"}[step]}　"+
            $"{new[]{"质量最小","下挠最小","净距最大"}[goal]}　{candidates.Length} 个候选，提供 {measured.Length} 辆车的结果";
        string key=ChatGptVehicleChoice.Hash(system+"\n"+numbers+"\n"+current.Hash+"\n"+resultFolder);
        return new(values,phase,system,numbers,title,scopeText,key);
    }

    private static VehicleChoiceReceipt ReviewReply(AdviceData input,string model,string answer,int deltas,int elapsed)
    {
        var receipt=ChatGptVehicleChoice.Validate(model,Hash(typeof(Desk).Assembly.Location),input.Values,
            input.Phase,false,answer,deltas,elapsed) with {instructions=input.Instructions};
        Check(receipt.numbers==input.Numbers,"本次候选或工况已变化。");
        DecisionAudit.ConfirmHistory(input.Values,receipt);
        var pick=receipt.decision;
        Check(pick.id!=0 || pick.alternate==0,"停止时不能同时提交备选。");
        Check(pick.alternate==0 || (input.Phase!="final" && input.Values.results.All(x=>x[0]!=pick.alternate)),
              "备选不适用于本轮。");
        return receipt;
    }
}
