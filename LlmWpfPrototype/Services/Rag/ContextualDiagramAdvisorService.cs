using System.IO;
using LlmWpfPrototype.Services.Chat;

namespace LlmWpfPrototype.Services.Rag;

/// <summary>
/// Context-aware engineering diagram advisor for ChatGPT / LLM design replies.
/// Strictly selects at most 1-2 verified KnowledgeBase PNG figures when the user's question
/// and the AI's engineering explanation strongly match specific vehicle/standard topics,
/// and stays completely silent (0 figures) for greetings, status messages, cancellations, or errors.
/// </summary>
public static class ContextualDiagramAdvisorService
{
    private sealed record FigureMatchRule(
        string RelativeAssetPath,
        string Title,
        string StandardLabel,
        (string Token, int Weight)[] DirectSignals,
        (string Primary, string Secondary, int Weight)[] PairSignals);

    private static readonly FigureMatchRule[] Rules =
    [
        new(
            RelativeAssetPath: "JC_GD_NG/assets/fig_jc_gd_ng_chord_linkage.png",
            Title: "本车 JC-GD-NG 主桁架弦杆截面与横向红管补偿联动断面图",
            StandardLabel: "本车 JC-GD-NG",
            DirectSignals:
            [
                ("红管", 5),
                ("横向补偿", 5),
                ("横向联动", 5),
                ("联动断面", 5),
                ("水平通道净宽", 5),
                ("通道净宽", 4),
                ("弦杆改宽", 5),
                ("上弦杆加宽", 5),
                ("1270", 3),
                ("1280", 3)
            ],
            PairSignals:
            [
                ("上弦杆", "净宽", 5),
                ("上弦杆", "宽度", 4),
                ("上弦杆", "改宽", 5),
                ("下弦杆", "净宽", 4),
                ("通道", "干涉", 4)
            ]),
        new(
            RelativeAssetPath: "JT_T_1430_2022/assets/fig_jc_gd_ng_deflection_and_test.png",
            Title: "本车 JC4.2.0 总体构型、7.348 m 悬臂静挠度与静动载试验示意图",
            StandardLabel: "JT/T 1430—2022",
            DirectSignals:
            [
                ("悬臂静挠度", 5),
                ("悬臂挠度", 5),
                ("L'/400", 5),
                ("L'/250", 5),
                ("1.25倍", 4),
                ("1.25×", 4),
                ("1.5倍", 4),
                ("1.5×", 4),
                ("动载试验", 5),
                ("静载试验", 5),
                ("挠度限值", 4),
                ("整车挠度", 5)
            ],
            PairSignals:
            [
                ("悬臂", "挠度", 5),
                ("7.348", "挠度", 4),
                ("7.35", "挠度", 4),
                ("提刚", "抗风", 4),
                ("6级风", "悬臂", 4),
                ("抗风", "刚度", 4),
                ("18.37", "挠度", 4),
                ("18.4", "挠度", 4),
                ("29.39", "挠度", 4),
                ("29.4", "挠度", 4)
            ]),
        new(
            RelativeAssetPath: "GB_50017_2017/assets/fig_3_5_1_box_width_thickness.png",
            Title: "箱形/方矩管截面宽厚比与局部稳定控制示意",
            StandardLabel: "GB 50017—2017",
            DirectSignals:
            [
                ("宽厚比", 5),
                ("局部稳定", 5),
                ("局部失稳", 5),
                ("40εk", 5),
                ("b0/t", 5),
                ("b₀/t", 5),
                ("板件屈曲", 5),
                ("S1级", 4),
                ("S2级", 4),
                ("S3级", 4)
            ],
            PairSignals:
            [
                ("壁厚", "屈曲", 4),
                ("减薄", "局部", 4)
            ]),
        new(
            RelativeAssetPath: "GB_50017_2017/assets/fig_7_4_truss_effective_length.png",
            Title: "桁架杆件平面内/平面外计算长度与容许长细比示意",
            StandardLabel: "GB 50017—2017",
            DirectSignals:
            [
                ("长细比", 5),
                ("计算长度", 5),
                ("压杆稳定", 5),
                ("平面外失稳", 5),
                ("λ≤150", 5),
                ("λ ≤ 150", 5)
            ],
            PairSignals:
            [
                ("受压", "长细比", 5),
                ("下弦杆", "失稳", 4),
                ("腹杆", "失稳", 4)
            ]),
        new(
            RelativeAssetPath: "GB_50017_2017/assets/fig_13_1_rhs_tube_joint_params.png",
            Title: "矩形钢管相贯节点几何参数范围示意",
            StandardLabel: "GB 50017—2017",
            DirectSignals:
            [
                ("相贯节点", 5),
                ("支管与主管", 5),
                ("13.1.2", 5),
                ("间隙节点", 4),
                ("搭接节点", 4)
            ],
            PairSignals:
            [
                ("矩形管", "节点", 4),
                ("方管", "节点参数", 5)
            ]),
        new(
            RelativeAssetPath: "GB_T_3811_2008/assets/fig_9_3_4_guardrail_load.png",
            Title: "作业平台安全防护栏杆高度、踢脚板与水平载荷规定示意",
            StandardLabel: "GB/T 3811—2008",
            DirectSignals:
            [
                ("9.3.4", 5),
                ("栏杆高度", 5),
                ("护栏高度", 5),
                ("护栏示意图", 5),
                ("护栏规范", 5),
                ("踢脚板", 5),
                ("护栏载荷", 5),
                ("护栏水平力", 5)
            ],
            PairSignals:
            [
                ("防护栏杆", "载荷", 5),
                ("防护栏杆", "高度", 5),
                ("护栏", "规范", 4),
                ("护栏", "校核", 4),
                ("护栏", "水平", 5)
            ]),
        new(
            RelativeAssetPath: "GB_T_3811_2008/assets/fig_appendix_o_fatigue_k_grades.png",
            Title: "起重机结构焊接细节 K3/K4 疲劳应力幅曲线示意",
            StandardLabel: "GB/T 3811—2008",
            DirectSignals:
            [
                ("应力幅", 5),
                ("疲劳寿命", 5),
                ("疲劳强度", 5),
                ("疲劳校核", 5),
                ("附录O", 5),
                ("K3", 4),
                ("K4", 4),
                ("S-N", 4)
            ],
            PairSignals:
            [
                ("疲劳", "焊接", 5),
                ("疲劳", "安全系数", 5),
                ("疲劳", "E4", 5),
                ("疲劳", "循环", 4)
            ]),
        new(
            RelativeAssetPath: "GB_T_3811_2008/assets/fig_6_3_4_wheel_rail_contact.png",
            Title: "轨道走行轮轨接触与顶部轨道门架受力示意",
            StandardLabel: "GB/T 3811—2008",
            DirectSignals:
            [
                ("轮轨", 5),
                ("轮压", 5),
                ("轨道接触", 5),
                ("走行轮", 5),
                ("防脱轨", 4),
                ("6.3.4", 5)
            ],
            PairSignals:
            [
                ("门架", "轨道", 4),
                ("门架", "接触应力", 5),
                ("门架", "H150", 4)
            ]),
        new(
            RelativeAssetPath: "GB_T_1591_2018/assets/fig_q355_impact_and_cev.png",
            Title: "Q355 各质量等级（B/C/D/E）低温冲击韧性与碳当量对比图",
            StandardLabel: "GB/T 1591—2018",
            DirectSignals:
            [
                ("Q355D", 5),
                ("Q355E", 5),
                ("Q355C", 4),
                ("低温冲击", 5),
                ("冲击韧性", 5),
                ("冲击功", 5),
                ("碳当量", 5),
                ("CEV", 5),
                ("冷脆", 5),
                ("-20℃", 5),
                ("-40℃", 5),
                ("严寒", 4)
            ],
            PairSignals:
            [
                ("低温", "Q355", 5),
                ("高寒", "选材", 5),
                ("东北", "Q355", 5)
            ]),
        new(
            RelativeAssetPath: "GB_T_6728_2025/assets/fig_rhs_section_and_tolerances.png",
            Title: "冷弯空心方矩管截面圆角与尺寸公差示意",
            StandardLabel: "GB/T 6728—2025",
            DirectSignals:
            [
                ("6728", 5),
                ("冷弯方矩管", 5),
                ("方矩管公差", 5),
                ("外圆角", 5),
                ("倒角半径", 4),
                ("壁厚公差", 4)
            ],
            PairSignals:
            [
                ("方矩管", "圆角", 5),
                ("冷弯", "公差", 5)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_3_6_1_rhs_joint_zones.png",
            Title: "矩形钢管相贯节点焊缝分区（冠点/鞍点）示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("焊缝分区", 5),
                ("冠点", 5),
                ("鞍点", 5),
                ("5.3.6", 5),
                ("管节点焊缝", 5)
            ],
            PairSignals:
            [
                ("方管", "相贯焊", 5),
                ("矩形管", "焊缝", 4)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_2_1_tube_joint_types.png",
            Title: "钢管结构常用焊接节点型式（T/Y/K/X 型）示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("焊接节点型式", 5),
                ("T型节点", 5),
                ("Y型节点", 5),
                ("K型节点", 5),
                ("5.2.1", 5)
            ],
            PairSignals:
            [
                ("桁架", "焊接节点", 5),
                ("腹杆", "相贯焊", 4)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_3_1_full_pen_throat.png",
            Title: "全熔透对接焊缝有效喉厚与熔深要求示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("全熔透", 5),
                ("有效喉厚", 5),
                ("对接焊缝", 4),
                ("5.3.1", 5)
            ],
            PairSignals:
            [
                ("全焊透", "对接", 5),
                ("对接", "坡口", 4)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_3_2_partial_pen_grooves.png",
            Title: "部分熔透坡口焊缝型式与有效厚度示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("部分熔透", 5),
                ("部分焊透", 5),
                ("5.3.2", 5)
            ],
            PairSignals:
            [
                ("坡口", "部分", 4),
                ("坡口", "有效厚度", 5)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_3_4_skew_fillet_weld.png",
            Title: "斜角角焊缝有效喉厚与二面角折减示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("斜角角焊缝", 5),
                ("斜交焊缝", 5),
                ("二面角", 5),
                ("5.3.4", 5)
            ],
            PairSignals:
            [
                ("腹杆", "斜角焊", 5),
                ("斜交", "喉厚", 5)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_3_6_3_tube_full_pen_grooves.png",
            Title: "管节点全熔透坡口加工与衬垫细节示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("管节点坡口", 5),
                ("5.3.6.3", 5),
                ("坡口衬垫", 5)
            ],
            PairSignals:
            [
                ("单面焊", "坡口", 4),
                ("相贯", "坡口", 5)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_3_6_5_rhs_fillet_details.png",
            Title: "矩形钢管相贯角焊缝细节构造示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("方管角焊缝", 5),
                ("焊脚尺寸", 4),
                ("5.3.6.5", 5)
            ],
            PairSignals:
            [
                ("角焊缝", "方管", 5),
                ("角焊缝", "矩形管", 5),
                ("角焊缝", "桁架", 4)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_4_3_lap_and_max_fillet.png",
            Title: "搭接接头长度与最大焊脚尺寸限值示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("搭接接头", 5),
                ("最大焊脚", 5),
                ("搭接长度", 5),
                ("5.4.3", 5)
            ],
            PairSignals:
            [
                ("搭接", "焊脚", 5)
            ]),
        new(
            RelativeAssetPath: "GB_50661_2011/assets/fig_5_4_4_thickness_transition.png",
            Title: "不等厚对接板件坡度过渡构造要求示意",
            StandardLabel: "GB 50661—2011",
            DirectSignals:
            [
                ("不等厚", 5),
                ("变厚度过渡", 5),
                ("坡度过渡", 5),
                ("1:2.5", 5),
                ("5.4.4", 5)
            ],
            PairSignals:
            [
                ("法兰", "不等厚", 5),
                ("厚板", "过渡坡度", 5)
            ])
    ];

