using System.Globalization;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private static readonly IReadOnlyDictionary<string, string> KnowledgeLabels = new Dictionary<string, string>
    {
        ["standards"] = "规范", ["cases"] = "案例", ["mother_vehicle"] = "母型",
        ["parameter_constraints"] = "约束", ["functional_modules"] = "模块", ["simulation_knowledge"] = "仿真"
    };

    private static bool IsCrossSectionIntent(string text) => Regex.IsMatch(text,
        @"桥梁?断面|桥梁?横截面|箱梁断面|断面(?:设计|选型|闭环|修复|参数|复核)|拓扑|斜臂.*?倾角|变倾角|(?:修改|改动|调整)后?复核|复核修改|review[- ]revise|brace topology|(?<![a-z0-9_])(?:FRXFR|[KX]_BRACE)(?![a-z0-9_])",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static bool NeedsEngineeringKnowledge(string text) => IsCrossSectionIntent(text) ||
        Regex.IsMatch(text, @"检查车|桥梁|门架|踏步|断面|材料|截面|规范|仿真|知识库|抗风|提载|减重|PI[- ]?GP|ANSYS|OOD|Q\d{3}", RegexOptions.IgnoreCase);

    private static string Counts(UnifiedEngineeringKnowledgePackage package) => string.Join("   ",
        KnowledgeLabels.Select(x => $"{x.Value} {package.StoreCounts.GetValueOrDefault(x.Key)}"));

    private static string BuildUnifiedEngineeringSourceSummary(UnifiedEngineeringKnowledgePackage package)
    {
        var rows = package.Hits.Select(hit => $"• {KnowledgeLabels[hit.StoreId]} · {hit.Title}  [{hit.SourceId}]");
        return $"本地检索来源（每库最多 1 条）\n{Counts(package)}\n" + string.Join("\n", rows);
    }

    private void RouteCrossSectionIntentToDrawer(string input)
    {
        if (!IsCrossSectionIntent(input) || IsCrossSectionBusy ||
            Regex.IsMatch(input, @"(?:不要|不用|别|禁止)(?:再)?(?:打开|展开|切换|修改|调整|更改)")) return;
        CsPromptText = input;
        var topology = Regex.Match(input, @"(?<![a-z0-9_])(?:FRXFR|[KX]_BRACE|standard)(?![a-z0-9_])", RegexOptions.IgnoreCase);
        if (topology.Success)
            CsBraceTopology = CsBraceTopologies.Single(x => x.Equals(topology.Value, StringComparison.OrdinalIgnoreCase));
        var angle = Regex.Match(input, @"(?:倾角|斜臂|角度)\s*(?:设为|为|改成|调整为|改为|=|至|取|调到)?\s*(-?\d+(?:\.\d+)?)\s*(?:°|度)?");
        if (input.Contains("母型默认") || input.Contains("原生实测") || input.Contains("弦杆轴线"))
            CsAngleMode = CsAngleModes[0];
        else if (angle.Success && double.TryParse(angle.Groups[1].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var degrees))
        {
            if (!Services.Design.Wave2EContract.IsControlledAngle(degrees))
                CsClarificationText = "倾角须在 30° 至 45° 内，保留原值。";
            else if (degrees == 32 && !input.Contains("概念") && !input.Contains("变倾角"))
                CsAngleMode = CsAngleModes[0];
            else
            {
                CsAngleMode = CsAngleModes[1];
                CsArmAngleDeg = degrees;
            }
        }
        else if (input.Contains("变倾角") || input.Contains("连续可调"))
            CsAngleMode = CsAngleModes[1];

        if (IsCrossSectionPanelExpanded) UpdateUnifiedEngineeringStatus();
        else IsCrossSectionPanelExpanded = true;
    }
}
