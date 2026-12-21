using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Chat;

/// <summary>
/// Pure routing & safety classification helpers separating:
/// - Engineering normative/calculation RAG questions
/// - Software/app capability & status questions (handled by unified main LLM with runtime context)
/// - Explicit commands & polite read-only/execution requests
/// </summary>
public static class ChatTurnRouter
{
    private static readonly string[] StrongNormativeTerms =
    [
        "斜梯", "踏步", "踏板", "扶手", "倾角", "4053", "制图", "图幅", "剖视图", "尺寸链",
        "规范", "标准", "校核", "许用", "应力", "安全系数", "强度", "刚度", "挠度",
        "疲劳", "主梁", "屈服", "稳定性", "倾覆", "风载", "抗风", "载荷组合", "荷载组合",
        "工作级别", "金属结构", "符合要求", "合不合规", "合规", "计算书", "连接校核", "工况",
        "宽厚比", "长细比", "焊缝", "焊脚", "护栏", "踢脚板", "残余变形", "防腐蚀", "防脆断",
        "方管节点", "钢管节点", "相贯节点", "法兰连接",
        "轮压", "车轮", "打滑", "黏着系数", "静载试验", "动载试验", "最小壁厚", "最小厚度",
        "脆性破坏", "质量组别", "冲击功", "预拱", "预翘", "限界", "净距", "腐蚀等级", "疲劳等级",
        "冷弯型钢", "冷弯空心", "方矩管", "外圆弧半径", "圆角半径", "壁厚偏差", "壁厚允许偏差",
        "扭转度", "锯切斜度", "惯性矩", "截面模数", "回转半径", "惯性半径", "理论重量",
        "Q355", "Q390", "Q420", "抗拉强度", "断后伸长率", "碳当量", "CEV", "交货状态", "夏比冲击", "热浸镀锌", "镀锌层",
        "焊缝质量等级", "一级焊缝", "二级焊缝", "三级焊缝", "坡口", "全焊透", "部分焊透", "计算厚度",
        "斜角角焊缝", "两面角", "搭接长度", "不等厚对接", "焊缝外观", "外观质量", "咬边", "未焊满", "超声波检测", "焊接检验",
        "规范图", "附图", "插图", "示意图", "构造图", "节点图", "断面图", "详图", "图集",
        "钢结构焊接规范", "起重机设计规范", "钢结构设计标准", "低合金高强度结构钢",
        "铝合金结构设计规范", "GB 50429", "50429", "热影响区", "HAZ",
        "折减系数", "电偶腐蚀", "压杆稳定", "整体屈曲", "L'/250", "3.5 kN", "3.5kN"
    ];

    private static readonly string[] ExplicitNormativeLookupTerms =
    [
        "规范", "标准", "条文", "条款", "依据", "符合要求", "合不合规", "合规", "计算书"
    ];

    private static readonly string[] ModelMemberMentionTerms =
    [
        "上弦杆", "下弦杆", "下桁架", "弦杆", "本车", "这台车", "我这个模型", "当前模型", "这个模型"
    ];

    private static readonly string[] DesignEvaluationTerms =
    [
        "怎么样", "行不行", "合适吗", "合理吗", "可以吗", "能不能", "怎么改", "如何改",
        "怎么优化", "如何优化", "取值范围", "能改到", "减重", "轻量化", "加强", "建议"
    ];