    private static readonly string[] SilentPrefixOrStatusMarkers =
    [
        "已取消等待",
        "已手动停止生成",
        "调用失败",
        "解析失败",
        "操作未完成",
        "模型修改失败",
        "实算复核未完成",
        "已切换材质",
        "已更新整车分部位材料配置",
        "已打开当前项目工作模型",
        "已同步全车",
        "已完成 SolidWorks 三维零件材质回写",
        "已生成项目",
        "已定型发布",
        "已重置",
        "已导出"
    ];

    private static readonly string[] GreetingOnlyInputs =
    [
        "你好", "您好", "早上好", "下午好", "晚上好", "嗨", "hi", "hello", "在吗", "测试", "谢谢", "好的", "明白了", "知道了", "ok"
    ];

    private static readonly string[] CapabilityInquiryMarkers =
    [
        "还可以做什么",
        "还能做什么",
        "你能做什么",
        "你可以做什么",
        "能做什么",
        "可以做什么",
        "有什么功能",
        "有哪些功能",
        "都能干什么",
        "还能干什么",
        "还能干嘛",
        "能干嘛",
        "解释当前能力",
        "介绍你的功能",
        "介绍一下功能",
        "系统能力",
        "你是谁",
        "怎么用"
    ];

    private static bool IsCapabilityOrGreetingOnlyInput(string trimmedUser)
    {
        if (string.IsNullOrWhiteSpace(trimmedUser) ||
            ChatTurnRouter.ClassifyContext(trimmedUser) is ChatContextTier.MetaQuestion or ChatContextTier.WebSearch ||
            System.Text.RegularExpressions.Regex.IsMatch(trimmedUser,
                @"联网|离线|断网|新闻|可以操作吗|什么模型|模型版本|底层模型|API\s*模型",
                System.Text.RegularExpressions.RegexOptions.IgnoreCase))
            return true;

        var greeting = trimmedUser.TrimEnd('。', '！', '!', '？', '?', '~', '～', '呀', '啊').TrimEnd();
        if (GreetingOnlyInputs.Any(g => string.Equals(greeting, g, StringComparison.OrdinalIgnoreCase)))
        {
            return true;
        }

        // Stay silent on pure meta/capability inquiries (e.g., "还可以做什么？") unless the user explicitly mentions a figure/standard.
        var asksDiagramOrStandard =
            trimmedUser.Contains("图", StringComparison.Ordinal) ||
            trimmedUser.Contains("示意", StringComparison.Ordinal) ||
            trimmedUser.Contains("断面", StringComparison.Ordinal) ||
            trimmedUser.Contains("GB", StringComparison.OrdinalIgnoreCase) ||
            trimmedUser.Contains("JT", StringComparison.OrdinalIgnoreCase);

        return !asksDiagramOrStandard &&
               trimmedUser.Length <= 24 &&
               CapabilityInquiryMarkers.Any(m => trimmedUser.Contains(m, StringComparison.OrdinalIgnoreCase));
    }

