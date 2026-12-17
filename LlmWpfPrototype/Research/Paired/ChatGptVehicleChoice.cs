using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
namespace LlmWpfPrototype.Services.Design;

// Only bounded numeric columns may cross this boundary. An assembly, its file name,
// its local ID, chat history, raw solver output and a project name stay on this PC.
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record VehicleNumbers(double[] brief, double[][] candidates, double[][] results, int[] previous);
[JsonUnmappedMemberHandling(JsonUnmappedMemberHandling.Disallow)]
public sealed record VehicleAnswer(int id, int alternate, int state, int action, int predict, string why);
public sealed record VehicleChoiceReceipt(string phase, bool reverse, string configuredModel, string serviceHash,
    string instructions, string numbers, string numbersHash, string answer, string answerHash, int streamDeltas,
    int elapsedMs, VehicleAnswer decision, bool stateVerified, bool actionVerified, bool selectionAllowed);

public static class ChatGptVehicleChoice
{
    public static string Hash(byte[] bytes)=>Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();
    public static string Hash(string value)=>Hash(Encoding.UTF8.GetBytes(value));
    private static void Check(bool ok,string msg)
    {
        if(ok)return;
        var problem=new InvalidDataException(msg);
        // Use only our fixed reason codes in failure receipts, never an API body or request URL.
        problem.Data["reason"]=msg switch {
            "回复长度或格式异常。"=>"text_format",
            "模型回复缺项或出现重复字段。"=>"reply_fields",
            "模型的状态码或说明不符合要求。"=>"reply_value",
            "选择的编号不在输入中。"=>"choice_range",
            _=>"input_validation"};
        throw problem;
    }
    private static bool Int(double v)=>v==Math.Truncate(v);
    private static bool Numeric(double[] row,int n)=>row is not null && row.Length==n && row.All(v=>double.IsFinite(v)&&Math.Abs(v)<100_000_000);
    public static VehicleNumbers Read(byte[] bytes)
    {
        Check(bytes.Length is >0 and <100000,"输入长度不符。");
        using var doc=JsonDocument.Parse(bytes);
        Check(doc.RootElement.ValueKind==JsonValueKind.Object&&doc.RootElement.EnumerateObject().Select(x=>x.Name).Order().SequenceEqual(new[]{"brief","candidates","previous","results"}),"输入字段不对应。");
        var p=JsonSerializer.Deserialize<VehicleNumbers>(bytes)??throw new InvalidDataException("缺少桥型。");
        Check(Numeric(p.brief,17)&&p.candidates is {Length:>0 and <=96}&&p.results is {Length:<=6}&&p.previous is {Length:0 or 2},"只允许约定数量的数值。");
        var b=p.brief;
        Check(b.Take(11).All(x=>x>0)&&b[0]<b[1]&&b[2]<=b[3]&&b[3]<=b[1]&&b[11]>=0&&b[12]>0&&b[13]>=b[9]&&b[14]==.01&&
            Int(b[15])&&b[15] is >=1 and <=6&&Int(b[16])&&b[16] is >=0 and <=2,"桥梁、载荷、目标或试算上限无效。");
        var ids=new HashSet<double>();
        foreach(var c in p.candidates)
        {
            Check(Numeric(c,13)&&Int(c[0])&&c[0] is >0 and <=96&&ids.Add(c[0])&&c[1] is 70 or 80&&c[2]==5
                &&Int(c[3])&&c[3] is >=3 and <=5&&Int(c[4])&&c[4] is >=4 and <=6&&Math.Abs(c[5])<=100&&c[6]>0&&
                c[7]>=b[9]-.000001&&c[8]<=b[8]+.000001&&c[9]>=-.000001,"候选几何未核实。");
            var area=c[1]*c[1]-Math.Pow(c[1]-2*c[2],2);
            Check(Math.Abs(area-c[10])<1e-6&&Math.Abs((Math.Pow(c[1],4)-Math.Pow(c[1]-2*c[2],4))/12-c[11])<1e-5&&Math.Abs(area*.00785-c[12])<1e-6,"名义截面数据不对应。");
        }
        var measured=new HashSet<double>();
        foreach(var x in p.results)
        {
            Check(Numeric(x,10)&&ids.Contains(x[0])&&measured.Add(x[0])&&x[1]>0&&x[2]>=0
                &&Math.Abs(b[12]-x[2]-x[4])<.000002 && Math.Abs(x[3]-b[13]-b[14]-x[5])<.000002 &&
                x[6] is 1 or 2 or 3 && x[7] is 75 or 100 && x[8] is 1 or 2 or 3 && x[9] is 75 or 100,"结果与登记指标不一致。");
        }
        Check(measured.Count<=b[15]&&p.previous.All(v=>v==0||ids.Contains(v)),"历史或复议超出范围。");
        return p;
    }
    public static (string Instructions,string Numbers) Request(VehicleNumbers p,string phase,bool reverse)
    {
        Check(phase is "initial" or "feedback" or "resolve" or "final","未知阶段。");
        Check((phase=="initial")== (p.results.Length==0) && (phase=="resolve")== (p.previous.Length==2)
            && (phase=="final" || p.results.Length<p.brief[15]),"选车阶段与已有结果不对应。");
        var order=reverse?p.candidates.Reverse().ToArray():p.candidates;
        var nums=JsonSerializer.Serialize(p with {candidates=order});
        Read(Encoding.UTF8.GetBytes(nums));
        var task=phase switch {
            "initial"=>"本轮通过几何和命令流初筛，尚无实算。提议首辆值得试算的构型。state=0，action=0，predict=0。权衡质量和两项约束的余量，优先选出便于后续迭代的起点。",
            "feedback"=>"只看已有实算，独立判断最近一辆的状态。提出下一辆未试构型或有依据地停止。尽可能用有针对性的改法获得信息或改善短板，若已达标则考虑改善主目标。至少一个未试且有价值的方案时允许继续。",
            "resolve"=>"对同一批选项的两次建议存在分歧。previous仅是之前的两个提名编号。独立考虑利弊，可以从所有未试构型中重选或停止。不要按出现顺序选。",
            _=>"结束本次对照。state仍按最后一辆判断。只在已算且同时符合两项目标的车中按主目标选最优。主目标相同先取质量小的，再取最早试算的。都不满足时id=0。action=6，predict=0。"
        };
        var sys="""
你是桥梁检查车研究用设计决策模块。只评估随附的数字，不能把未试方案当成已算，也不作工程放行。候选编号无优劣含义。长度mm，力kN，风压Pa，质量kg。
brief依次为轨距、桥面全宽、底宽、腹板顶宽、梁高、走道到梁底高度、翼缘根厚、尖厚、最大检修距离、静态最小间隙、试验额定载荷、风压、偏载最大下挠上限、受载内柱间隙下限、临界带、总试算车数上限、主目标码。0最小有限元质量，1最小下挠，2最大受载间隙。下挠不大于上限，受载间隙须严格大于下限加临界带。两项是研究筛选条件。
candidates每行依次为编号、方管边长、壁厚、中跨节数、每臂节数、每侧相对整节的臂长调节量、车宽、静态投影间隙、最大检修距离、登临径向余量、忽略圆角的弦杆截面积mm²和惯性矩mm⁴、弦杆单位长度理论质量kg/m。静态投影间隙不等同受载间隙，径向余量不代表通行。截面指标不是整车结果。改变臂长时可比较同截面同节数的静距变化，不能当成精确预测。
results以实算时间先后排列，每行依次为编号、有限元质量、偏载最大下挠、最小受载间隙、下挠余量、扣临界带的间隙余量、下挠控制位置码和偏载百分比、间隙控制位置码和偏载百分比。位置码1原端部、2塔脚等分、3塔顶面压，是对照假设。下挠余量为负或间隙余量小于等于0时优先修复。
只返回一个紧凑JSON对象，不要Markdown，只用6个键。{"id":整数,"alternate":整数,"state":整数,"action":整数,"predict":整数,"why":"一两句简体中文，说明指标和取舍，限120字"}。
id是提议试算的未试编号(终选时是已算编号)，停选填0。alternate是可选备用编号，无则0，不自动提交。state按最近实算填0初选、1仅下挠不满足、2仅间隙不满足、3两项不满足、4两项满足。
action相对最近车填0初选、1仅加大弦杆、2仅减小弦杆、3仅加长双臂、4仅缩短双臂、5节数或多变量改变、6停止或终选。predict是相对最近车最有把握的一项预测，0无把握、1下挠减小、2间隙增大、3质量减小。停选时action=6、predict=0。
""";
        return (sys.ReplaceLineEndings("\n")+"\n"+task,nums);
    }
    public static int State(VehicleNumbers p)
    {
        if(p.results.Length==0)return 0;
        var x=p.results[^1];var code=(x[4]<0?1:0)+(x[5]<=0?2:0);
        return code==0?4:code;
    }
    public static int BestMeasured(VehicleNumbers p)
    {
        // The programme audits a final answer. It never substitutes this index for the agent's.
        var eligible=p.results.Where(x=>x[4]>=0&&x[5]>0);
        return (int)(eligible.OrderBy(x=>p.brief[16] switch {1=>x[2],2=>-x[3],_=>x[1]})
            .ThenBy(x=>x[1]).FirstOrDefault()?[0]??0);
    }
    public static int ActionCode(VehicleNumbers p,int id,string phase)
    {
        if(id==0||phase=="final")return 6;
        if(p.results.Length==0)return 0;
        var old=p.candidates.Single(x=>x[0]==p.results[^1][0]);
        var pick=p.candidates.Single(x=>x[0]==id);
        if(old[3]!=pick[3]||old[4]!=pick[4]||(old[1]!=pick[1]&&old[5]!=pick[5]))return 5;
        if(old[1]!=pick[1])return pick[1]>old[1]?1:2;
        return pick[5]>old[5]?3:4;
    }
    public static VehicleAnswer Parse(string raw)
    {
        Check(raw.Length<=4096&&raw.All(c=>!char.IsControl(c)||c is '\n' or '\r' or '\t'),"回复长度或格式异常。");
        var text=raw.Trim();
        if(text.StartsWith("```json",StringComparison.OrdinalIgnoreCase)&&text.EndsWith("```"))text=text[7..^3].Trim();
        using var doc=JsonDocument.Parse(text);
        Check(doc.RootElement.ValueKind==JsonValueKind.Object&&doc.RootElement.EnumerateObject().Select(x=>x.Name).Order().SequenceEqual(new[]{"action","alternate","id","predict","state","why"}),"模型回复缺项或出现重复字段。");
        var answer=JsonSerializer.Deserialize<VehicleAnswer>(text)??throw new InvalidDataException("未返回选型。");
        Check(answer.id>=0 && answer.alternate>=0&&answer.state is >=0 and <=4&&answer.action is >=0 and <=6&&
            answer.predict is >=0 and <=3&&!string.IsNullOrWhiteSpace(answer.why)&&answer.why.Length<=220
            &&!Regex.IsMatch(answer.why,@"[\x00-\x1F<>]|https?://|[A-Za-z]:\\|[A-Za-z0-9_+=/]{35,}"),"模型的状态码或说明不符合要求。");
        return answer;
    }
    public static VehicleChoiceReceipt Validate(string model,string dll,VehicleNumbers p,string phase,bool reverse,string raw,int deltas,int ms)
    {
        var (instructions,numbers)=Request(p,phase,reverse);
        var a=Parse(raw);
        var seen=p.results.Select(x=>x[0]).ToHashSet();
        Check((a.id==0||p.candidates.Any(c=>c[0]==a.id)) && (a.alternate==0||a.alternate!=a.id&&p.candidates.Any(c=>c[0]==a.alternate)),"选择的编号不在输入中。");
        var ok=phase=="final"?a.id==BestMeasured(p):a.id==0||!seen.Contains(a.id);
        var act=a.action==ActionCode(p,a.id,phase)&&(!(phase is "initial" or "final"||a.id==0)||a.predict==0);
        return new(phase,reverse,model,dll,instructions,numbers,Hash(numbers),raw,Hash(raw),deltas,ms,a,a.state==State(p),act,ok);
    }
}
