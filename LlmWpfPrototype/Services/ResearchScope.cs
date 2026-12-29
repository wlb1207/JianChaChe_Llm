using System.Text.RegularExpressions;

namespace LlmWpfPrototype.Services;

internal static class ResearchScope
{
    public const string Notice = "研究级辅助设计 · engineering_release: false · 不作为工程放行依据";

    // For presentation and exported copy only. Never rewrite filesystem paths used for I/O.
    private static readonly Regex PriorBrand = new("三六(?:重工)?|sanliu",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.NonBacktracking);

    public static string NeutralText(string text) => PriorBrand.Replace(text, "项目单位");
}
