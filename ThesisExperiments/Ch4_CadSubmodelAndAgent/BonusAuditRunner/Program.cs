using System.Text;

namespace BonusAuditRunner;

internal static class Program
{
    [STAThread]
    private static int Main(string[] args)
    {
        Console.OutputEncoding = Encoding.UTF8;
        var mode = args.Length > 0 ? args[0].Trim().ToLowerInvariant() : "sw-pair-audit";
        return mode switch
        {
            "sw-pair-audit" => SwPairAuditRunner.RunAsync().GetAwaiter().GetResult(),
            "pigp-dryrun" => PiGpGateBenchmarkRunner.RunDryRun(),
            "pigp-gate-benchmark" => PiGpGateBenchmarkRunner.RunLiveBenchmarkAsync().GetAwaiter().GetResult(),
            _ => throw new ArgumentException($"Unknown mode: {mode}")
        };
    }
}
