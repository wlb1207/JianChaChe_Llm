using System.Text.RegularExpressions;

namespace LlmWpfPrototype.Services.Design;

public sealed record GlossaryTermEntry(
    string Key,
    IReadOnlyList<string> MatchTokens,
    string DisplayTitle,
    string PlainSummary,
    string StandardReference,
    string AskSideChatPrompt);

public sealed record ColloquialScenarioInference(
    bool HasColloquialOverride,
    CorrosionEnvironmentLevel? InferredCorrosion,
    string? InferredFatigueWorkClass,
    string MappingNoteMarkdown);

/// <summary>
/// Dual-audience intelligence helper:
/// 1) Interactive engineering glossary bridging plain Chinese explanations for beginners ("小白")
///    with verbatim GB/T 3811 / JT/T 1430 / GB 50017 / ANSYS FEA definitions for senior engineers ("专家").
/// 2) Colloquial scenario-to-standard auto-mapper translating everyday working-environment &amp; duty-cycle
///    phrases into rigorous corrosion boundaries and E1..E8 fatigue utilization classes.
/// </summary>
public static class EngineeringGlossaryAndScenarioService
{
    private static readonly IReadOnlyList<GlossaryTermEntry> GlossaryEntries =
    [
        new(
            Key: "LC1",
            MatchTokens: ["LC1", "组合A"],
            DisplayTitle: "LC1 · 常规对称满载工况（国标组合 A）",
            PlainSummary: "模拟平时正常满负荷干活的状态：整车自重 + 额定 1600 kg 人员与设备均匀站满、无大风。用来看日常作业时钢材受力和悬臂往下垂多少。",
            StandardReference: "GB/T 3811—2008 第 3.2 节载荷组合 A（常规载荷组合，安全系数 n=1.48）",
            AskSideChatPrompt: "请用通俗语言并结合国标条文，解释本检查车的「LC1 常规对称满载（组合A）」具体怎么加载、卡哪些合格指标？"),
        new(
            Key: "LC2",
            MatchTokens: ["LC2", "组合B"],
            DisplayTitle: "LC2 · 单侧偏载 + 6级大风最不利工况（国标组合 B）",
            PlainSummary: "正常工作里最严酷的考验：人和工具集中偏在一侧悬臂端，同时遭遇 6 级横风吹袭。既测最大应力，也测悬臂下垂和被风横向吹歪的侧摆量。",
            StandardReference: "GB/T 3811—2008 组合 B（考虑风载 n=1.34）+ JT/T 1430—2022 6级工作风（q=125 Pa）",
            AskSideChatPrompt: "为什么「LC2 单侧偏载+6级风（组合B）」通常是这台双悬臂检查车的控制工况？请通俗解释。"),
        new(
            Key: "LC3",
            MatchTokens: ["LC3", "动载试验"],
            DisplayTitle: "LC3 · 1.25 倍超载动载试验工况",
            PlainSummary: "模拟出厂验收时挂上 1.25 倍额定重物（如 2000 kg）在轨道上行走、制动，检验整车动态行走平不平稳、结构有无异常变形。",
            StandardReference: "JT/T 1430—2022 第 6.5 节动载试验要求（1.25×额定载荷）",
            AskSideChatPrompt: "请解释检查车出厂验收中的「LC3 1.25倍动载试验」具体怎么做、怎么算合格？"),
        new(
            Key: "LC4",
            MatchTokens: ["LC4", "组合C", "静载试验"],
            DisplayTitle: "LC4 · 1.50 倍超载静压试验工况（国标组合 C）",
            PlainSummary: "模拟出厂前挂 1.5 倍超载重物（如 2400 kg）静置加压，检验极端超载下主梁会不会发生永久弯曲（屈服失稳）。",
            StandardReference: "JT/T 1430—2022 静载试验（1.50×额定载荷）+ GB/T 3811 特殊载荷组合 C（n=1.22）",
            AskSideChatPrompt: "请通俗解释「LC4 1.50倍静载试验（组合C）」为什么不会把检查车压坏，国标许用应力是怎么放宽的？"),
        new(
            Key: "LC5",
            MatchTokens: ["LC5", "L'/400", "L'/250"],
            DisplayTitle: "LC5 · 纯站人活载新增下垂校核",
            PlainSummary: "扣掉空车挂上去原本就有的自重微弯，单看站上 1600 kg 作业人员后悬臂端新往下沉了多少毫米，直接关系到桥底作业人员的脚下踏实感。",
            StandardReference: "JT/T 1430—2022 表 3 悬臂端纯活载静挠度限值（钢结构 ≤ L'/400=18.38 mm；铝合金 ≤ L'/250=29.40 mm）",
            AskSideChatPrompt: "请解释「LC5 纯活载挠度」与总挠度有什么区别？为什么钢结构和铝合金的限值不一样？"),
        new(
            Key: "LC6",
            MatchTokens: ["LC6"],
            DisplayTitle: "LC6 · 空车纯自重基准状态",
            PlainSummary: "车上没人没工具、只靠自身重量挂在桥梁轨道上的基准状态。系统用「LC6 空车 ⇄ LC1 满载」一空一满反复循环，来计算焊缝的抗疲劳寿命。",
            StandardReference: "GB/T 3811—2008 第 5.8 节变幅循环应力谷值基准工况",
            AskSideChatPrompt: "为什么算疲劳寿命时要用「LC6 空载 ⇄ LC1 满载」配对循环？请通俗解释。"),
        new(
            Key: "K3",
            MatchTokens: ["K3"],
            DisplayTitle: "K3 · 特质打磨焊缝等级（S.Q 级）",
            PlainSummary: "焊工焊完方管节点后，把焊缝边缘打磨得圆滑过渡并做探伤检查，消除微小裂纹源，抗疲劳能力比普通焊缝高约 67%。",
            StandardReference: "GB/T 3811—2008 附录 O 焊缝疲劳质量等级 K3（S.Q 特质级，E4 下 [σ_-1]=103.7 MPa）",
            AskSideChatPrompt: "请通俗对比焊缝疲劳等级里的「K3 打磨焊缝」和「K4 普通焊缝」，车间施工时具体要多做哪几步？"),
        new(
            Key: "K4",
            MatchTokens: ["K4"],
            DisplayTitle: "K4 · 普通质量角焊缝等级（O.Q 级）",
            PlainSummary: "常规车间手工焊接、不做焊趾圆滑打磨的普通角焊缝。在交变载荷下焊缝根部更容易应力集中，因此国标给它的许用疲劳限值更严格。",
            StandardReference: "GB/T 3811—2008 附录 O 空心方管节点普通角焊缝 K4（O.Q 级，E4 下 [σ_-1]=62.2 MPa）",
            AskSideChatPrompt: "如果某处腹杆按「K4 普通焊缝」安全系数偏低，不改管材厚度只升级焊接工艺能解决吗？"),
        new(
            Key: "STRESS_RATIO_R",
            MatchTokens: ["应力比 r", "应力比"],
            DisplayTitle: "循环应力比 r = σmin / σmax",
            PlainSummary: "衡量杆件在「空车↔满载」之间受力波动的剧烈程度：r 接近 1 说明受力几乎不变；r < 0（负数）说明杆件在受拉和受压之间来回反转，最考验焊缝。",
            StandardReference: "GB/T 3811—2008 表 31 拉/压循环许用疲劳应力公式（区分 r≤0 拉压交变与 r>0 脉动受拉）",
            AskSideChatPrompt: "疲劳表里的「应力比 r」出现负数（r<0）代表什么物理现象？对焊缝寿命有什么影响？"),
        new(
            Key: "PSTRES",
            MatchTokens: ["PSTRES,ON", "PSTRES", "预应力模态"],
            DisplayTitle: "满载预应力模态分析（PSTRES,ON）",
            PlainSummary: "就像吉他弦拉紧后音调会变一样，检查车挂满负载后弦杆受拉受压会改变整车固有晃动频率。开启预应力模态才能算出真实干活时的摇晃频率。",
            StandardReference: "ANSYS 静力刚化矩阵耦合 Block Lanczos 前 12 阶特征值模态求解",
            AskSideChatPrompt: "请用通俗例子解释什么是「满载预应力模态（PSTRES,ON）」，为什么要看一阶基频会不会和风振共振？"),
        new(
            Key: "HAZ",
            MatchTokens: ["HAZ", "热影响区"],
            DisplayTitle: "焊接热影响区（HAZ）强度折减",
            PlainSummary: "6061-T6 铝合金原本经过热处理很结实，但一经高温焊接，焊缝旁边的金属受热变软，强度会打约 6 折，设计时必须按变软后的真实强度留足安全余量。",
            StandardReference: "GB 50429—2007《铝合金结构设计规范》焊态热影响区强度折减系数",
            AskSideChatPrompt: "为什么 6061-T6 铝合金焊接后会有「HAZ 热影响区软化」？工程上怎么避免焊缝处断掉？"),
        new(
            Key: "GALVANIC",
            MatchTokens: ["电偶腐蚀", "防电偶"],
            DisplayTitle: "异种金属接触电偶腐蚀防护",
            PlainSummary: "铝板和钢梁如果直接贴在一起淋雨受潮，会像微电池一样加速铝材烂穿；所以钢铝接触面必须垫绝缘垫片并用不锈钢螺栓连接，且严禁钢铝直接对焊。",
            StandardReference: "JT/T 1430—2022 第 5.3.1 节异种金属防电偶腐蚀绝缘隔离与禁焊工艺",
            AskSideChatPrompt: "钢桁架配铝走道板时，「防电偶腐蚀」在车间装配和图纸技术要求上具体怎么做？"),
        new(
            Key: "RED_TUBE",
            MatchTokens: ["红管补偿", "联动红管"],
            DisplayTitle: "横向连接红管自动防穿模联动",
            PlainSummary: "把左右主梁方管加宽（比如从 70 改到 80 mm）时，夹在两片桁架中间的横向连杆如果长度不变就会撞车穿模；系统会自动把横管同步缩减对应毫米数保持总宽不变。",
            StandardReference: "本车 SolidWorks 714 实例总装零干涉几何运动学闭环（L_红管 = 1280 + 70 - B_弦杆）",
            AskSideChatPrompt: "请通俗解释主桁架弦杆加宽时，「横向红管补偿联动」是怎么保证 3D 模型零穿模干涉的？"),
        new(
            Key: "EFF_MASS",
            MatchTokens: ["有效质量参与比"],
            DisplayTitle: "模态累积有效质量参与比",
            PlainSummary: "衡量算出来的这前 12 种摇晃姿态，一共代表了全车百分之多少的真实振动能量；比例越高，说明主要的晃动方式都已经抓全了，没有漏掉危险振型。",
            StandardReference: "结构动力学模态完备性判据（常规低频风振校核提取前 12 阶主弯扭振型）",
            AskSideChatPrompt: "模态分析报告里的「累积有效质量参与比」是什么意思？多少算够用？"),
        new(
            Key: "BC3",
            MatchTokens: ["BC3"],
            DisplayTitle: "BC3 · 左固定铰支 + 右滚动铰支真实轨道约束",
            PlainSummary: "真实还原检查车挂在桥底双轨上的物理支承：左侧轨道卡死防横移、右侧滚轮允许微量水平伸缩并释放面内转动，避免虚假拱效应夸大刚度。",
            StandardReference: "本车 ANSYS 18.0 基准标定边界条件（4 吊点释放 ROTZ 转动自由度）",
            AskSideChatPrompt: "为什么本车有限元仿真要采用「BC3 左固定铰+右滚动铰」边界条件，如果四个支座全锁死会有什么误差？")
    ];