    private static readonly Regex CandidateSectionMentionRegex = new(
        @"\d{2,3}(?:\.\d+)?\s*[xX×*]\s*\d{2,3}(?:\.\d+)?(?:\s*[xX×*]\s*\d{1,2}(?:\.\d+)?)?",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private static readonly string[] SoftwareOrAppTopicTerms =
    [
        "apdl", "ansys", "solidworks", "仿真软件", "仿真程序", "分析软件", "求解器",
        "启动器", "这个软件", "这软件", "程序", "这里面", "可编辑参数", "打开模型",
        "当前模型", "初始模型", "工作模型", "脚本", "代码", "怎么用", "轻量化基线"
    ];

    private static readonly Regex StandardCodeRegex = new(
        @"(?:GB|JT|JTG|JB|NB|YB)\s*[/／]?\s*T?\s*[A-Z]?\d|\d\s*(MPa|kN)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant | RegexOptions.Compiled);

    private static readonly Regex CommandPrefixRegex = new(
        @"^(?:请|帮我|麻烦|我要|我想|给我)*(?:把|将|打开|加载|启动|开启|关闭|修改|改|调整|加厚|保存|查询|读取|查看|扫描|配置|重置|恢复|还原|生成|导出|执行|运行|确认|取消)",
        RegexOptions.CultureInvariant | RegexOptions.Compiled);

    public static bool HasStrongNormativeEngineeringSignal(string input)
    {
        if (string.IsNullOrWhiteSpace(input))
        {
            return false;
        }

        return StrongNormativeTerms.Any(term => input.Contains(term, StringComparison.OrdinalIgnoreCase)) ||
               StandardCodeRegex.IsMatch(input);
    }

    public static bool IsSoftwareOrAppTopic(string input)
    {
        if (string.IsNullOrWhiteSpace(input))
        {
            return false;
        }

        return SoftwareOrAppTopicTerms.Any(term => input.Contains(term, StringComparison.OrdinalIgnoreCase));
    }

    public static bool ShouldRouteToKnowledgeChat(
        string input,
        string normalizedInput,
        bool isNegativeOrCancel,
        bool isLiveParameterQuery,
        bool isManualTrussMappingIntent,
        bool isAppCapabilityOrStatusQuestion,
        bool isExplicitModificationCommand,
        bool isApdlLaunchCandidate,
        IReadOnlyList<ConversationMessage> knowledgeHistory,
        string? previousRetrievalTopic)
    {
        if (string.IsNullOrWhiteSpace(input) ||
            isNegativeOrCancel ||
            isLiveParameterQuery ||
            isManualTrussMappingIntent ||
            isAppCapabilityOrStatusQuestion ||
            isExplicitModificationCommand ||
            isApdlLaunchCandidate ||
            IsProjectParameterOrDesignConsultation(input, normalizedInput) ||
            IsModelAnchoredDesignEvaluation(input, normalizedInput) ||
            IsDemandDrivenIntelligentDesignRequest(input, normalizedInput))
        {
            return false;
        }

        // Software/APDL/SolidWorks questions stay on the unified main LLM unless they explicitly ask a normative/design-check question.
        if (IsSoftwareOrAppTopic(input) && !HasStrongNormativeEngineeringSignal(input))
        {
            return false;
        }

        // Direct imperative execution commands should stay in the CAD/action pipeline unless they are normative questions.
        if (CommandPrefixRegex.IsMatch(normalizedInput) && !HasStrongNormativeEngineeringSignal(input))
        {
            return false;
        }

        if (HasStrongNormativeEngineeringSignal(input))
        {
            return AutomaticKnowledgeChatService.Plan(input, knowledgeHistory, previousRetrievalTopic).NeedsEvidence;
        }

        // Follow-ups only route to RAG when there is an active retrieval topic from a prior knowledge turn.
        if (!string.IsNullOrWhiteSpace(previousRetrievalTopic) && knowledgeHistory.Count > 0)
        {
            return AutomaticKnowledgeChatService.Plan(input, knowledgeHistory, previousRetrievalTopic).NeedsEvidence;
        }

        return false;
    }

    public static bool IsPoliteEditableParameterQuery(string input, string normalizedInput)
    {
        if (string.IsNullOrWhiteSpace(normalizedInput))
        {
            return false;
        }

        var mentionsEditableTarget =
            normalizedInput.Contains("可编辑参数", StringComparison.Ordinal) ||
            normalizedInput.Contains("哪些参数", StringComparison.Ordinal) ||
            normalizedInput.Contains("哪些尺寸", StringComparison.Ordinal) ||
            normalizedInput.Contains("哪些杆件", StringComparison.Ordinal) ||
            normalizedInput.Contains("哪些构件", StringComparison.Ordinal) ||
            normalizedInput.Contains("能改哪些", StringComparison.Ordinal) ||
            normalizedInput.Contains("可以改哪些", StringComparison.Ordinal) ||
            normalizedInput.Contains("能修改哪些", StringComparison.Ordinal) ||
            normalizedInput.Contains("可以修改哪些", StringComparison.Ordinal);

        if (!mentionsEditableTarget)
        {
            return false;
        }

        // Exclude normative engineering questions like "按 GB/T 3811 哪些参数需要校核"
        return !HasStrongNormativeEngineeringSignal(input);
    }

    public static bool IsCurrentStructureDimensionQuestion(string input, string normalizedInput)
    {
        if (string.IsNullOrWhiteSpace(normalizedInput) || HasStrongNormativeEngineeringSignal(input))
        {
            return false;
        }

        var mentionsSizeTerm =
            normalizedInput.Contains("尺寸", StringComparison.Ordinal) ||
            normalizedInput.Contains("截面", StringComparison.Ordinal) ||
            normalizedInput.Contains("壁厚", StringComparison.Ordinal) ||
            normalizedInput.Contains("规格", StringComparison.Ordinal) ||
            normalizedInput.Contains("多大", StringComparison.Ordinal) ||
            normalizedInput.Contains("多少", StringComparison.Ordinal);
        if (!mentionsSizeTerm)
        {
            return false;
        }

        var asksCurrentState =
            normalizedInput.Contains("现在", StringComparison.Ordinal) ||
            normalizedInput.Contains("目前", StringComparison.Ordinal) ||
            normalizedInput.Contains("当前", StringComparison.Ordinal) ||
            normalizedInput.Contains("多大", StringComparison.Ordinal) ||
            normalizedInput.Contains("是多少", StringComparison.Ordinal) ||
            normalizedInput.Contains("什么规格", StringComparison.Ordinal);

        return asksCurrentState;
    }

    public static bool IsProjectParameterOrDesignConsultation(string input, string normalizedInput)
    {
        if (string.IsNullOrWhiteSpace(normalizedInput) || HasStrongNormativeEngineeringSignal(input))
        {
            return false;
        }

        if (IsCurrentStructureDimensionQuestion(input, normalizedInput))
        {
            return true;
        }

        return normalizedInput.Contains("取值范围", StringComparison.Ordinal) ||
               normalizedInput.Contains("范围是多少", StringComparison.Ordinal) ||
               normalizedInput.Contains("什么范围", StringComparison.Ordinal) ||
               normalizedInput.Contains("上限", StringComparison.Ordinal) ||
               normalizedInput.Contains("下限", StringComparison.Ordinal) ||
               normalizedInput.Contains("最大能", StringComparison.Ordinal) ||
               normalizedInput.Contains("最小能", StringComparison.Ordinal) ||
               normalizedInput.Contains("怎么改", StringComparison.Ordinal) ||
               normalizedInput.Contains("如何改", StringComparison.Ordinal) ||
               normalizedInput.Contains("怎么样", StringComparison.Ordinal) ||
               normalizedInput.Contains("行不行", StringComparison.Ordinal) ||
               normalizedInput.Contains("合适吗", StringComparison.Ordinal) ||
               normalizedInput.Contains("合理吗", StringComparison.Ordinal);
    }

    /// <summary>
    /// Keeps model-anchored design evaluations (e.g. "把上弦杆改成 80x80x4 刚度怎么样？" or "下弦杆最小壁厚改成 3 行不行？")
    /// on the main design advisor path where live SolidWorks/project dimensions and deterministic three-standard
    /// boundary checks are both available — unless the user explicitly asks for formal standard/clause citation lookup.
    /// </summary>
    public static bool IsModelAnchoredDesignEvaluation(string input, string normalizedInput)
    {
        if (string.IsNullOrWhiteSpace(input) || string.IsNullOrWhiteSpace(normalizedInput))
        {
            return false;
        }

        if (StandardCodeRegex.IsMatch(input) ||
            ExplicitNormativeLookupTerms.Any(term => input.Contains(term, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        var referencesModelOrCandidate =
            ModelMemberMentionTerms.Any(term => input.Contains(term, StringComparison.OrdinalIgnoreCase)) ||
            CandidateSectionMentionRegex.IsMatch(input);
        if (!referencesModelOrCandidate)
        {
            return false;
        }

        return DesignEvaluationTerms.Any(term => normalizedInput.Contains(term, StringComparison.Ordinal));
    }

    /// <summary>
    /// Keeps high-level, demand-driven multi-domain structural optimization / perspective requests
    /// (e.g. "中腐蚀环境下尽量减重但刚度不能变差", "把额定载重从1.6吨提到2.4吨怎么改最划算", "悬臂太软抗风侧摆大怎么优化")
    /// on the unified design advisor path where the 5-domain deterministic planner & ANSYS calibration pack run —
    /// while strictly preserving formal standard/clause/diagram lookup routing to local RAG!
    /// </summary>
    private static readonly string[] HybridDesignSynthesisVerbs =
    [
        "设计方案", "优化方案", "减重方案", "轻量化方案", "提载方案", "抗风方案", "定制方案",
        "帮我设计", "给我设计", "设计一套", "出一套", "给一套", "推荐方案",
        "怎么优化", "如何优化", "怎么配", "如何配"
    ];

    private static readonly string[] PureNormativeLookupOnlyTerms =
    [
        "条文", "条款", "附图", "插图", "示意图", "构造图", "节点图", "断面图", "详图",
        "焊缝质量等级", "安全系数是多少", "许用应力是多少", "是否符合要求", "合不合规",
        "对比", "异同", "有哪些规定", "要求是什么", "计算书", "公式", "查一下", "查询"
    ];

    public static bool IsDemandDrivenIntelligentDesignRequest(string input, string normalizedInput)
    {
        if (string.IsNullOrWhiteSpace(input) || string.IsNullOrWhiteSpace(normalizedInput))
        {
            return false;
        }

        // Pure standard clause / diagram / compliance-check lookups MUST always route to verified local RAG.
        if (PureNormativeLookupOnlyTerms.Any(term => input.Contains(term, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        var mentionsStandardOrExplicitNorm =
            StandardCodeRegex.IsMatch(input) ||
            ExplicitNormativeLookupTerms.Any(term => input.Contains(term, StringComparison.OrdinalIgnoreCase));

        // Hybrid RAG + Design: when the user mentions a standard code (e.g. "按 JT/T 1430 和 GB/T 3811 设计一套 2.2 吨提载减重方案")
        // TOGETHER with an explicit multi-domain design/optimization synthesis goal, route to the unified intelligent design planner
        // (which injects three-standard limits + Pareto synthesis) instead of pure clause Q&A!
        if (mentionsStandardOrExplicitNorm)
        {
            var hasExplicitDesignSynthesis = HybridDesignSynthesisVerbs.Any(v => input.Contains(v, StringComparison.OrdinalIgnoreCase));
            if (!hasExplicitDesignSynthesis)
            {
                return false;
            }
        }

        var demand = LlmWpfPrototype.Services.Design.IntelligentDesignPlannerService.ParseDemand(input);
        return demand.IsDemandDrivenDesignIntent;
    }

    public static bool ShouldPreservePendingCadPlan(
        string input,
        string normalizedInput,
        bool isNegativeOrCancel,
        bool hasExplicitModificationCommand,
        bool isResetRequest)
    {
        if (isNegativeOrCancel || hasExplicitModificationCommand || isResetRequest)
        {
            return false;
        }

        // Questions, capability inquiries, APDL launcher checks, or general discussion while a CAD plan is pending
        // should NOT silently destroy the pending plan.
        if (ApdlLaunchIntentPolicy.IsCandidate(input))
        {
            return true;
        }

        if (input.Contains('？', StringComparison.Ordinal) ||
            input.Contains('?', StringComparison.Ordinal) ||
            normalizedInput.Contains("吗", StringComparison.Ordinal) ||
            normalizedInput.Contains("什么", StringComparison.Ordinal) ||
            normalizedInput.Contains("为什么", StringComparison.Ordinal) ||
            normalizedInput.Contains("怎么", StringComparison.Ordinal) ||
            normalizedInput.Contains("如何", StringComparison.Ordinal) ||
            HasStrongNormativeEngineeringSignal(input) ||
            IsSoftwareOrAppTopic(input))
        {
            return true;
        }

        return false;
    }
}
