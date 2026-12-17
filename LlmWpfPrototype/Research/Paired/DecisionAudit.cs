using System.IO;
using System.Text.Json.Nodes;
using LlmWpfPrototype.Services.Design;

// Independent arithmetic. A record accepted by this audit still needs a
// solver result and project acceptance checks. It authorizes no execution.
namespace LlmWpfPrototype.Research.Paired;
internal static class DecisionAudit
{
    internal enum Repeat { Incomplete, DifferentInputs, DifferentChoice, Consistent }
    public static int Status(double down,double gap,double maximum=48.0,double minimum=150.0,double band=.01)
    {
        if(!double.IsFinite(down)||!double.IsFinite(gap)||down<0||!double.IsFinite(maximum)||maximum<=0||
            !double.IsFinite(minimum)||minimum<0||!double.IsFinite(band)||band<0||!double.IsFinite(minimum+band))
            throw new InvalidDataException("受力数据或目标数值有误。");
        int code=(down>maximum?1:0)+(gap<=minimum+band?2:0);
        return code==0?4:code;
    }
    public static bool HoldAllowed(double down,double gap,bool keep) => Status(down,gap)==4||!keep;
    public static void ConfirmHistory(VehicleNumbers numbers,VehicleChoiceReceipt result)
    {
        var b=numbers.brief;
        var z=result.decision;
        int state=0;
        if(numbers.results.Length>0)
        {
            var x=numbers.results[^1];
            state=Status(x[2],x[3],b[12],b[13],b[14]);
        }
        if(z.state!=state||!result.stateVerified||!result.actionVerified||!result.selectionAllowed)
            throw new InvalidDataException("决策所述状态或动作与实际数值不匹配。");
        if(result.phase=="final" && z.id!=0)
        {
            var final=numbers.results.Single(x=>x[0]==z.id);
            if(Status(final[2],final[3],b[12],b[13],b[14])!=4)
                throw new InvalidDataException("不能保留违反本次约束的终选车。");
        }
    }
    public static Repeat Compare(IReadOnlyList<string> inputKeys,IReadOnlyList<string?> choices)
    {
        if(inputKeys.Count<2||inputKeys.Count!=choices.Count||inputKeys.Any(string.IsNullOrEmpty)||
            choices.Any(string.IsNullOrWhiteSpace))return Repeat.Incomplete;
        if(inputKeys.Distinct(StringComparer.Ordinal).Count()!=1)return Repeat.DifferentInputs;
        return choices.Distinct(StringComparer.Ordinal).Count()==1?Repeat.Consistent:Repeat.DifferentChoice;
    }
    public static Repeat RepeatOf(JsonNode a,JsonNode b)
    {
        static string Problem(JsonNode r)
        {
            var raw=r["numbers"]!.GetValue<string>();
            var values=ChatGptVehicleChoice.Read(System.Text.Encoding.UTF8.GetBytes(raw));
            var sorted=values with { candidates=values.candidates.OrderBy(x=>x[0]).ToArray() };
            return ChatGptVehicleChoice.Hash(System.Text.Json.JsonSerializer.Serialize(sorted));
        }
        static string? Action(JsonNode r)=>r["valid"]!.GetValue<bool>()&&r["decision"]!=null?
            string.Join("/",new[]{"id","action","state"}.Select(k=>r["decision"]![k]!.ToString())):null;
        return Compare([Problem(a),Problem(b)],[Action(a),Action(b)]);
    }
}