    public static bool IsExplicitGalleryRequest(string? userInput)
    {
        if (string.IsNullOrWhiteSpace(userInput))
        {
            return false;
        }

        var trimmed = userInput.Trim();
        return trimmed.Contains("规范图库", StringComparison.OrdinalIgnoreCase) ||
               trimmed.Contains("查看全部规范图", StringComparison.OrdinalIgnoreCase) ||
               trimmed.Contains("打开图库", StringComparison.OrdinalIgnoreCase) ||
               trimmed.Contains("内置规范图", StringComparison.OrdinalIgnoreCase);
    }

    public static IReadOnlyList<LocalKnowledgeFigureItem> SelectRelevantFigures(
        string? userInput,
        string? assistantReply,
        int maxFigures = 2,
        KnowledgeBaseLoader? loader = null)
    {
        if (maxFigures <= 0 || string.IsNullOrWhiteSpace(assistantReply))
        {
            return [];
        }

        var trimmedReply = assistantReply.Trim();
        var trimmedUser = (userInput ?? string.Empty).Trim();

        // Stay completely silent for errors, cancellations, short status replies, and simple greetings.
        if (SilentPrefixOrStatusMarkers.Any(marker => trimmedReply.Contains(marker, StringComparison.Ordinal)))
        {
            return [];
        }

        if (IsCapabilityOrGreetingOnlyInput(trimmedUser))
        {
            return [];
        }

        // Require substantive technical reply unless user explicitly asked for a diagram/figure.
        var userExplicitlyAsksDiagram =
            trimmedUser.Contains("图", StringComparison.Ordinal) ||
            trimmedUser.Contains("示意", StringComparison.Ordinal) ||
            trimmedUser.Contains("断面", StringComparison.Ordinal);

        if (!userExplicitlyAsksDiagram && trimmedReply.Length < 45)
        {
            return [];
        }

        var kbRoot = (loader ?? new KnowledgeBaseLoader()).ResolveKnowledgeBaseRootPath();
        if (string.IsNullOrWhiteSpace(kbRoot) || !Directory.Exists(kbRoot))
        {
            return [];
        }

        var scored = new List<(FigureMatchRule Rule, int Score)>();

        foreach (var rule in Rules)
        {
            // A reply can strengthen a topic raised by the user, never introduce one.
            if (!HasUserTopic(rule, trimmedUser)) continue;
            var score = ComputeRuleScore(rule, trimmedUser, trimmedReply);
            if (score < 5)
            {
                continue;
            }

            var fullPath = Path.Combine(kbRoot, rule.RelativeAssetPath.Replace('/', Path.DirectorySeparatorChar));
            if (!File.Exists(fullPath))
            {
                continue;
            }

            scored.Add((rule, score));
        }

        if (scored.Count == 0)
        {
            return [];
        }

        return scored
            .OrderByDescending(x => x.Score)
            .Take(maxFigures)
            .Select(x => new LocalKnowledgeFigureItem(
                Title: x.Rule.Title,
                RelativeAssetPath: x.Rule.RelativeAssetPath,
                StandardLabel: x.Rule.StandardLabel,
                EvidenceId: "CTX"))
            .ToList();
    }

