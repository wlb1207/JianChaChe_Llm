using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;

namespace LlmWpfPrototype.ViewModels;

public sealed record FactoryReading(string Title, string Metric, string Reference, bool? Verdict, bool Incomplete = false)
{
    public bool? Passed => Incomplete ? null : Verdict;
    public bool HasMetrics => Verdict.HasValue;
    public string Badge => Incomplete ? "资料不足" : Passed switch { true => "通过", false => "未通过", null => "待回执" };
    public string Color => Incomplete ? "#875214" : Passed switch { true => "#08735C", false => "#AC2025", null => "#526B81" };
    public string Tint => Incomplete ? "#FFF4D9" : Passed switch { true => "#E1F5EF", false => "#FFE4E2", null => "#EDF2F7" };
}

public sealed record SafetyModuleReading(string Title, string Quantity, string Clause)
{
    public bool HasData => Clause.Length > 0;
}
public sealed record DeliveryFileLink(string Title, string FileLabel, string DisplayPath, RelayCommand OpenCommand);

public sealed partial class L4WorkbenchViewModel
{
    public M4FactoryChecksSummary? FactoryChecks => _bundle?.FactoryChecks;
    public M4ManufacturingPackSummary? ManufacturingPack =>
        _bundle?.ManufacturingPack is { Status: not "NOT_PROVIDED" } pack ? pack : null;
    public IReadOnlyList<FactoryReading> FactoryReadings { get; private set; } = [];
    public IReadOnlyList<SafetyModuleReading> SafetyModules { get; private set; } = [];
    public IReadOnlyList<DeliveryFileLink> DeliveryFiles { get; private set; } = [];
    private bool AllChecksPassed => FactoryChecks?.OverallPass == true && FactoryReadings.All(r => r.Passed == true);
    private bool NeedsFactoryData => FactoryReadings.Any(r => r.Incomplete) && FactoryReadings.All(r => r.Passed != false);
    public string FactoryVerdict => FactoryChecks is null ? "待校核" :
        AllChecksPassed ? "5 / 5 通过" :
        $"{(NeedsFactoryData ? "资料不足" : "未通过")} · {FactoryReadings.Count(r => r.Passed == true)} / 5 项通过";
    public string FactoryColor => FactoryChecks is null ? "#526B81" : AllChecksPassed ? "#08735C" :
        NeedsFactoryData ? "#875214" : "#AC2025";
    public string ProductionNote => !NormsAllowHandoff ? "请先处理规范仲裁，当前交付已阻断。"
        : _bundle is null ? _design is { Ready: true } ? "导出当前方案，读取制造清单和五项出厂校核。"
            : "请在「断面与方案」中完成设计校核，再导出研究资料。"
        : _bundle.ManufacturingPack is { Status: "NOT_PROVIDED" } ? "本次未提供制造包，清单、加工图和安全机构数据待补充。"
        : FactoryChecks is null || ManufacturingPack is null ? "交付包未包含全部 V4 记录，缺失项显示为待回执。"
        : _bundle.NormContract is null ? "交付包未附规范契约，无法确认计算书的 18 套规范溯源。"
        : _bundle.NormContract.ContractSha256 != NormContract?.ContractSha256 ? "交付包与当前仲裁的契约摘要不同，请核对计算书依据。"
        : $"制造包摘要 {ManufacturingPack.PackSha256[..12]}　·　{ManufacturingPack.PlatesFabDxfFiles.Length} 张 DXF　·　余量按限值减去利用率显示";