    private static readonly Regex GlossaryTokenRegex = BuildGlossaryRegex();

    private static Regex BuildGlossaryRegex()
    {
        var allTokens = GlossaryEntries
            .SelectMany(e => e.MatchTokens.Select(t => (Token: t, Entry: e)))
            .OrderByDescending(x => x.Token.Length)
            .Select(x => Regex.Escape(x.Token))
            .Distinct(StringComparer.Ordinal)
            .ToArray();

        // Match standalone ASCII tokens (like LC1, K3, BC3, HAZ) without cutting inside longer words, while allowing Chinese tokens naturally.
        var pattern = $@"(?<![A-Za-z0-9_])({string.Join("|", allTokens)})(?![A-Za-z0-9_])";
        return new Regex(pattern, RegexOptions.Compiled | RegexOptions.CultureInvariant);
    }

    public static IReadOnlyList<GlossaryTermEntry> AllEntries => GlossaryEntries;

    public static Regex TokenMatcher => GlossaryTokenRegex;

    public static GlossaryTermEntry? TryLookup(string matchedToken)
    {
        if (string.IsNullOrWhiteSpace(matchedToken))
        {
            return null;
        }

        return GlossaryEntries.FirstOrDefault(e =>
            e.MatchTokens.Any(t => string.Equals(t, matchedToken, StringComparison.OrdinalIgnoreCase)));
    }

