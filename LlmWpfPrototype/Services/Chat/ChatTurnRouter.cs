using System.Text.RegularExpressions;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services.Rag;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.Services.Chat;

public enum ChatContextTier { Engineering, GeneralChat, MetaQuestion, WebSearch }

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
        "规范", "标准", "校核", "许用", "应力", "安全系数", "强度", "刚度", "挠度", "静力学", "静力", "约束",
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

    private static readonly Regex VehicleModel = new(
        @"(?:三维|3D|CAD|SolidWorks|装配|检查车|初始|工作|母型|工程|有限元|代理|PI-?GP)模型|当前模型(?:的)?(?:版本|名称|参数|尺寸|规格|状态)|模型(?:尺寸|打开|改动|参数|文件|装配|状态|截面|图纸|材质|修改|预览|回写|重置)|(?:打开|修改|查看|加载|重置|保存|导出).{0,6}模型",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex ModelIdentity = new(
        @"(?:AI|API|ChatGPT|底层|云端).{0,12}(?:模型|GPT|版本)|(?:你|助手)(?:当前|现在|是|的|用|使用|调用|接入|基于|哪个|什么|哪一款|哪款|大|语言){1,8}(?:模型|GPT|版本)|什么模型|哪个模型|哪款模型|模型(?:版本|名称|型号|ID)|(?:what|which).{0,24}(?:model|gptversion)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex LocalResources = new(
        @"(?:本地|本机)(?:知识库|规范|标准|条文|资料|文档|文件|数据库|设计记录)", RegexOptions.CultureInvariant);
    private static readonly Regex LocalOnly = new(
        @"(?:不要|不能|不用|无需|禁止|不得|不允许|不许|别|不|未|没法|没有|没)(?:再|去)?(?:联网|上网|搜网|网络|在线搜|搜|查网)|离线|断网|无网|" +
        @"(?:只|仅)(?:查|搜|用|看|允许|从)?.{0,4}(?:本地|本机)|offline|localonly|donotsearch|don'tsearch",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex WebIntent = new(
        @"(?:联网|上网|网上|在线)(?:帮我|给我|实时)?(?:查|搜|检索|找|看)|(?:帮我|帮忙|请|给我)(?:搜|上网|检索)|搜索一下|查(?:询|一下|一查)?(?:最近|最新|今日|今天)|" +
        @"(?:今天|今日|最近|最新|实时|热点|热门|近期|当前|本周|昨日|昨天).{0,12}(?:新闻|资讯|动态|进展|行情|报价|价格|发生|热点|头条|消息|要闻|报道)|市场行情|港口动态|钢材价格|航运动[态向]|钢材行情|钢价行情|" +
        @"^(?:国内|国际|中国)?(?:新闻|热点|头条|要闻)(?:有哪些|是什么|呢)?[?？。！!]*$|查(?:一下|查)?新闻|(?:websearch|searchtheweb|latestnews|latestprices?|today.?snews)",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    private static readonly Regex EngineeringTerms = new(
        @"检查车|桥检车|桥梁|本车|这台车|整车|母型|弦杆|上弦|下弦|腹杆|主梁|桁架|方管|钢管|型钢|法兰|门架|塔架|爬梯|红管|栏杆|踏板|走道|横梁|轨距|" +
        @"截面|断面|箱梁|壁厚|厚度|尺寸|材质|材料|选材|结构|荷载|载荷|载重|承载|负载|提载|增载|减重|轻量|提刚|刚性|侧摆|风荷|风压|耐蚀|防腐|腐蚀|悬臂|模态|抗震|变形|力学|钢材|铝板|钢板|铝合金|Q[234]\d\d|" +
        @"(?:当前|这个|我的|本)项目|当前模型|模型|装配体|建模|改模|初始状态|工作副本|参数|求解|CAD|SolidWorks|ANSYS|APDL|仿真|实算|云图|应变|复核|有限元|设计流程|工作台|工作区|设计简报|设计方案|方案|寻优|拓扑|PI-?GP|ReAct|代理预测|计算书|定型|出图|图纸|工程图|回写|回滚|启动器|修改记录|刚才改|可编辑|按(?:刚才|上面|之前|你的|所提)?(?:建议|推荐|刚才).{0,10}(?:改|调整|调一下|执行)|" +
        @"[0-9]\s*(?:mm|毫米|厘米|kg|吨|kN|MPa)|(?:^|[^a-z])(?:load|stress|truss|chord|dimensions?|guardrail|material|bridge inspection|simulation|structural)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    public static bool RequiresLocalSources(string input)
    {
        var text = Regex.Replace(input, @"\s+", "");
        return LocalOnly.IsMatch(text) || LocalResources.IsMatch(text);
    }

    public static bool IsModelIdentityQuestion(string input)
    {
        var text = Regex.Replace(input, @"\s+", "");
        return !VehicleModel.IsMatch(text) &&
            !Regex.IsMatch(text, @"检查车|桥检车|图纸|三维|装配体|有限元|当前方案|弦杆|桁架|SolidWorks|CAD|ANSYS|APDL", RegexOptions.IgnoreCase) &&
            ModelIdentity.IsMatch(text);
    }

    // Only the newly typed body chooses the route. Never inspect an assistant's reply,
    // a quote, a project name or a retrieved document to decide to send a public query.
    public static ChatContextTier ClassifyContext(string input)
    {
        var text = Regex.Replace(input, @"\s+", "");
        if (text.Length == 0) return ChatContextTier.GeneralChat;
        if (VehicleModel.IsMatch(text) || Regex.IsMatch(text,
            @"CAD|SolidWorks|ANSYS|APDL|实算|仿真软件|打开装配|改模|修改(?:当前|上弦|下弦|桁架|护栏)|改成|改为|确认修改|回写|回滚|导出|求解器|本机运行",
            RegexOptions.IgnoreCase)) return ChatContextTier.Engineering;

        // Asking whether a lookup works offline is different from requesting a particular clause.
        var standardCode = StandardCodeRegex.IsMatch(text);
        if (!standardCode && !EngineeringTerms.IsMatch(input) && Regex.IsMatch(text,
            @"(?:离线|断网|无网|不联网|联网|上网).{0,6}(?:能否|能|可以|支持)(?:搜索?|查(?:询)?|检索|使用)(?:本地|本机)?(?:知识库|规范|标准|资料|新闻)(?:吗|么|嘛)?[?？!！。]*$"))
            return ChatContextTier.MetaQuestion;
        if (LocalResources.IsMatch(text)) return ChatContextTier.Engineering;
        var localOnly = LocalOnly.IsMatch(text);
        var standards = standardCode || ExplicitNormativeLookupTerms.Any(t => text.Contains(t, StringComparison.Ordinal));
        var asksSearchCapability = Regex.IsMatch(text,
            @"(?:能|会|可以|支持|能否)(?:实时)?(?:上网|联网)(?:搜索?|查(?:询)?|检索)?(?:一下|功能|能力)?(?:吗|么|嘛)?[?？!！。]*$");
        if (!localOnly && !standards && !asksSearchCapability && WebIntent.IsMatch(text))
            return ChatContextTier.WebSearch;
        if (IsModelIdentityQuestion(text) && !standards) return ChatContextTier.MetaQuestion;
        if (HasStrongNormativeEngineeringSignal(input) || EngineeringTerms.IsMatch(input) ||
            CandidateSectionMentionRegex.IsMatch(input) || IsPoliteEditableParameterQuery(input, text))
            return ChatContextTier.Engineering;
        if (localOnly || asksSearchCapability || Regex.IsMatch(text,
            @"联网|上网|网络连接|在线吗|可以操作吗|你是谁|你叫什么|能否操作|有网络|能搜索吗|能查新闻吗|offline|internetaccess", RegexOptions.IgnoreCase))
            return ChatContextTier.MetaQuestion;
        return ChatContextTier.GeneralChat;
    }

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