    private void SetProduction(M4DeliveryBundle? bundle, string? folder)
    {
        _bundle = bundle;
        if (bundle?.NormContract is { } contract && !_normRequested)
        {
            ShowBundleReview(contract);
        }
        else if (bundle is null && !_normRequested && NormContract is not null)
        {
            NormContract = null;
            NormReview = new();
        }

        var d = FactoryChecks?.Dynamic125x;
        var s = FactoryChecks?.Static15x;
        var b = FactoryChecks?.BoltGroupGb50017;
        var w = FactoryChecks?.WeldGb50661;
        var h = FactoryChecks?.HangerInterfaceEnvelope;
        static string Metric(double? value) => value?.ToString("0.##") ?? "—";
        static string Reserve(double? utilization, double limit = 1) => utilization is { } used
            ? $"利用率 {used:0.#%}　余量 {limit - used:0.#%}" : "利用率待核定";
        static string Text(string? value) => ResearchScope.NeutralText(value ?? "");
        var residual = s switch
        {
            { ResidualEvidence: "INSUFFICIENT_DATA" } => "残余变形待核定",
            { NoResidualDeformation: false } => "未满足无残余变形要求",
            { ResidualEvidence: "ELASTIC_PREDICTION_ONLY" } => "预测无残余变形，待卸载实测",
            { UnloadingTestRequired: true } => "报告无残余变形，待卸载实测",
            _ => "无残余变形"
        };
        var boltMax = b is null ? null : new[] { b.ShearUtil, b.TensionUtil, b.BearingUtil, b.PryingUtil,
            b.FrictionInteractionUtil, b.BearingInteractionUtil }.Max();
        FactoryReadings =
        [
            new($"{d?.Factor ?? 1.25:G}× 动载试验", d is null ? "" :
                $"最大应力 {Metric(d.MaxStressMpa)} / {Metric(d.AllowableMpa)} MPa　{Reserve(d.Utilization, d.UtilizationLimit ?? 1)}",
                Text(d?.Clause), d?.Passed, d is { Method: "INSUFFICIENT_DATA" or "LOAD_RATIO_ESTIMATE" } or
                    { MaxStressMpa: null } or { AllowableMpa: null } or { Utilization: null }),
            new($"{s?.Factor ?? 1.5:G}× 静载承载", s is null ? "" :
                $"持荷 {s.HoldMinutes:G} min　{residual}\n" +
                $"最大应力 {Metric(s.MaxStressMpa)} / {Metric(s.YieldMpa)} MPa　{Reserve(s.Utilization)}",
                Text(s?.Clause), s is null ? null : s.Passed && s.NoResidualDeformation,
                s is { ResidualEvidence: "INSUFFICIENT_DATA" } or { MaxStressMpa: null } or { YieldMpa: null } or { Utilization: null }),
            new(Text($"GB 50017 · 高强螺栓群　{b?.BoltSpec ?? "M20 10.9S"}"), b is null ? "" :
                $"预拉力 {b.PretensionKn:G} kN　间距{(b.SpacingOk ? "合格" : "未确认合格")}　最大{Reserve(boltMax)}",
                Text(b?.Standard), b is null ? null : b.Passed && b.SpacingOk,
                b is { Status: "INSUFFICIENT_DATA" } or { ShearUtil: null } or { TensionUtil: null } or { BearingUtil: null } or { PryingUtil: null }),
            new("GB 50661 · 焊缝", w is null ? "" :
                $"最小焊脚 {Metric(w.MinFilletMm)} mm　有效喉厚 {Metric(w.EffectiveThroatMm)} mm　{Reserve(w.StressUtil)}",
                Text(w?.Standard), w?.Passed,
                w is { Status: "INSUFFICIENT_DATA" } or { MinFilletMm: null } or { EffectiveThroatMm: null } or { StressUtil: null }),
            new("JTG D60 · 梁底吊杆 / 预埋件反力包络", h is null ? "" :
                $"最大轮压 {Metric(h.MaxWheelLoadKn)} kN　吊杆拉力 {Metric(h.MaxHangerTensionKn)} kN　剪力 {Metric(h.MaxHangerShearKn)} kN\n" +
                $"抗拔安全系数 {Metric(h.PulloutSafetyFactor)}" +
                (h.RequiredSafetyFactor is { } required ? $"　要求 ≥ {Metric(required)}" : "") +
                (h.WheelLoadLimitKn is { } max && h.MaxWheelLoadKn is { } load ? $"　轮压余量 {Metric(max - load)} kN" : ""),
                Text(h?.Standard), h?.Passed, h is { Status: "INSUFFICIENT_DATA" } or { MaxWheelLoadKn: null } or
                    { MaxHangerTensionKn: null } or { MaxHangerShearKn: null } or { PulloutSafetyFactor: null })
        ];
        var pack = ManufacturingPack;
        var modules = pack?.SafetyModulesSummary;
        static SafetyModuleReading Module(string name, M4SafetyModule? module) =>
            new(name, module is null ? "待回执" : $"{module.Count} 件 · {module.MassKg:0.##} kg", Text(module?.Clause));
        SafetyModules =
        [
            Module("防脱轨安全钩板", modules?.AntiDerailHooks),
            Module("驻车防风夹轨 / 销轴锁座", modules?.WindLockClamps),
            Module("驱动减速电机座 · IP65", modules?.DriveMotorMounts),
            Module("轨道端头缓冲器与限位支架", modules?.EndBuffersAndLimits)
        ];

        DeliveryFileLink Link(string title, string label, string? path, string role)
        {
            string? Resolve() => ReferenceEquals(bundle, _bundle) && bundle is not null && NormsAllowHandoff
                ? ResolveDeliveryPath(folder, path, role) : null;
            var command = new RelayCommand(() =>
            {
                if (Resolve() is { } file) _openArtifact(file);
                else Status = "文件已变化，请重新核对交付目录。";
            }, () => Idle && Resolve() is not null);
            return new(title, label, Text(Resolve() ?? "本次交付目录中没有可用文件"), command);
        }
        DeliveryFiles =
        [
            Link("下料切割表", "cut_list.csv", pack?.CutListCsv, "cut_list.csv"),
            Link("外购标准件清册", "purchased_bom.csv", pack?.PurchasedBomCsv, "purchased_bom.csv"),
            Link("加工图 DXF 目录", "plates_fab/", pack?.PlatesFabDir, "plates_fab"),
            Link("18 套规范溯源计算书", "Word · .docx",
                bundle?.NormContract is null ? null : bundle.Paths.GetValueOrDefault("calc_book_docx"), ".docx")
        ];
    }

