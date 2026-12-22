using System.Globalization;
using System.Text.RegularExpressions;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Knowledge;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    private static readonly IReadOnlyDictionary<string, string> KnowledgeLabels = new Dictionary<string, string>
    {
        ["standards"] = "规范条文", ["cases"] = "Clean 实算案例", ["mother_vehicle"] = "母型工程边界",
        ["parameter_constraints"] = "设计约束规则", ["functional_modules"] = "功能模块说明", ["simulation_knowledge"] = "仿真校验规范"
    };

    // An arm count or a bridge dimension must not be read as an angle.
    private const string LayoutVerb = @"(?:设为|设置为|设成|改成|改为|改到|调整为|调成|调至|调到|为|至|取|=|：|:)";
    private const string AngleNumber = @"(?<degrees>[+-]?\d+(?:\.\d+)?)";
    private static readonly Regex ArmAngleRequest = new(
        @"(?:斜臂\s*(?:的?\s*(?:倾角|角度))?|倾角|角度)\s*" + LayoutVerb + @"?\s*" + AngleNumber +
        @"(?:\s*[°度]|(?=\s*(?:$|[，,。；;、]|和|并)))|(?:想要|希望|要)\s*" + AngleNumber + @"\s*[°度]|" +
        @"(?<![\d.])" + AngleNumber + @"\s*[°度](?=\s*[，,、]?\s*(?:换成|改用|用)?\s*(?:[XK]\s*型?\s*撑|交叉加强|标准腹杆))",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex BraceRequest = new(
        @"(?<![a-z0-9_])(?:(?<fr>FRXFR|交叉\s*加强(?:腹杆)?)|(?<k>K_BRACE|K\s*型?\s*撑)|" +
        @"(?<x>X_BRACE|X\s*型?\s*撑)|(?<standard>standard|标准\s*斜?腹杆))(?![a-z0-9_])",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static bool IsCrossSectionIntent(string text) =>
        ArmAngleRequest.IsMatch(text) || BraceRequest.IsMatch(text) || Regex.IsMatch(text,
            @"桥梁?断面|桥梁?横截面|箱梁断面|断面(?:设计|选型|闭环|修复|参数|复核)|拓扑|斜臂.*?倾角|变倾角|母型默认|(?:修改|改动|调整)后?复核|复核修改|review[- ]revise|brace topology",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static bool NeedsEngineeringKnowledge(string text) => IsCrossSectionIntent(text) ||
        Regex.IsMatch(text, @"检查车|桥梁|门架|踏步|断面|材料|截面|规范|仿真|知识库|抗风|提载|减重|PI[- ]?GP|ANSYS|OOD|Q\d{3}", RegexOptions.IgnoreCase);

    private static string Counts(UnifiedEngineeringKnowledgePackage package) => string.Join("   ",
        KnowledgeLabels.Select(x => $"{x.Value} {package.StoreCounts.GetValueOrDefault(x.Key)}"));

    private static string BuildUnifiedEngineeringSourceSummary(UnifiedEngineeringKnowledgePackage package)
    {
        var rows = package.Hits.Select(hit =>
            KnowledgeDisclosureGuard.UserFacingStoreLabel(hit.StoreId, hit.Title)).Distinct();
        return "本地检索范围　" + string.Join("、", rows);
    }

    private void RouteCrossSectionIntentToDrawer(string input)
    {
        if (!IsCrossSectionIntent(input) || IsCrossSectionBusy ||
            Regex.IsMatch(input, @"(?:不要|不用|别|禁止)(?:再)?(?:打开|展开|切换|修改|调整|更改)")) return;
        // Only the dedicated turn and a parsed bridge may apply numeric or brace edits.
        if (ArmAngleRequest.IsMatch(input) || BraceRequest.IsMatch(input) || CsNeedsProfile ||
            Regex.IsMatch(input, @"不要|别用|勿用|不用|禁止|有什么|为什么|如何|怎么|区别|哪个好|是否|[?？]")) return;
        if (!HasCurrentSectionConversation) CsPromptText = input;
        ApplySectionLayoutIntent(input);
        ShowDesignStep(2);
        UpdateUnifiedEngineeringStatus();
    }

    private const string AngleRangeHint = "倾角须在 30° 至 45° 内，保留原值。";

    private bool ApplySectionLayoutIntent(string input)
    {
        var angle = ArmAngleRequest.Match(input);
        var topology = BraceRequest.Match(input);
        if (angle.Success)
        {
            if (!double.TryParse(angle.Groups["degrees"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var degrees)
                || !Services.Design.Wave2EContract.IsControlledAngle(degrees))
            {
                CsClarificationText = AngleRangeHint;
                return false;
            }
            if (CsClarificationText == AngleRangeHint) CsClarificationText = string.Empty;
            if (input.Contains("概念") || input.Contains("变倾角")) CsAngleMode = CsAngleModes[1];
            CsArmAngleDeg = degrees;
        }
        else if (input.Contains("母型默认") || input.Contains("原生实测") || input.Contains("弦杆轴线"))
            CsAngleMode = CsAngleModes[0];
        else if (input.Contains("变倾角") || input.Contains("连续可调"))
            CsAngleMode = CsAngleModes[1];

        if (topology.Success)
            CsBraceTopology = topology.Groups["fr"].Success ? "FRXFR" :
                topology.Groups["k"].Success ? "K_BRACE" :
                topology.Groups["x"].Success ? "X_BRACE" : "standard";
        return true;
    }
}
