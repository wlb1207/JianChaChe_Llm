using System.IO;
using System.Reflection;
using System.Text;
using LlmWpfPrototype.Services.Cad;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Rag;

namespace LlmWpfPrototype.Services.Chat;

/// <summary>
/// Declarative capability metadata attached to core engineering services so the LLM
/// automatically discovers newly added platform modules via runtime assembly reflection
/// without hardcoding static prompt lists.
/// </summary>
[AttributeUsage(AttributeTargets.Class, AllowMultiple = true, Inherited = false)]
public sealed class SystemCapabilityAttribute : Attribute
{
    public SystemCapabilityAttribute(string name, string category, string summary, int order = 100)
    {
        Name = name;
        Category = category;
        Summary = summary;
        Order = order;
    }

    public string Name { get; }
    public string Category { get; }
    public string Summary { get; }
    public int Order { get; set; }
}

public sealed record DiscoveredSystemCapability(
    string Name,
    string Category,
    string Summary,
    int Order,
    string ProviderTypeName);

/// <summary>
/// Runtime self-introspection engine that dynamically discovers all registered platform modules
/// (via [SystemCapability] reflection) and live resource/toolchain availability (SQLite experience DB,
/// PI-GP surrogate, material catalog, dynamic multi-standard knowledge base, AutoCAD 2D engine, etc.)
/// to ground LLM capability answers without fixed scripts.
/// </summary>
public static class SystemCapabilityIntrospectionService
{
    public const string ManifestSectionHeader = "【本系统运行时自省发现的实时能力清单（自动反射模块 + 动态探测资源，随系统迭代实时更新）】";

    private static readonly Lazy<IReadOnlyList<DiscoveredSystemCapability>> CachedCoreCapabilities =
        new(() => ScanAssembly(typeof(SystemCapabilityIntrospectionService).Assembly));

    public static IReadOnlyList<DiscoveredSystemCapability> DiscoverRegisteredCapabilities(params Assembly[] extraAssemblies)
    {
        if (extraAssemblies is null || extraAssemblies.Length == 0)
        {
            return CachedCoreCapabilities.Value;
        }

        var merged = new List<DiscoveredSystemCapability>(CachedCoreCapabilities.Value);
        var seenTypes = new HashSet<string>(
            merged.Select(c => $"{c.ProviderTypeName}|{c.Name}"),
            StringComparer.OrdinalIgnoreCase);

        foreach (var asm in extraAssemblies.Where(a => a is not null))
        {
            foreach (var cap in ScanAssembly(asm))
            {
                if (seenTypes.Add($"{cap.ProviderTypeName}|{cap.Name}"))
                {
                    merged.Add(cap);
                }
            }
        }

        return merged
            .OrderBy(c => c.Order)
            .ThenBy(c => c.Name, StringComparer.Ordinal)
            .ToArray();
    }

    private static IReadOnlyList<DiscoveredSystemCapability> ScanAssembly(Assembly assembly)
    {
        var list = new List<DiscoveredSystemCapability>();
        Type[] types;
        try
        {
            types = assembly.GetTypes();
        }
        catch (ReflectionTypeLoadException ex)
        {
            types = ex.Types.Where(t => t is not null).Cast<Type>().ToArray();
        }

        foreach (var type in types)
        {
            var attrs = type.GetCustomAttributes<SystemCapabilityAttribute>(inherit: false);
            foreach (var attr in attrs)
            {
                if (string.IsNullOrWhiteSpace(attr.Name) || string.IsNullOrWhiteSpace(attr.Summary))
                {
                    continue;
                }

                list.Add(new DiscoveredSystemCapability(
                    Name: attr.Name.Trim(),
                    Category: string.IsNullOrWhiteSpace(attr.Category) ? "工程模块" : attr.Category.Trim(),
                    Summary: attr.Summary.Trim(),
                    Order: attr.Order,
                    ProviderTypeName: type.Name));
            }
        }

        return list
            .OrderBy(c => c.Order)
            .ThenBy(c => c.Name, StringComparer.Ordinal)
            .ToArray();
    }