    // Anchor every target to the directory we asked the engine to write. The
    // manifest and its file names are untrusted, including relative paths.
    internal static string? ResolveDeliveryPath(string? folder, string? path, string role)
    {
        if (string.IsNullOrWhiteSpace(folder) || string.IsNullOrWhiteSpace(path)) return null;
        try
        {
            if (!AppPaths.IsWorkPath(folder)) return null;
            // In portable V4 manifests bare file names are relative to manufacturing/.
            // An explicit path is always checked against the original output root.
            var portable = role != ".docx" && Path.TrimEndingDirectorySeparator(path).Equals(role, StringComparison.OrdinalIgnoreCase);
            var candidate = Path.IsPathRooted(path) ? path :
                portable ? Path.Combine(folder, "manufacturing", path) : Path.Combine(folder, path);
            if (!AppPaths.IsWorkPath(candidate)) return null;
            var full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(candidate));
            var root = Path.TrimEndingDirectorySeparator(Path.GetFullPath(folder)) + Path.DirectorySeparatorChar;
            if (!full.StartsWith(root, StringComparison.OrdinalIgnoreCase) ||
                (File.GetAttributes(full) & FileAttributes.ReparsePoint) != 0) return null;
            var name = Path.GetFileName(full);
            if (role == ".docx")
                return name.Length > 5 && Path.GetExtension(name).Equals(role, StringComparison.OrdinalIgnoreCase)
                    && File.Exists(full) ? full : null;
            if (!name.Equals(role, StringComparison.OrdinalIgnoreCase)) return null;
            if (role == "plates_fab")
                return Directory.Exists(full) && Directory.EnumerateFiles(full, "*.dxf").Any(f =>
                    Path.GetExtension(f).Equals(".dxf", StringComparison.OrdinalIgnoreCase) &&
                    AppPaths.IsWorkPath(f) && File.Exists(f) &&
                    (File.GetAttributes(f) & FileAttributes.ReparsePoint) == 0) ? full : null;
            return role is "cut_list.csv" or "purchased_bom.csv" && File.Exists(full) ? full : null;
        }
        catch (Exception ex) when (ex is IOException or ArgumentException or UnauthorizedAccessException or NotSupportedException)
        {
            return null;
        }
    }

    internal void RefreshDeliveryFiles()
    {
        foreach (var file in DeliveryFiles) file.OpenCommand.RaiseCanExecuteChanged();
    }
}
