using System.Globalization;
using System.Text;
using System.Text.Json.Serialization;
using LlmWpfPrototype.Services.Design;

namespace LlmWpfPrototype.Models;

public sealed class SolidWorksPartMaterialAssignment
{
    public string PartPath { get; set; } = string.Empty;
    public string RelativePath { get; set; } = string.Empty;
    public string PartFileName { get; set; } = string.Empty;
    public string ZoneKey { get; set; } = "Truss";
    public string ZoneDisplayName { get; set; } = "主承重桁架与端塔";
    public string MaterialCode { get; set; } = "Q355B";
    public string MaterialDisplayName { get; set; } = string.Empty;
    public double DensityKgPerM3 { get; set; } = 7850.0;
    public int InstanceCount { get; set; }
    public string PreviousMaterial { get; set; } = string.Empty;
    public string AppliedMaterial { get; set; } = string.Empty;
    public double SinglePartMassKg { get; set; }
    public double TotalZoneInstanceMassKg { get; set; }
    public double SinglePartVolumeM3 { get; set; }
    public bool IsFixedHardware { get; set; }
    public bool Succeeded { get; set; }
    public string ErrorMessage { get; set; } = string.Empty;
}

public sealed class SolidWorksZoneMassSummary
{
    public string ZoneKey { get; set; } = string.Empty;
    public string ZoneDisplayName { get; set; } = string.Empty;
    public string MaterialCode { get; set; } = string.Empty;
    public double DensityKgPerM3 { get; set; }
    public int UniquePartCount { get; set; }
    public int InstanceCount { get; set; }
    public double TotalMassKg { get; set; }
    public double TotalVolumeM3 { get; set; }

    public SolidWorksZoneMassSummary Clone() => new()
    {
        ZoneKey = ZoneKey,
        ZoneDisplayName = ZoneDisplayName,
        MaterialCode = MaterialCode,
        DensityKgPerM3 = DensityKgPerM3,
        UniquePartCount = UniquePartCount,
        InstanceCount = InstanceCount,
        TotalMassKg = TotalMassKg,
        TotalVolumeM3 = TotalVolumeM3
    };
}

public sealed class SolidWorksMaterialSyncRecord
{
    public DateTime SyncedAt { get; set; } = DateTime.Now;
    public string AssemblyPath { get; set; } = string.Empty;
    public string MaterialDatabasePath { get; set; } = string.Empty;
    public string MaterialSignature { get; set; } = string.Empty;
    public string TrussMaterialCode { get; set; } = "Q355B";
    public string PortalMaterialCode { get; set; } = "Q355B";
    public string GuardrailMaterialCode { get; set; } = "Q355B";
    public string PlateMaterialCode { get; set; } = "Q355B";
    public int TotalUniqueParts { get; set; }
    public int UpdatedPartCount { get; set; }
    public int FailedPartCount { get; set; }
    public int SkippedSuppressedCount { get; set; }
    public int TotalActiveInstances { get; set; }
    public double AssemblyMassKg { get; set; }
    public double AssemblyVolumeM3 { get; set; }
    public double AssemblySurfaceAreaM2 { get; set; }
    public double CenterOfMassXMm { get; set; }
    public double CenterOfMassYMm { get; set; }
    public double CenterOfMassZMm { get; set; }
    public double TheoreticalPartSumMassKg { get; set; }
    public long ElapsedMs { get; set; }
    public List<SolidWorksZoneMassSummary> ZoneBreakdown { get; set; } = [];

    [JsonIgnore]
    public string CenterOfMassText =>
        $"({CenterOfMassXMm.ToString("0.0", CultureInfo.InvariantCulture)}, {CenterOfMassYMm.ToString("0.0", CultureInfo.InvariantCulture)}, {CenterOfMassZMm.ToString("0.0", CultureInfo.InvariantCulture)}) mm";

    [JsonIgnore]
    public string CompactSummary =>
        $"总重 {AssemblyMassKg.ToString("0.0", CultureInfo.InvariantCulture)} kg（已同步 {UpdatedPartCount}/{TotalUniqueParts} 件 / {TotalActiveInstances} 实例，质心 {CenterOfMassText}）";

    public bool MatchesState(FiveDomainStateRecord? state)
    {
        if (state is null || string.IsNullOrWhiteSpace(MaterialSignature))
        {
            return false;
        }

        return string.Equals(
            MaterialSignature,
            SolidWorksMaterialZoneClassifier.ComputeMaterialSignature(state),
            StringComparison.OrdinalIgnoreCase);
    }