    // A greeting only needs a short inventory. No database, CAD, or solver probes.
    internal static string BuildGreetingCapabilitySummary()
    {
        var modules = DiscoverRegisteredCapabilities();
        var names = string.Join("、", modules.Select(c => c.Name));
        var coverage = modules.FirstOrDefault(c => c.ProviderTypeName == nameof(FiveDomainSolidWorksPlanService))?.Summary;
        var standards = new KnowledgeBaseLoader().TryLoadAllKnowledgeDocuments(out _, out var packs, out _, out _)
            ? string.Join("、", packs.Select(p => p.Standard).Distinct()) : string.Empty;
        return $"{names}\n{coverage}\n{standards}";
    }

    /// <summary>
    /// Builds a live, non-hardcoded system capability manifest combining reflected C# modules
    /// with live runtime probes of the experience database, PI-GP surrogate, material catalog,
    /// knowledge base, and local CAD/CAE toolchains.
    /// </summary>
    public static string BuildLiveCapabilityPromptBlock(
        EngineeringDatabaseService? experienceDb = null,
        string? localKnowledgeCatalogSummary = null,
        bool includeRuntimeResourceProbes = true)
    {
        var sb = new StringBuilder();
        sb.AppendLine(ManifestSectionHeader);

        var capabilities = DiscoverRegisteredCapabilities();
        sb.AppendLine("1. 自动发现的已装配工程模块：");
        foreach (var cap in capabilities)
        {
            sb.AppendLine($"   - **{cap.Name}**（{cap.Category}）：{cap.Summary}");
        }

        if (includeRuntimeResourceProbes)
        {
            sb.AppendLine("2. 运行时动态探测到的当前实时资源与工具链状态：");
            AppendDatabaseAndPiGpProbe(sb, experienceDb);
            AppendMaterialCatalogProbe(sb);
            AppendKnowledgeBaseProbe(sb, localKnowledgeCatalogSummary);
            AppendAutoCadProbe(sb);
            sb.AppendLine("   - **跨断面智能设计**：四步画布支持断面几何初筛、材料与截面对比、概念变倾角 3D 预览、ANSYS 校核和跨层闭环寻优。" +
                "Clean PI-GP 按实际返回的训练池和 OOD 状态显示预测及 UCB95，只作待测排序。域外须直算 ANSYS，改锁需明确确认，概念构型未获 CAD 验证。");
            sb.AppendLine("   - **交互式界面工作区**：支持顶部「展开设计简报」、右侧「规格工作台（实时 PI-GP 95% 机会约束推演）」、「工程数据库中心」、「分部位材质配置」、「正式定型发布」与「侧边追问抽屉」，并支持粘贴/上传图片进行工程识图。");
        }

        return sb.ToString().TrimEnd();
    }

    private static void AppendDatabaseAndPiGpProbe(StringBuilder sb, EngineeringDatabaseService? experienceDb)
    {
        try
        {
            var db = experienceDb ?? EngineeringDatabaseService.Default;
            var sum = db.GetSummary();
            var piGpReady = PhysicsInformedGaussianProcessService.LoadHyperparameters() is not null &&
                            (sum.Pure4DSamples >= 4 || sum.TotalSamples >= 4);

            var sampleDesc = sum.Pure4DSamples > 0
                ? $"纯四维实算样本 {sum.Pure4DSamples} 条（另含历史旧归档 {sum.LegacyBeamSamples} 条，总计 {sum.TotalSamples} 条）"
                : $"实算样本 {sum.TotalSamples} 条";

            var errDesc = sum.CalibrationLogCount > 0
                ? $"，当前库外校验平均误差：应力 {sum.MeanLc2StressErrPct:0.0}% / 挠度 {sum.MeanLc2DeflErrPct:0.0}%（{sum.CalibrationLogCount} 次校验）"
                : string.Empty;

            var piGpDesc = piGpReady
                ? "PI-GP 物理信息高斯过程残差代理已激活（支持 95% 机会约束通过率评估与超域不确定性门控）"
                : "当前使用解析物理先验代理（积累四维样本后自动激活 PI-GP 残差修正）";

            sb.AppendLine($"   - **工程经验数据库与代理模型**：{sampleDesc}，案例库 {sum.CaseCount} 个，本次参数指纹缓存命中 {sum.CacheHitCount} 次{errDesc}；{piGpDesc}。");
        }
        catch
        {
            sb.AppendLine("   - **工程经验数据库与代理模型**：本地嵌入式 SQLite 经验库与物理代理引擎已装配。");
        }
    }