    private static bool HasUserTopic(FigureMatchRule rule, string user)
    {
        bool Mentions(string token) => user.Contains(token, StringComparison.OrdinalIgnoreCase);
        // Generic qualifiers shared by unrelated subjects are not structural topics.
        bool Topic(string token) => token is not ("规范" or "校核" or "高度" or "水平" or "载荷" or
            "局部" or "部分" or "宽度" or "刚度" or "安全系数" or "循环" or "选材" or "干涉") && Mentions(token);
        return rule.DirectSignals.Any(s => Mentions(s.Token)) ||
               rule.PairSignals.Any(s => Topic(s.Primary) || Topic(s.Secondary));
    }

    private static int ComputeRuleScore(FigureMatchRule rule, string userInput, string assistantReply)
    {
        var score = 0;

        foreach (var (token, weight) in rule.DirectSignals)
        {
            var inUser = !string.IsNullOrWhiteSpace(userInput) &&
                         userInput.Contains(token, StringComparison.OrdinalIgnoreCase);
            var inReply = assistantReply.Contains(token, StringComparison.OrdinalIgnoreCase);

            if (inUser && inReply)
            {
                score += weight + 3;
            }
            else if (inUser)
            {
                score += weight + 1;
            }
            else if (inReply)
            {
                score += weight;
            }
        }

        var combined = string.IsNullOrWhiteSpace(userInput)
            ? assistantReply
            : $"{userInput}\n{assistantReply}";

        foreach (var (primary, secondary, weight) in rule.PairSignals)
        {
            if (combined.Contains(primary, StringComparison.OrdinalIgnoreCase) &&
                combined.Contains(secondary, StringComparison.OrdinalIgnoreCase))
            {
                score += weight;
            }
        }

        return score;
    }
}