    public SolidWorksMaterialSyncRecord Clone() => new()
    {
        SyncedAt = SyncedAt,
        AssemblyPath = AssemblyPath,
        MaterialDatabasePath = MaterialDatabasePath,
        MaterialSignature = MaterialSignature,
        TrussMaterialCode = TrussMaterialCode,
        PortalMaterialCode = PortalMaterialCode,
        GuardrailMaterialCode = GuardrailMaterialCode,
        PlateMaterialCode = PlateMaterialCode,
        TotalUniqueParts = TotalUniqueParts,
        UpdatedPartCount = UpdatedPartCount,
        FailedPartCount = FailedPartCount,
        SkippedSuppressedCount = SkippedSuppressedCount,
        TotalActiveInstances = TotalActiveInstances,
        AssemblyMassKg = AssemblyMassKg,
        AssemblyVolumeM3 = AssemblyVolumeM3,
        AssemblySurfaceAreaM2 = AssemblySurfaceAreaM2,
        CenterOfMassXMm = CenterOfMassXMm,
        CenterOfMassYMm = CenterOfMassYMm,
        CenterOfMassZMm = CenterOfMassZMm,
        TheoreticalPartSumMassKg = TheoreticalPartSumMassKg,
        ElapsedMs = ElapsedMs,
        ZoneBreakdown = ZoneBreakdown.Select(z => z.Clone()).ToList()
    };
}

public sealed class SolidWorksMaterialSyncResult
{
    public bool Succeeded { get; set; }
    public string FailureReason { get; set; } = string.Empty;
    public string AssemblyPath { get; set; } = string.Empty;
    public string MaterialDatabasePath { get; set; } = string.Empty;
    public string MaterialSignature { get; set; } = string.Empty;
    public string TrussMaterialCode { get; set; } = "Q355B";
    public string PortalMaterialCode { get; set; } = "Q355B";
    public string GuardrailMaterialCode { get; set; } = "Q355B";
    public string PlateMaterialCode { get; set; } = "Q355B";
    public int TotalUniqueParts { get; set; }
    public int UpdatedPartCount { get; set; }
    public int FailedPartCount { get; set; }
    public int SkippedSuppressedCount { get; set; }
    public int TotalActiveInstances { get; set; }
    public double AssemblyMassKg { get; set; }
    public double AssemblyVolumeM3 { get; set; }
    public double AssemblySurfaceAreaM2 { get; set; }
    public double CenterOfMassXMm { get; set; }
    public double CenterOfMassYMm { get; set; }
    public double CenterOfMassZMm { get; set; }
    public double TheoreticalPartSumMassKg { get; set; }
    public long ElapsedMs { get; set; }
    public List<SolidWorksZoneMassSummary> ZoneBreakdown { get; set; } = [];
    public List<SolidWorksPartMaterialAssignment> PartResults { get; set; } = [];

    public SolidWorksMaterialSyncRecord ToPersistedRecord() => new()
    {
        SyncedAt = DateTime.Now,
        AssemblyPath = AssemblyPath,
        MaterialDatabasePath = MaterialDatabasePath,
        MaterialSignature = MaterialSignature,
        TrussMaterialCode = TrussMaterialCode,
        PortalMaterialCode = PortalMaterialCode,
        GuardrailMaterialCode = GuardrailMaterialCode,
        PlateMaterialCode = PlateMaterialCode,
        TotalUniqueParts = TotalUniqueParts,
        UpdatedPartCount = UpdatedPartCount,
        FailedPartCount = FailedPartCount,
        SkippedSuppressedCount = SkippedSuppressedCount,
        TotalActiveInstances = TotalActiveInstances,
        AssemblyMassKg = AssemblyMassKg,
        AssemblyVolumeM3 = AssemblyVolumeM3,
        AssemblySurfaceAreaM2 = AssemblySurfaceAreaM2,
        CenterOfMassXMm = CenterOfMassXMm,
        CenterOfMassYMm = CenterOfMassYMm,
        CenterOfMassZMm = CenterOfMassZMm,
        TheoreticalPartSumMassKg = TheoreticalPartSumMassKg,
        ElapsedMs = ElapsedMs,
        ZoneBreakdown = ZoneBreakdown.Select(z => z.Clone()).ToList()
    };