    private static void AppendMaterialCatalogProbe(StringBuilder sb)
    {
        try
        {
            var doc = VehicleMaterialCatalogService.Load();
            var mats = doc.Materials;
            var steelCount = mats.Count(m => string.Equals(m.Family, "Steel", StringComparison.OrdinalIgnoreCase));
            var alCount = mats.Count(m => string.Equals(m.Family, "Aluminum", StringComparison.OrdinalIgnoreCase));
            var ssCount = mats.Count(m => string.Equals(m.Family, "Stainless", StringComparison.OrdinalIgnoreCase));
            var presetNames = doc.Presets.Select(p => p.Name).Where(n => !string.IsNullOrWhiteSpace(n)).Take(4).ToArray();
            var presetHint = presetNames.Length > 0 ? $"，一键预设含：{string.Join(" / ", presetNames)}" : string.Empty;

            sb.AppendLine($"   - **分部位材料库**：当前动态载入 {mats.Count} 种工程牌号（钢材 {steelCount} 种、铝合金 {alCount} 种、不锈钢 {ssCount} 种{presetHint}），并支持对话或抽屉按需扩展自定义牌号 AI 查证与持久化。");
        }
        catch
        {
            sb.AppendLine("   - **分部位材料库**：支持碳钢/高强钢、铝合金、不锈钢分部位选材及自定义材质 AI 查证。");
        }
    }

    private static void AppendKnowledgeBaseProbe(StringBuilder sb, string? localKnowledgeCatalogSummary)
    {
        try
        {
            var loader = new KnowledgeBaseLoader();
            if (loader.TryLoadAllKnowledgeDocuments(out _, out var packs, out _, out _) && packs.Count > 0)
            {
                var stdNames = packs
                    .Select(p => string.IsNullOrWhiteSpace(p.Name) ? p.Standard : $"{p.Standard}《{p.Name}》")
                    .Distinct(StringComparer.OrdinalIgnoreCase)
                    .ToArray();
                sb.AppendLine($"   - **可扩展多标准知识库**：当前动态挂载 {string.Join("、", stdNames)} 及配套节点构造附图（向知识库目录放入新标准包后可自动识别检索）。");
                return;
            }

            if (!string.IsNullOrWhiteSpace(localKnowledgeCatalogSummary) &&
                !localKnowledgeCatalogSummary.StartsWith("未检测到", StringComparison.Ordinal))
            {
                var concise = localKnowledgeCatalogSummary.Split('；')
                    .Where(seg => !seg.Contains("高清矢量工程图", StringComparison.Ordinal))
                    .ToArray();
                if (concise.Length > 0)
                {
                    sb.AppendLine($"   - **可扩展多标准知识库**：{string.Join("；", concise)}（向知识库目录放入新标准包后可自动识别检索）。");
                    return;
                }
            }

            sb.AppendLine("   - **可扩展多标准知识库**：支持挂载桥梁检查车、起重机、钢结构、铝合金及焊接规范条文与构造附图。");
        }
        catch
        {
            sb.AppendLine("   - **可扩展多标准知识库**：本地规范检索服务已装配。");
        }
    }

    private static void AppendAutoCadProbe(StringBuilder sb)
    {
        try
        {
            var acCorePath = AutoCad2DDrawingExportService.ResolveAcCoreConsolePath(null, allowFallbackDiscovery: true);
            var available = !string.IsNullOrWhiteSpace(acCorePath) && File.Exists(acCorePath);
            sb.AppendLine(available
                ? "   - **AutoCAD 2D 工程图引擎**：本机已检测到 AutoCAD 无头内核，可在正式发布时一键自动生成配套 2D DWG 工程图与矢量 PDF 合订本。"
                : "   - **AutoCAD 2D 工程图引擎**：模块已装配（当前本机未检测到 AutoCAD 无头内核，正式发布时可优雅降级导出 Word 计算书与 LISP/脚本包）。");
        }
        catch
        {
            sb.AppendLine("   - **AutoCAD 2D 工程图引擎**：支持联动生成 2D DWG 工程图与矢量 PDF 合订本。");
        }
    }
}
