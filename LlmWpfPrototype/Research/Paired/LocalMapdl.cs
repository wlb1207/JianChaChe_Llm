using System.Diagnostics;
using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;
using static LlmWpfPrototype.Research.Paired.PairedSource;

namespace LlmWpfPrototype.Research.Paired;

internal sealed partial class Desk
{
    // Keep the protocol numeric and fixed. Neither user text nor a command path is forwarded.
    private const string ReaderSha = "55933d7772d04b6249c6e05016a024dc504ed8ace16c9257c479a0ce5447a135";
    private const string ReferenceSha = "eeb44e0ea171eb721e8a6fb0700c9a2f87145a681d2a80aca8e58ae35f0e9bc2";
    private const string AnsysSha = "f203249df0a084497fe07a73a861f8078cf6e554c26f6f571dd5555f7480dbc0";
    private sealed record Calculation(int Id,string Study,string Design,string Group,string Deck,
        double Mass,double Down,double Gap,int Mesh,string Label);
    private sealed record Receipt(string Folder,double Mass,double Down,double Gap,int LcDown,int LcGap,
        double MinReaction,double Seconds,string Storage = "");

    private static Receipt VerifyReceipt(Calculation job,string token,JsonNode ok)
    {
        Check(I(ok["solves"])==1 && S(ok["token"])==token, "本次任务号不对应。");
        string folder=Path.Combine(Artifact,"v3_recheck",token);
        string report=Path.Combine(folder,"checked.json");
        Check(new FileInfo(report).Length is >0 and <256000,"本次复核记录长度异常。");
        byte[] data=File.ReadAllBytes(report);
        using var bytes=new MemoryStream(data,false);
        Check(Hash(bytes)==S(ok["sha256"]),"本次复核记录已变更。");
        var r=JsonNode.Parse(data)!;
        Check(I(r["id"])==job.Id && S(r["token"])==token && S(r["study"])==job.Study &&
              S(r["design"])==job.Design && S(r["group"])==job.Group && S(r["deck"])==job.Deck &&
              S(r["op"])=="solve" && I(r["model_calls"])==0 && I(r["solves"])==1 &&
              !B(r["engineering_release"]) && S(r["reference_sha256"])==ReferenceSha &&
              S(r["executable_sha256"])==AnsysSha,"复算身份、版本或范围有误。");
        Check(Hash(Path.Combine(folder,"case.inp"))==job.Deck &&
              Hash(Path.Combine(folder,"checkfe.rst"))==S(r["rst"]) &&
              Hash(Path.Combine(folder,"case.out"))==S(r["log"]) &&
              Hash(Path.Combine(folder,"check.csv"))==S(r["csv"]),"输入或新生成的结果文件不完整。");

        var steps=r["steps"]!.AsArray().Select(z=>z!).ToArray();
        Check(steps.Length==12 && steps.Select(z=>I(z["lc"])).SequenceEqual(Enumerable.Range(1,12)),
              "结果应包含 LC1 至 LC12。");
        Check(steps.All(z=>new[]{"mass","down","gap","norm","stress","min_reaction","error","balance"}.All(k=>double.IsFinite(D(z[k]))) &&
              Math.Abs(D(z["mass"])-job.Mass)<.001 && D(z["error"]) is >=0 and <.00002 &&
              D(z["balance"]) is >=0 and <.01),"本次二进制结果与提取值或载荷平衡不符。");
        var deflection=steps.Where(z=>I(z["lc"]) is 2 or 8 or 9 or 10).MaxBy(z=>D(z["down"]))!;
        var clearance=steps.MinBy(z=>D(z["gap"]))!;
        Check(I(r["lc_down"])==I(deflection["lc"]) && D(r["down"])==D(deflection["down"]) &&
              I(r["lc_gap"])==I(clearance["lc"]) && D(r["gap"])==D(clearance["gap"]) &&
              D(r["mass"])==D(steps[0]["mass"]) && double.IsFinite(D(r["elapsed"])) && D(r["elapsed"])>0,
              "偏载下挠、受载净距或工况号不对应。");
        return new(folder,D(r["mass"]),D(r["down"]),D(r["gap"]),I(r["lc_down"]),I(r["lc_gap"]),
            steps.Min(z=>D(z["min_reaction"])),D(r["elapsed"]));
    }

    private static async Task<Receipt> CalculateRegistered(Calculation job)
    {
        Check(Hash(SolverScript)==ReaderSha && Hash(SolverReference)==ReferenceSha,
              "求解程序或三维测点版本变化，未启动。");
        var token=Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(Path.Combine(Base,@"runtime\Temp"));
        Check(!Directory.Exists(Path.Combine(Artifact,"v3_recheck",token)),"本次结果目录已存在。");
        var start=LocalPython(SolverScript,includePackages:true);
        // A run owns the shared MAPDL lock. Never kill a solver process or auto-retry a failed job.
        using var process=Process.Start(start)??throw new IOException("无法启动复算程序。");
        var output=process.StandardOutput.ReadToEndAsync();
        var errors=process.StandardError.ReadToEndAsync();
        await process.StandardInput.WriteAsync(JsonSerializer.Serialize(new{
            id=job.Id,study=job.Study,design=job.Design,group=job.Group,deck=job.Deck,token,op="solve"
        }));
        process.StandardInput.Close();
        await process.WaitForExitAsync();
        var json=await output;
        await errors;
        Check(process.ExitCode==0 && json.Length is >0 and <4096,"未收到有效的本机复算回执。");
        var reply=JsonNode.Parse(json)!;
        if(!B(reply["ok"]))throw new InvalidDataException(S(reply["error"]));
        var receipt=VerifyReceipt(job,token,reply);
        string storage=await Services.Simulation.SolverResultArchive.SubmitAsync(receipt.Folder,"checkfe","paired");
        return receipt with { Storage=storage };
    }
}
