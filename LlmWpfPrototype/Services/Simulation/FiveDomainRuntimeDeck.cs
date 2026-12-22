using System.Globalization;
using System.IO;
using System.Text;

namespace LlmWpfPrototype.Services.Simulation;

/// <summary>Fixed display and observation commands for the sealed five-domain deck only.</summary>
internal static class FiveDomainRuntimeDeck
{
    internal const string Usum = "PLOT_LC2_USUM_MAX";
    internal const string Seqv = "PLOT_LC2_SEQV_MAX";
    internal const string Fatigue = "PLOT_FATIGUE_SEQV_MAX";
    internal const string Walkway = "PLOT_LC7_SEQV_MAX";
    private const string Summary = "plot_legend_summary";

    // This same transform produces the verifier's second exact skeleton. Never apply it
    // to the source .inp, CAD exports, unrelated studies or previously solved cases.
    internal static string Apply(string deck)
    {
        var eol = deck.Contains("\r\n", StringComparison.Ordinal) ? "\r\n" : "\n";
        var lines = deck.Replace("\r\n", "\n", StringComparison.Ordinal).Split('\n');
        var result = new StringBuilder(deck.Length + 2048);
        void Add(string command) => result.Append(command).Append(eol);
        void Stage(string name)
        {
            // The reviewed deck uses /NOPR. Only enable output around this marker.
            Add("/GOPR");
            Add("/COM,JC_STAGE_" + name);
            Add("/NOPR");
        }

        var plots = 0;
        for (var i = 0; i < lines.Length; i++)
        {
            var line = lines[i];
            var command = line.Trim();
            if (command == "/PREP7") Stage("MESH");
            if (command.StartsWith("TIME,", StringComparison.Ordinal) && lines[i + 1].Trim() == "SOLVE")
                Stage("LC" + command[5]);
            if (command == "*IF,DO_FATIGUE,EQ,1,THEN") { Add(line); Stage("FATIGUE"); continue; }
            if (line == "*IF,DO_MODAL,EQ,1,THEN") { Add(line); Stage("MODAL"); continue; }
            if (command == "/SHOW,PNG,,0") Stage("PLOT");
            if (command == "*CFOPEN,metrics,csv") Stage("METRICS");

            if (command == "/PLOPTS,DATE,0")
            {
                Add("/PLOPTS,DATE,1");
                // MAPDL: 1 enables the date, 2 includes the native wall clock as well.
                line = "/PLOPTS,DATE,2";
            }
            else if (command == "/ESHAPE,2.2") line = "/ESHAPE,1";
            else if (command == "/GLINE,1,-1") line = "/GLINE,1,0";

            result.Append(line);
            if (i < lines.Length - 1) result.Append(eol);
            if (!command.StartsWith("PLNSOL,", StringComparison.Ordinal)) continue;
            var key = lines[i - 1].Trim() switch
            {
                "/TITLE,LC2 - Structure incl. walkway plates | USUM (mm)" => Usum,
                "/TITLE,LC2 - Primary truss | SEQV (MPa)" => Seqv,
                "/TITLE,JC-GD-NG 3D Fatigue Cyclic Stress Range Delta-Sigma (MPa, LC6<->LC1)" => Fatigue,
                "/TITLE,LC7 JT/T 1430 3.5kN Standing Load - SHELL181 Von Mises Stress (MPa)" => Walkway,
                _ => null
            };
            if (key is null) continue;
            // MAX is the actual SMX of the last display, not BMAX or a domain metric.
            Add($"*GET,{key},PLNSOL,0,MAX");
            Add($"*CFOPEN,{Summary},txt" + (plots++ == 0 ? "" : ",,APPEND"));
            Add($"*VWRITE,{key}");
            Add($"('{key}=',E24.16)");
            Add("*CFCLOS");
        }
        if (plots != 4) throw new InvalidOperationException("五域云图位置与审阅模板不符。");
        return result.ToString();
    }

    internal static FiveDomainVerificationReport WithPlotPeaks(FiveDomainVerificationReport report)
    {
        if (string.IsNullOrWhiteSpace(report.CaseDirectory)) return report;
        try
        {
            var file = Path.Combine(report.CaseDirectory, Summary + ".txt");
            if (!File.Exists(file) || new FileInfo(file).Length > 1024) return report;
            ApdlBatchRunner.RejectReparsePoints(file);
            var values = new Dictionary<string, double?>();
            foreach (var line in File.ReadLines(file))
            {
                var pair = line.Split('=', 2, StringSplitOptions.TrimEntries);
                if (pair.Length != 2 || pair[0] is not (Usum or Seqv or Fatigue or Walkway) ||
                    !double.TryParse(pair[1].Replace('D', 'E'), NumberStyles.Float, CultureInfo.InvariantCulture, out var v) ||
                    !double.IsFinite(v) || v <= 0 || !values.TryAdd(pair[0], v)) return report;
            }
            return report with
            {
                PlotLc2UsumMaxMm = values.GetValueOrDefault(Usum),
                PlotLc2SeqvMaxMpa = values.GetValueOrDefault(Seqv),
                PlotFatigueSeqvMaxMpa = values.GetValueOrDefault(Fatigue),
                PlotLc7SeqvMaxMpa = values.GetValueOrDefault(Walkway)
            };
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidOperationException or ArgumentException)
        {
            // Historical or unreadable legends must never be replaced by a different metric.
            return report;
        }
    }
}