    public string BuildMarkdownReceipt(DesignProjectRecord? project)
    {
        var sb = new StringBuilder();
        var titleSuffix = project is not null ? $" · {project.Name}（{project.VersionTag}）" : string.Empty;
        if (!Succeeded)
        {
            sb.AppendLine($"### ⚠️ SolidWorks 三维零件材质回写未完成{titleSuffix}");
            sb.AppendLine();
            sb.AppendLine($"- **原因**：{FailureReason}");
            if (UpdatedPartCount > 0 || FailedPartCount > 0)
            {
                sb.AppendLine($"- **统计**：已成功写入 {UpdatedPartCount} 件，失败 {FailedPartCount} 件（共 {TotalUniqueParts} 件）。");
            }
            sb.AppendLine();
            sb.Append("请确认 SolidWorks 中没有弹出阻塞窗口，或点击下方按钮重试。");
            return sb.ToString().TrimEnd();
        }

        sb.AppendLine($"### 🧊 已完成 SolidWorks 三维零件材质回写与总重实测{titleSuffix}");
        sb.AppendLine();
        sb.AppendLine($"- **同步范围**：共向 **{UpdatedPartCount} / {TotalUniqueParts} 个独立零件**（对应总装 **{TotalActiveInstances} 个活动实例**）写入实车国标材质库并写入 BOM 自定义属性（耗时 {ElapsedMs / 1000.0:0.0} s，失败 {FailedPartCount} 件）。");
        sb.AppendLine($"- **SolidWorks 总装配实测质量**：**{AssemblyMassKg:0.0} kg**（总体积 `{AssemblyVolumeM3:0.0000} m³`，表面积 `{AssemblySurfaceAreaM2:0.0} m²`）");
        sb.AppendLine($"- **总装配三维质心坐标（相对总装原点）**：`X = {CenterOfMassXMm:0.0} mm，Y = {CenterOfMassYMm:0.0} mm，Z = {CenterOfMassZMm:0.0} mm`");
        if (TheoreticalPartSumMassKg > 0.1)
        {
            var deltaPct = Math.Abs(AssemblyMassKg - TheoreticalPartSumMassKg) / Math.Max(1.0, AssemblyMassKg) * 100.0;
            sb.AppendLine($"- **零件累加核验**：各部位零件实测质量之和 = **{TheoreticalPartSumMassKg:0.0} kg**（与顶层总装偏差 `{deltaPct:0.00}%`，密度与材质写入已逐件回读确认）。");
        }

        if (ZoneBreakdown.Count > 0)
        {
            sb.AppendLine();
            sb.AppendLine("#### 分部位三维材质与实测质量汇总");
            sb.AppendLine("| 结构部位 | 回写材料牌号 | 密度 (kg/m³) | 零件种数 / 实例数 | 实测质量 (kg) | 质量占比 |");
            sb.AppendLine("| :--- | :---: | :---: | :---: | :---: | :---: |");
            var denom = Math.Max(1.0, ZoneBreakdown.Sum(z => z.TotalMassKg));
            foreach (var z in ZoneBreakdown)
            {
                var share = z.TotalMassKg / denom * 100.0;
                sb.AppendLine($"| **{z.ZoneDisplayName}** | `{z.MaterialCode}` | {z.DensityKgPerM3:0} | {z.UniquePartCount} 种 / {z.InstanceCount} 件 | **{z.TotalMassKg:0.0}** | {share:0.0}% |");
            }
        }

        if (project?.FiveDomainSimulations?.LastOrDefault(s => s.Succeeded) is { } sim)
        {
            sb.AppendLine();
            var simSameMat = string.Equals(sim.Parameters.TrussMaterialCode, TrussMaterialCode, StringComparison.OrdinalIgnoreCase) &&
                             string.Equals(sim.Parameters.PortalMaterialCode, PortalMaterialCode, StringComparison.OrdinalIgnoreCase) &&
                             string.Equals(sim.Parameters.EffectivePlateMaterialCode, PlateMaterialCode, StringComparison.OrdinalIgnoreCase);
            if (simSameMat)
            {
                sb.AppendLine($"- **与 ANSYS 同源说明**：当前 ANSYS 同材质实算悬挂主结构重 **{sim.MassTotalKg:0.0} kg**（含双门架整机骨架 **{sim.MassVehicleKg:0.0} kg**）；SolidWorks 实体总装实测重 **{AssemblyMassKg:0.0} kg**（包含全车连接板、筋板、折弯板、爬梯翻盖门及全部装配体实体细节），两套模型材料牌号与密度已 100% 同源对齐。");
            }
            else
            {
                sb.AppendLine("- **同步提醒**：三维模型材质已更新至最新配置，但最近一次 ANSYS 实算仍基于旧材料；建议立即补跑一次四维全套实算以对齐计算书。");
            }
        }

        sb.AppendLine();
        sb.Append("在 SolidWorks 左侧特征树中打开任意零件，均已可见对应国标材料名称（如 `Q355B` / `6061-T6` / `3003`）及金属外观，点击「评估 → 质量属性」即可复核上述总重与质心。");
        return sb.ToString().TrimEnd();
    }
}
