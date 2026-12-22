using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace LlmWpfPrototype.Services.Design;

/// <summary>Additional constraints for one editable task. A new task starts without inherited locks.</summary>
internal sealed class DesignRequirementMemory
{
    public string? Project { get; private set; }
    public string? LastText { get; private set; }
    public string Objective { get; private set; } = "mass";
    public double? PortalMinimum { get; private set; }
    public bool PendingPortal { get; private set; }
    public bool ConfirmLanding { get; private set; }
    public double Clearance { get; private set; } = CrossSectionEnvelopeService.DefaultMinCollisionClearanceMm;
    public double Reach { get; private set; } = CrossSectionEnvelopeService.DefaultMaxReachDistMm;
    public void UseCurrentThresholds(double minClearance, double maxReach)
    {
        Clearance = minClearance;
        Reach = maxReach;
    }
    public int? LockedN1 { get; private set; }
    public bool SectionOutsideScope { get; private set; }
    public bool LayoutAmbiguous { get; private set; }
    public int? LockedN2 { get; private set; }
    public string? InitialPlate { get; private set; }
    public bool OriginalPlateRequired { get; private set; }
    public string[] PermittedPlates { get; private set; } = [];

    private static double? Distance(string text, string name)
    {
        var m = Regex.Match(text, name + @"[^，。；,\d\-−]{0,14}?(\d+(?:\.\d+)?)\s*(毫米|mm|厘米|cm|米|m)(?![a-z])", RegexOptions.IgnoreCase);
        if (!m.Success || !double.TryParse(m.Groups[1].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var d)
            || !double.IsFinite(d)) return null;
        return d * (m.Groups[2].Value.ToLowerInvariant() switch { "m" or "米" => 1000, "cm" or "厘米" => 10, _ => 1 });
    }