    /// <summary>
    /// Translates beginner colloquial scene/duty descriptions into rigorous GB/T 3811 corrosion levels and E1..E8 fatigue work classes.
    /// Carefully avoids false-positives on wind-only phrases (e.g. "沿海大风") unless marine/salt-spray/corrosion environment is described.
    /// </summary>
    public static ColloquialScenarioInference InferScenarioOverrides(string? userInput)
    {
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return new ColloquialScenarioInference(false, null, null, string.Empty);
        }

        var text = userInput.Trim();
        CorrosionEnvironmentLevel? inferredCorr = null;
        string? corrReason = null;

        if (!text.Contains("强腐蚀", StringComparison.Ordinal) &&
            !text.Contains("中腐蚀", StringComparison.Ordinal) &&
            !text.Contains("轻腐蚀", StringComparison.Ordinal))
        {
            if (text.Contains("跨海", StringComparison.Ordinal) ||
                text.Contains("海边", StringComparison.Ordinal) ||
                text.Contains("盐雾", StringComparison.Ordinal) ||
                text.Contains("海洋", StringComparison.Ordinal) ||
                text.Contains("海岛", StringComparison.Ordinal) ||
                text.Contains("化工区", StringComparison.Ordinal) ||
                text.Contains("酸雨", StringComparison.Ordinal) ||
                text.Contains("高盐", StringComparison.Ordinal))
            {
                inferredCorr = CorrosionEnvironmentLevel.Severe;
                corrReason = "识别到「跨海/海边高盐雾或化工腐蚀」口语场景 ➔ 自动启用 **强腐蚀防锈红线**（`GB/T 3811 表34` 钢闭口管壁厚 ≥ **6.0 mm**）";
            }
            else if (text.Contains("内陆干燥", StringComparison.Ordinal) ||
                     text.Contains("少雨干燥", StringComparison.Ordinal) ||
                     text.Contains("干旱少雨", StringComparison.Ordinal))
            {
                inferredCorr = CorrosionEnvironmentLevel.Mild;
                corrReason = "识别到「内陆干燥少雨」场景 ➔ 自动映射为 **轻腐蚀环境边界**";
            }
        }