    public string[] Merge(string? project, string text, IEnumerable<string> locks, int n1, int n2, string? plate)
    {
        Project = project;
        LastText = text;
        InitialPlate ??= plate;
        var set = new HashSet<string>(locks, StringComparer.OrdinalIgnoreCase);
        if (Regex.IsMatch(text, @"非对称(?:式)?(?:桥|箱梁|断面|布轨)|左右(?:翼缘|轨道|腹板).{0,8}(?:不等|不同|不对称)|不对称(?:箱梁|断面|布轨)|(?:双层|(?<!不)可伸缩式)(?:桥梁)?检查车"))
            SectionOutsideScope = true;
        else if (Regex.IsMatch(text, @"(?:改为|确认|采用)(?:普通|对称)(?:式)?(?:箱梁|断面)"))
            SectionOutsideScope = false;
        // A numeric layout lock has priority over the previous preview selection.
        var midNumbers = new HashSet<int>();
        var armNumbers = new HashSet<int>();
        foreach (var c in Regex.Split(text, @"[，。；;\n]"))
        {
            bool Has(string pat) => Regex.IsMatch(c, pat, RegexOptions.IgnoreCase);
            if (Has(@"(?:取消|解除)(?:原有|之前的)?(?:总体)?布置(?:限制|锁定)|允许调整(?:总体)?布置"))
                set.Remove("layout");
            else if (Has(@"锁定(?:总体)?布置|(?:总体)?布置(?:固定|锁定|不变)|不得(?:调整|改变)布置"))
                set.Add("layout");
            if (Has(@"(?:取消|解除)(?:原有)?弦杆(?:截面)?(?:限制|锁定)|允许调整弦杆(?:截面)?"))
                set.Remove("chord_section");
            else if (Has(@"锁定弦杆(?:截面)?|弦杆(?:截面)?(?:保持不变|不变|锁定|固定)"))
                set.Add("chord_section");
            if (Has(@"(?:取消|解除)(?:原有|之前的)?中跨节数(?:限制|锁定)|中跨节数(?:限制|锁定)(?:已|可以)?取消|允许调整中跨节数"))
                set.Remove("n1");
            else if (Has(@"中跨.{0,6}(?:锁定|不变|原节数|原来的节数|不得调整)|锁定中跨")) set.Add("n1");
            void ReadLock(string axis, string name, HashSet<int> numbers)
            {
                if (Has(@"可选|比如|例如|假如|可以|优先|备选|取消|解除|允许调整|不锁定|最多|至少|不得超过|以内|大于|小于")) return;
                var pattern = $@"(?:(?:{name})(?:桁架)?(?:节数)?\s*(?:锁定|固定|选用|保持|改)?(?:成|为|在|取|=|：|:)?\s*(\d+)\s*节|(?<![\da-z]){axis}\s*[=:：]\s*(\d+)(?![\d.]))";
                foreach (Match match in Regex.Matches(c, pattern, RegexOptions.IgnoreCase))
                    if (int.TryParse(match.Groups[1].Success ? match.Groups[1].Value : match.Groups[2].Value, out var number))
                        numbers.Add(number);
            }
            ReadLock("N1", "中跨|中间段", midNumbers);
            ReadLock("N2", "斜臂|斜跨", armNumbers);
            if (Has(@"(?:取消|解除)(?:原有|之前的)?斜臂节数(?:限制|锁定)|斜臂节数(?:限制|锁定)(?:已|可以)?取消|允许调整斜臂节数"))
                set.Remove("n2");
            else if (Has(@"斜臂.{0,6}(?:锁定|不变|原节数|原来的节数|不得调整)|锁定斜臂")) set.Add("n2");
            if (Has(@"(?:取消|解除)(?:原有)?板材锁定|板材(?:可以换|允许更换)|允许更换板材"))
            {
                set.Remove("plate_material");
                OriginalPlateRequired = false;
            }
            else if (Has(@"禁止换材|不得换材|板材(?:不能换|锁定|不变|固定)|沿用.{0,6}板材"))
            {
                set.Add("plate_material");
                OriginalPlateRequired |= Has(@"(?:最初|原始|原来)的?板材");
            }
            if (Has(@"改动字段最少|少改字段|最少改动")) Objective = "edits";
            if (Has(@"净距最大|最大净距")) Objective = "clearance";
            if (Has(@"优先轻量化|尽量轻|轻量化优先|优先减重|能轻就轻")) Objective = "mass";
            const string minGap = @"(?:最小(?:防撞|桥侧)?净距|(?:桥侧|防撞)?净距(?:至少|不小于|不低于|最小|下限|要求|改为|为|≥|>=))";
            const string maxReach = @"(?:(?:最远|最大|允许)?(?:检修|作业|可达|操作)距离(?:不超过|不大于|上限|要求|改为|为|≤|<=)|(?:最远|最大)(?:检修|作业|可达|操作)距离)";
            if (Has(minGap + @"[^，。；,\d]{0,14}\d")) Clearance = Distance(c, minGap) ?? 0;
            if (Has(maxReach + @"[^，。；,\d]{0,14}\d")) Reach = Distance(c, maxReach) ?? 0;
            if (Has(@"固定(?:侧|门架).{0,12}(?:余量|间隙|最少|至少)"))
            {
                PortalMinimum = Distance(c, @"固定(?:侧|门架)");
                PendingPortal = PortalMinimum is null;
            }
            else if (PendingPortal && Distance(c, @"(?:最少|至少|余量|间隙)") is double minimum)
            {
                PortalMinimum = minimum;
                PendingPortal = false;
            }
            if (Has(@"(?:不要求|无需|取消).{0,8}登临")) ConfirmLanding = false;
            else if (Has(@"(?:必须|需要|要求|请确认).{0,12}(?:实际|人员)?登临|不能确认实际登临")) ConfirmLanding = true;
        }
        var declarations = Regex.Matches(text, @"(?:^|[\n；;。])\s*板材备选\s*[=：:]\s*([A-Za-z0-9,\-，、 ]+)(?=$|[\n；;。])");
        if (declarations.Count > 0)
            PermittedPlates = Regex.Split(declarations[^1].Groups[1].Value.Trim(), @"[,，、\s]+");
        if (midNumbers.Count > 0 || armNumbers.Count > 0)
        {
            LayoutAmbiguous = midNumbers.Count > 1 || armNumbers.Count > 1;
            if (midNumbers.Count == 1) { LockedN1 = midNumbers.Single(); set.Add("n1"); }
            if (armNumbers.Count == 1) { LockedN2 = armNumbers.Single(); set.Add("n2"); }
        }
        else if (!set.Overlaps(["layout","n1","n2"])) LayoutAmbiguous = false;
        LockedN1 = set.Contains("layout") || set.Contains("n1") ? LockedN1 ?? n1 : null;
        LockedN2 = set.Contains("layout") || set.Contains("n2") ? LockedN2 ?? n2 : null;
        return set.OrderBy(k => k, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    internal void ConfirmLayoutChange(string field, int n1, int n2)
    {
        if (field == "n1" && LockedN1.HasValue) LockedN1 = n1;
        else if (field == "n2" && LockedN2.HasValue) LockedN2 = n2;
        else throw new InvalidOperationException("未找到对应的节数锁。");
    }

    internal void ConfirmPlateChange() => OriginalPlateRequired = false;

    public static bool ValidPatches(JsonElement root)
    {
        if (!root.TryGetProperty("independent_patches_pass", out var ok) || ok.ValueKind != JsonValueKind.True ||
            !root.TryGetProperty("independent_patches", out var map) || map.ValueKind != JsonValueKind.Object ||
            !root.TryGetProperty("audit", out var audit) || !audit.TryGetProperty("limits", out var limits) ||
            !limits.TryGetProperty("dk_allow_mpa", out var dk) || dk.ValueKind != JsonValueKind.Number ||
            !dk.TryGetDouble(out var limit) || !double.IsFinite(limit) || limit <= 0) return false;
        foreach (var z in new[] { "P11", "P16", "P18" })
        {
            if (!map.TryGetProperty(z, out var v) || v.ValueKind != JsonValueKind.Object ||
                !v.TryGetProperty("evidence_valid", out var ev) || ev.ValueKind != JsonValueKind.True ||
                !v.TryGetProperty("pass", out var pass) || pass.ValueKind != JsonValueKind.True ||
                !v.TryGetProperty("peak_mpa", out var p) || p.ValueKind != JsonValueKind.Number ||
                !v.TryGetProperty("screen_limit_mpa", out var c) || c.ValueKind != JsonValueKind.Number ||
                !p.TryGetDouble(out var peak) || !c.TryGetDouble(out var cap) ||
                !double.IsFinite(peak) || !double.IsFinite(cap) || peak <= 0 || peak > cap || Math.Abs(cap-limit) > .05)
                return false;
        }
        return true;
    }
}