        string? inferredWorkClass = null;
        string? workReason = null;
        var hasExplicitEClass = Regex.IsMatch(text, @"\bE[1-8]\b", RegexOptions.IgnoreCase);
        if (!hasExplicitEClass)
        {
            if (text.Contains("全天候", StringComparison.Ordinal) ||
                text.Contains("24小时", StringComparison.Ordinal) ||
                text.Contains("三班倒", StringComparison.Ordinal) ||
                text.Contains("极高频", StringComparison.Ordinal))
            {
                inferredWorkClass = "E7";
                workReason = "识别到「全天候/多班极高频作业」描述 ➔ 焊缝疲劳校核自动上调至 **`E7` 重载高频利用等级**";
            }
            else if (text.Contains("天天", StringComparison.Ordinal) ||
                     text.Contains("连轴转", StringComparison.Ordinal) ||
                     text.Contains("高强度使用", StringComparison.Ordinal) ||
                     text.Contains("高频", StringComparison.Ordinal) ||
                     text.Contains("每天多班", StringComparison.Ordinal) ||
                     text.Contains("满负荷频繁", StringComparison.Ordinal) ||
                     text.Contains("繁忙桥群", StringComparison.Ordinal))
            {
                inferredWorkClass = "E6";
                workReason = "识别到「天天高强度/高频频繁作业」描述 ➔ 焊缝疲劳校核自动上调至 **`E6` 繁忙利用等级**（高于常规默认 `E4`）";
            }
            else if (text.Contains("偶尔用", StringComparison.Ordinal) ||
                     text.Contains("半年一次", StringComparison.Ordinal) ||
                     text.Contains("一年一两次", StringComparison.Ordinal) ||
                     text.Contains("低频巡检", StringComparison.Ordinal))
            {
                inferredWorkClass = "E3";
                workReason = "识别到「低频定期巡检」描述 ➔ 焊缝疲劳校核映射至 **`E3` 轻度利用等级**";
            }
        }

        var reasons = new List<string>();
        if (!string.IsNullOrWhiteSpace(corrReason)) reasons.Add(corrReason);
        if (!string.IsNullOrWhiteSpace(workReason)) reasons.Add(workReason);

        if (reasons.Count == 0)
        {
            return new ColloquialScenarioInference(false, null, null, string.Empty);
        }

        var banner = $"🧭 **工况场景智能转译**：{string.Join("；", reasons)}。";
        return new ColloquialScenarioInference(true, inferredCorr, inferredWorkClass, banner);
    }
}
