using System.Collections.ObjectModel;
using System.Globalization;
using System.IO;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Database;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.ViewModels;

public sealed class DatabaseSampleRowViewModel
{
    public FeaSampleRecord Record { get; init; } = new();
    public string SchemeLabel { get; init; } = string.Empty;
    public string SourceBadge { get; init; } = string.Empty;
    public string SourceBadgeBg { get; init; } = "#FFEFF6FF";
    public string SourceBadgeFg { get; init; } = "#FF0F4C81";
    public string MaterialBadge { get; init; } = string.Empty;
    public string ComplianceBadge { get; init; } = string.Empty;
    public string ComplianceBadgeBg { get; init; } = "#FFF0FDF4";
    public string ComplianceBadgeFg { get; init; } = "#FF15803D";
    public string SpecLine { get; init; } = string.Empty;
    public string MetricsLine { get; init; } = string.Empty;
    public string CostAndSafetyLine { get; init; } = string.Empty;
}

public sealed class DatabaseCaseRowViewModel
{
    public DesignCaseRecord CaseRecord { get; init; } = new();
    public FeaSampleRecord? LinkedSample { get; init; }
    public string CaseCode { get; init; } = string.Empty;
    public string Title { get; init; } = string.Empty;
    public string ReleaseBadge { get; init; } = string.Empty;
    public string ReleaseBadgeBg { get; init; } = "#FFEFF6FF";
    public string ReleaseBadgeFg { get; init; } = "#FF0F4C81";
    public string SceneTags { get; init; } = string.Empty;
    public string MetricsPreview { get; init; } = string.Empty;
    public string Notes { get; init; } = string.Empty;
    public bool CanLoadToWorkbench => LinkedSample is not null;
}

public sealed class DatabaseMaterialRowViewModel : ObservableObject
{
    private string _unitPriceText = "4850";
    private string _fabMultText = "1.25";

    public string Code { get; init; } = string.Empty;
    public string DisplayName { get; init; } = string.Empty;
    public string FamilyBadge { get; init; } = string.Empty;
    public string FamilyBadgeBg { get; init; } = "#FFF1F5F9";
    public string FamilyBadgeFg { get; init; } = "#FF334155";
    public string MechanicalLine { get; init; } = string.Empty;
    public string PriceMetaText { get; init; } = string.Empty;

    public string UnitPriceText
    {
        get => _unitPriceText;
        set => SetProperty(ref _unitPriceText, value);
    }

    public string FabMultText
    {
        get => _fabMultText;
        set => SetProperty(ref _fabMultText, value);
    }
}

public sealed partial class MainViewModel
{
    private EngineeringDatabaseService? _engineeringDatabaseOverride;
    private bool _isDatabaseCenterPanelExpanded;
    private string _databaseCenterSubTab = "Samples";
    private string _dbSelectedMaterialFilter = "全部";
    private string _dbSelectedSourceFilter = "全部";
    private bool _dbCompliantOnlyFilter;
    private bool _dbPure4DOnlyFilter = true;
    private string _dbSearchKeyword = string.Empty;
    private bool _isDatabaseCenterBusy;
    private string _databaseCenterStatusText = "就绪 · 本地嵌入式 SQLite（WAL 模式，单文件零部署）";
    private EngineeringDbSummary _dbSummary = new();
    private EngineeringDatabaseService? _subscribedEngineeringDb;
    private int _dbAutoRefreshScheduled;

    public Func<string?>? SelectMaterialQuoteCsvPathHandler { get; set; }

    public ObservableCollection<DatabaseSampleRowViewModel> DatabaseSampleRows { get; } = [];
    public ObservableCollection<DatabaseCaseRowViewModel> DatabaseCaseRows { get; } = [];
    public ObservableCollection<DatabaseMaterialRowViewModel> DatabaseMaterialRows { get; } = [];

    public IReadOnlyList<string> DbMaterialFilterOptions { get; } =
        ["全部", "Q355B", "Q390B", "Q235B", "6061-T6", "6082-T6", "5052-H32", "5083-H116", "3003", "304", "316L"];

    public IReadOnlyList<string> DbSourceFilterOptions { get; } =
        ["全部", "ansys_live", "ansys_backfill", "calibration", "lhs_doe"];

    public RelayCommand ToggleDatabaseCenterCommand { get; private set; } = null!;
    public RelayCommand RefreshDatabaseCenterCommand { get; private set; } = null!;
    public RelayCommand<string> SelectDatabaseSubTabCommand { get; private set; } = null!;
    public AsyncRelayCommand BackfillLocalAnsysRunsCommand { get; private set; } = null!;
    public AsyncRelayCommand ExportDatabaseCsvCommand { get; private set; } = null!;
    public AsyncRelayCommand ImportMaterialQuoteCsvCommand { get; private set; } = null!;
    public RelayCommand<DatabaseSampleRowViewModel> LoadDatabaseSampleToWorkbenchCommand { get; private set; } = null!;
    public RelayCommand<DatabaseSampleRowViewModel> DeleteDatabaseSampleCommand { get; private set; } = null!;
    public RelayCommand<DatabaseCaseRowViewModel> LoadDatabaseCaseToWorkbenchCommand { get; private set; } = null!;
    public RelayCommand<DatabaseMaterialRowViewModel> SaveMaterialPriceToDbCommand { get; private set; } = null!;

    public EngineeringDatabaseService ActiveEngineeringDatabase =>
        _engineeringDatabaseOverride ?? EngineeringDatabaseService.Default;

    public void SetEngineeringDatabaseForTests(EngineeringDatabaseService db)
    {
        _engineeringDatabaseOverride = db;
        AttachDatabaseChangeSubscription();
        RefreshDatabaseCenterData();
    }

    public bool IsDatabaseCenterPanelExpanded
    {
        get => _isDatabaseCenterPanelExpanded;
        set
        {
            if (SetProperty(ref _isDatabaseCenterPanelExpanded, value) && value)
            {
                if (IsMaterialConfigPanelExpanded) IsMaterialConfigPanelExpanded = false;
                if (IsReleasePanelExpanded) IsReleasePanelExpanded = false;
                if (IsParameterWorkbenchExpanded) IsParameterWorkbenchExpanded = false;
                if (IsSideChatPanelExpanded) IsSideChatPanelExpanded = false;
                if (IsCrossSectionPanelExpanded) IsCrossSectionPanelExpanded = false;
                RefreshDatabaseCenterData();
            }
        }
    }

    public string DatabaseCenterSubTab
    {
        get => _databaseCenterSubTab;
        set
        {
            if (SetProperty(ref _databaseCenterSubTab, value))
            {
                OnPropertyChanged(nameof(IsDbTabSamples));
                OnPropertyChanged(nameof(IsDbTabCases));
                OnPropertyChanged(nameof(IsDbTabMaterials));
            }
        }
    }

    public bool IsDbTabSamples => string.Equals(_databaseCenterSubTab, "Samples", StringComparison.OrdinalIgnoreCase);
    public bool IsDbTabCases => string.Equals(_databaseCenterSubTab, "Cases", StringComparison.OrdinalIgnoreCase);
    public bool IsDbTabMaterials => string.Equals(_databaseCenterSubTab, "Materials", StringComparison.OrdinalIgnoreCase);

    public string DbSelectedMaterialFilter
    {
        get => _dbSelectedMaterialFilter;
        set
        {
            if (SetProperty(ref _dbSelectedMaterialFilter, value ?? "全部"))
            {
                RefreshDatabaseSampleListOnly();
            }
        }
    }

    public string DbSelectedSourceFilter
    {
        get => _dbSelectedSourceFilter;
        set
        {
            if (SetProperty(ref _dbSelectedSourceFilter, value ?? "全部"))
            {
                RefreshDatabaseSampleListOnly();
            }
        }
    }

    public bool DbCompliantOnlyFilter
    {
        get => _dbCompliantOnlyFilter;
        set
        {
            if (SetProperty(ref _dbCompliantOnlyFilter, value))
            {
                RefreshDatabaseSampleListOnly();
            }
        }
    }

    public bool DbPure4DOnlyFilter
    {
        get => _dbPure4DOnlyFilter;
        set
        {
            if (SetProperty(ref _dbPure4DOnlyFilter, value))
            {
                RefreshDatabaseSampleListOnly();
            }
        }
    }

    public string DbSearchKeyword
    {
        get => _dbSearchKeyword;
        set
        {
            if (SetProperty(ref _dbSearchKeyword, value ?? string.Empty))
            {
                RefreshDatabaseSampleListOnly();
            }
        }
    }

    public bool IsDatabaseCenterBusy
    {
        get => _isDatabaseCenterBusy;
        private set
        {
            if (SetProperty(ref _isDatabaseCenterBusy, value))
            {
                BackfillLocalAnsysRunsCommand?.RaiseCanExecuteChanged();
                ExportDatabaseCsvCommand?.RaiseCanExecuteChanged();
                ImportMaterialQuoteCsvCommand?.RaiseCanExecuteChanged();
            }
        }
    }

    public string DatabaseCenterStatusText
    {
        get => _databaseCenterStatusText;
        private set => SetProperty(ref _databaseCenterStatusText, value);
    }

    public string DatabaseSummaryBadge => _dbSummary.Pure4DSamples > 0 && _dbSummary.LegacyBeamSamples > 0
        ? $"工程数据库 ({_dbSummary.Pure4DSamples}四维)"
        : (_dbSummary.TotalSamples > 0 ? $"工程数据库 ({_dbSummary.TotalSamples})" : "工程数据库");

    public string DbKpiTotalSamplesText => _dbSummary.Pure4DSamples > 0
        ? $"{_dbSummary.Pure4DSamples}"
        : $"{_dbSummary.TotalSamples}";
    public string DbKpiSamplesSubText => _dbSummary.Pure4DSamples > 0 && _dbSummary.LegacyBeamSamples > 0
        ? $"纯四维 {_dbSummary.Pure4DSamples} · 旧归档 {_dbSummary.LegacyBeamSamples}"
        : $"合规 {_dbSummary.CompliantSamples} · 超限 {_dbSummary.NonCompliantSamples}";
    public string DbKpiCacheHitText => $"{_dbSummary.CacheHitCount}";
    public string DbKpiCasesSubText => $"{_dbSummary.CaseCount} 案例 · {_dbSummary.TrajectoryCount} ReAct";
    public string DbKpiMapeText => _dbSummary.CalibrationLogCount > 0
        ? $"{_dbSummary.MeanLc2StressErrPct:0.0}% / {_dbSummary.MeanLc2DeflErrPct:0.0}%"
        : "待积累";
    public string DbKpiMapeSubText => _dbSummary.CalibrationLogCount > 0
        ? $"PI-GP 库外误差 ({_dbSummary.CalibrationLogCount}次)"
        : "实算后自动审计";
    public string DbKpiSeedMetaText =>
        $"基础库：{_dbSummary.MaterialCount}材质 · {_dbSummary.StandardSectionCount}国标型钢 · {_dbSummary.CadPartCount}CAD件 · 7国标(47项) · {_dbSummary.DbFileSizeKb:0.0}KB";

    public string DbSamplesCountHeader => _dbPure4DOnlyFilter && _dbSummary.Pure4DSamples > 0
        ? $"当前筛选命中 {DatabaseSampleRows.Count} 条纯净四维 FEA 真值（已隔离 {_dbSummary.LegacyBeamSamples} 条早期纯梁归档）"
        : $"当前筛选命中 {DatabaseSampleRows.Count} 条 FEA 实算样本（含历史纯梁归档）";

    private void InitializeDatabaseCenterCommands()
    {
        AttachDatabaseChangeSubscription();

        ToggleDatabaseCenterCommand = new RelayCommand(() =>
        {
            IsDatabaseCenterPanelExpanded = !IsDatabaseCenterPanelExpanded;
        });

        RefreshDatabaseCenterCommand = new RelayCommand(() =>
        {
            RefreshDatabaseCenterData();
            DatabaseCenterStatusText = $"已刷新：库内 {_dbSummary.TotalSamples} 条 FEA 样本、{_dbSummary.CaseCount} 个历史案例。";
        });

        SelectDatabaseSubTabCommand = new RelayCommand<string>(tab =>
        {
            if (!string.IsNullOrWhiteSpace(tab))
            {
                DatabaseCenterSubTab = tab;
            }
        });

        BackfillLocalAnsysRunsCommand = new AsyncRelayCommand(async () =>
        {
            await ExecuteBackfillLocalAnsysRunsAsync();
        }, () => !IsDatabaseCenterBusy);

        ExportDatabaseCsvCommand = new AsyncRelayCommand(async () =>
        {
            await ExecuteExportDatabaseCsvAsync();
        }, () => !IsDatabaseCenterBusy);

        ImportMaterialQuoteCsvCommand = new AsyncRelayCommand(async () =>
        {
            await ExecuteImportMaterialQuoteCsvAsync();
        }, () => !IsDatabaseCenterBusy);

        LoadDatabaseSampleToWorkbenchCommand = new RelayCommand<DatabaseSampleRowViewModel>(row =>
        {
            if (row is null) return;
            LoadSampleIntoWorkbenchAndOpen(row.Record, row.SchemeLabel);
        });

        DeleteDatabaseSampleCommand = new RelayCommand<DatabaseSampleRowViewModel>(row =>
        {
            if (row is null) return;
            if (ActiveEngineeringDatabase.DeleteFeaSample(row.Record.Id))
            {
                RefreshDatabaseCenterData();
                DatabaseCenterStatusText = $"已从样本库移除「{row.SchemeLabel}」。";
            }
        });

        LoadDatabaseCaseToWorkbenchCommand = new RelayCommand<DatabaseCaseRowViewModel>(row =>
        {
            if (row?.LinkedSample is null) return;
            LoadSampleIntoWorkbenchAndOpen(row.LinkedSample, row.Title);
        });

        SaveMaterialPriceToDbCommand = new RelayCommand<DatabaseMaterialRowViewModel>(row =>
        {
            if (row is null) return;
            if (!double.TryParse(row.UnitPriceText, NumberStyles.Float, CultureInfo.InvariantCulture, out var price) || price < 500 || price > 500000)
            {
                DatabaseCenterStatusText = $"⚠️ {row.Code} 单价无效（请输入 500~500000 元/吨）。";
                return;
            }

            double? fab = null;
            if (double.TryParse(row.FabMultText, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsedFab) && parsedFab >= 1.0 && parsedFab <= 3.5)
            {
                fab = parsedFab;
            }

            var ok = ActiveEngineeringDatabase.UpdateMaterialUnitPrice(row.Code, price, fab);
            if (ok)
            {
                RefreshDatabaseCasesAndMaterialsOnly();
                NotifyParameterWorkbenchChanged();
                DatabaseCenterStatusText = $"✅ 已更新 {row.Code} 参考单价为 ¥{price:0} 元/t（制造系数 {(fab ?? 2.35):0.00}），已同步生效于成本评估。";
                StatusMessage = DatabaseCenterStatusText;
            }
        });

        // Lightweight initial bootstrap: auto-seed calibration baseline on first run if DB has 0 samples
        try
        {
            var db = ActiveEngineeringDatabase;
            if (db.GetSummary().TotalSamples == 0)
            {
                EngineeringDatabaseBackfillService.BackfillCalibrationAndLocalRuns(db, includeLocalRuns: false);
            }
            _dbSummary = db.GetSummary();
            NotifyDatabaseSummaryChanged();
        }
        catch
        {
            // Never block startup on auxiliary DB
        }
    }

    public async Task<BackfillSummaryResult> ExecuteBackfillLocalAnsysRunsAsync(string? localRunsRootOverride = null)
    {
        IsDatabaseCenterBusy = true;
        DatabaseCenterStatusText = "正在扫描标定库与本机 ANSYS 实算目录并按参数指纹去重回填...";
        try
        {
            var db = ActiveEngineeringDatabase;
            var res = await Task.Run(() =>
                EngineeringDatabaseBackfillService.BackfillCalibrationAndLocalRuns(
                    db,
                    localAnsysRunsRoot: localRunsRootOverride,
                    includeLocalRuns: true));
            RefreshDatabaseCenterData();
            DatabaseCenterStatusText = "✅ " + res.Message;
            StatusMessage = res.Message;
            return res;
        }
        finally
        {
            IsDatabaseCenterBusy = false;
        }
    }

    public async Task<ResearchCsvExportResult> ExecuteExportDatabaseCsvAsync(string? outputDirectoryOverride = null)
    {
        IsDatabaseCenterBusy = true;
        DatabaseCenterStatusText = "正在导出 6 份工程数据台账 CSV（UTF-8 BOM，Excel 直开）...";
        try
        {
            var outDir = !string.IsNullOrWhiteSpace(outputDirectoryOverride)
                ? outputDirectoryOverride
                : Path.Combine(AppPaths.ReportsDirectory, $"engineering_ledger_csv_{DateTime.Now:yyyyMMdd_HHmmss}");
            var db = ActiveEngineeringDatabase;
            var res = await Task.Run(() => db.ExportResearchCsvPack(outDir));
            DatabaseCenterStatusText = $"✅ 已导出 {res.ExportedFiles.Count} 份工程数据台账（共 {res.TotalRowsExported} 行）至 {Path.GetFileName(res.OutputDirectory)}。";
            StatusMessage = DatabaseCenterStatusText;
            return res;
        }
        finally
        {
            IsDatabaseCenterBusy = false;
        }
    }

    public async Task<int> ExecuteImportMaterialQuoteCsvAsync(string? csvPathOverride = null)
    {
        string? csvPath = csvPathOverride;
        if (string.IsNullOrWhiteSpace(csvPath))
        {
            if (SelectMaterialQuoteCsvPathHandler is not null)
            {
                csvPath = SelectMaterialQuoteCsvPathHandler();
            }
            else
            {
                var dlg = new Microsoft.Win32.OpenFileDialog
                {
                    Title = "选择企业采购材质报价表 (CSV)",
                    Filter = "CSV 报价表 (*.csv)|*.csv|所有文件 (*.*)|*.*"
                };
                if (dlg.ShowDialog() == true)
                {
                    csvPath = dlg.FileName;
                }
            }
        }

        if (string.IsNullOrWhiteSpace(csvPath))
        {
            return 0;
        }

        IsDatabaseCenterBusy = true;
        try
        {
            var db = ActiveEngineeringDatabase;
            var (updated, _, summary) = await Task.Run(() => db.ImportMaterialPricesFromCsv(csvPath));
            RefreshDatabaseCasesAndMaterialsOnly();
            NotifyParameterWorkbenchChanged();
            DatabaseCenterStatusText = updated > 0 ? "✅ " + summary : "⚠️ " + summary;
            StatusMessage = DatabaseCenterStatusText;
            return updated;
        }
        finally
        {
            IsDatabaseCenterBusy = false;
        }
    }

    public void RefreshDatabaseCenterData()
    {
        try
        {
            var db = ActiveEngineeringDatabase;
            _dbSummary = db.GetSummary();
            NotifyDatabaseSummaryChanged();
            RefreshDatabaseSampleListOnly();
            RefreshDatabaseCasesAndMaterialsOnly();
        }
        catch (Exception ex)
        {
            DatabaseCenterStatusText = $"⚠️ 数据库读取异常：{ex.Message}";
        }
    }

    private void RefreshDatabaseSampleListOnly()
    {
        try
        {
            var db = ActiveEngineeringDatabase;
            var usePure4D = _dbPure4DOnlyFilter && _dbSummary.Pure4DSamples > 0;
            var samples = db.QuerySamples(new FeaSampleQueryFilter
            {
                MaterialFilter = _dbSelectedMaterialFilter,
                SourceKindFilter = _dbSelectedSourceFilter,
                CompliantOnly = _dbCompliantOnlyFilter,
                Pure4DOnly = usePure4D,
                SearchKeyword = _dbSearchKeyword,
                Limit = 120
            });

            DatabaseSampleRows.Clear();
            foreach (var s in samples)
            {
                // Cool Steel Gray + Engineering Steel Blue (#0F4C81) unified badges (zero purple/candy colors)
                var (srcText, srcBg, srcFg) = s.SourceKind switch
                {
                    "ansys_live" => ("实算入库", "#FFEFF6FF", "#FF0F4C81"),
                    "lhs_doe" => ("LHS采样", "#FFEFF6FF", "#FF1E3A8A"),
                    "ansys_backfill" => ("历史实算", "#FFF1F5F9", "#FF334155"),
                    _ => ("标定基准", "#FFF1F5F9", "#FF475569")
                };

                var costWan = s.EstimatedVehicleCostRmb > 100
                    ? $"约 ¥{s.EstimatedVehicleCostRmb / 10000.0:0.00}万"
                    : "—";
                var safeTag = s.OverturningK2 > 0.1
                    ? $"抗倾覆 K2={s.OverturningK2:0.00}"
                    : "静力标定";
                var lc7AuditDb = FiveDomainApdlVerificationService.EvaluateShellLc7(s);
                var lc7Max = lc7AuditDb.MaxStressMpa;
                var lc7Tag = lc7Max > 0.1
                    ? $" · LC7 {lc7Max:0.0} MPa"
                    : string.Empty;
                var failHint = string.Empty;
                if (!s.CompliancePassed)
                {
                    var verdict = (s.ComplianceVerdict ?? string.Empty).Trim();
                    if ((!s.ShellLc7Passed || (lc7AuditDb.HasShellModel && !lc7AuditDb.Passed)) && lc7Max > 0.1)
                        failHint = $"（LC7 {lc7AuditDb.VerdictSummary}）";
                    else if (!string.IsNullOrWhiteSpace(verdict) && verdict.Length <= 26)
                        failHint = $"（{verdict}）";
                    else if (s.Lc2DeflectionMm > VehicleMaterialCatalogService.ValidateAndResolveLimits(
                        s.TrussMaterialCode, s.PortalMaterialCode, s.GuardrailMaterialCode, s.PlateMaterialCode).CantileverTotalDeflectionLimitMm)
                        failHint = "（LC2悬臂挠度超限）";
                    else
                        failHint = "（触发规范红线）";
                }

                DatabaseSampleRows.Add(new DatabaseSampleRowViewModel
                {
                    Record = s,
                    SchemeLabel = EngineeringDatabaseBackfillService.FormatDisplaySampleTitle(s),
                    SourceBadge = srcText,
                    SourceBadgeBg = srcBg,
                    SourceBadgeFg = srcFg,
                    MaterialBadge = $"{s.TrussMaterialCode} / {s.PlateMaterialCode}",
                    ComplianceBadge = s.CompliancePassed ? "✅ 合规" : "⚠️ 超限",
                    ComplianceBadgeBg = s.CompliancePassed ? "#FFF0FDF4" : "#FFFEF2F2",
                    ComplianceBadgeFg = s.CompliancePassed ? "#FF15803D" : "#FFB91C1C",
                    SpecLine = s.CompactSpecLine,
                    MetricsLine = s.CompactMetricsLine,
                    CostAndSafetyLine = $"造价 {costWan} · {safeTag}{lc7Tag}{failHint}"
                });
            }

            OnPropertyChanged(nameof(DbSamplesCountHeader));
        }
        catch
        {
            // Ignore transient UI filter errors
        }
    }

    private void RefreshDatabaseCasesAndMaterialsOnly()
    {
        var db = ActiveEngineeringDatabase;
        var allSamples = db.QuerySamples(new FeaSampleQueryFilter { Limit = 300 })
            .ToDictionary(s => s.Id);
        var cases = db.QueryDesignCases(60);

        DatabaseCaseRows.Clear();
        foreach (var c in cases)
        {
            FeaSampleRecord? linked = null;
            if (c.FeaSampleId.HasValue)
            {
                allSamples.TryGetValue(c.FeaSampleId.Value, out linked);
            }

            DatabaseCaseRows.Add(new DatabaseCaseRowViewModel
            {
                CaseRecord = c,
                LinkedSample = linked,
                CaseCode = c.CaseCode,
                Title = c.Title,
                ReleaseBadge = c.IsOfficialRelease ? "🏆 已定型发布" : $"📌 CBR 案例 ({c.GatesPassedCount}/5闸门)",
                ReleaseBadgeBg = c.IsOfficialRelease ? "#FFF0FDF4" : "#FFEFF6FF",
                ReleaseBadgeFg = c.IsOfficialRelease ? "#FF15803D" : "#FF0F4C81",
                SceneTags = string.IsNullOrWhiteSpace(c.SceneTags) ? "通用工况" : c.SceneTags,
                MetricsPreview = linked is not null ? linked.CompactMetricsLine : "暂无关联 FEA 样本",
                Notes = string.IsNullOrWhiteSpace(c.Notes) ? "来自本地历史工程经验案例库。" : c.Notes
            });
        }

        var mats = db.QueryMaterialRowsWithMeta();
        DatabaseMaterialRows.Clear();
        foreach (var (m, srcKind, dateText) in mats)
        {
            var (fLabel, fBg, fFg) = m.IsAluminum
                ? ("铝合金", "#FFEFF6FF", "#FF0F4C81")
                : m.IsStainlessSteel
                    ? ("不锈钢", "#FFF1F5F9", "#FF334155")
                    : ("结构钢", "#FFF1F5F9", "#FF334155");

            var srcLabel = srcKind switch
            {
                "quote_csv_import" => "采购报价导入",
                "user_price_edit" => "人工维护报价",
                "ai_lookup" => "AI查材参考",
                _ => "基准参考价"
            };

            DatabaseMaterialRows.Add(new DatabaseMaterialRowViewModel
            {
                Code = m.Code,
                DisplayName = m.DisplayName,
                FamilyBadge = fLabel,
                FamilyBadgeBg = fBg,
                FamilyBadgeFg = fFg,
                MechanicalLine = $"E={m.ElasticModulusMpa / 1000.0:0}GPa · ρ={m.DensityKgPerM3:0} · 组合A许用 {m.AllowableComboAMpa:0.#} MPa",
                PriceMetaText = $"{srcLabel} · 更新 {dateText}",
                UnitPriceText = m.EffectiveUnitPriceRmbPerTonne.ToString("0", CultureInfo.InvariantCulture),
                FabMultText = m.EffectiveFabricationMultiplier.ToString("0.00", CultureInfo.InvariantCulture)
            });
        }
    }

    private void LoadSampleIntoWorkbenchAndOpen(FeaSampleRecord sample, string label)
    {
        if (ActiveProject is { } proj)
        {
            var target = sample.ToParameterTarget();
            var corrText = sample.CorrosionLevel switch
            {
                CorrosionEnvironmentLevel.Mild => "Mild",
                CorrosionEnvironmentLevel.Severe => "Severe",
                _ => "Moderate"
            };
            var loadedState = FiveDomainStateRecord.FromParameterTarget(target, $"数据库载入({label})", corrText, sample.FatigueWorkClass);
            proj.FiveDomainState.TrussMaterialCode = loadedState.TrussMaterialCode;
            proj.FiveDomainState.PortalMaterialCode = loadedState.PortalMaterialCode;
            proj.FiveDomainState.GuardrailMaterialCode = loadedState.GuardrailMaterialCode;
            proj.FiveDomainState.PlateMaterialCode = loadedState.PlateMaterialCode;
            proj.FiveDomainState.PlateMatRatio = loadedState.PlateMatRatio;
            SyncMaterialDraftFromActiveProject();
            IsParameterWorkbenchExpanded = true;
            LoadDraftFromState(loadedState);
            StatusMessage = $"✅ 已从工程数据库载入「{label}」全套 8 域参数与材质至规格工作台，可直接微调或送 ANSYS 复核。";
        }
        else
        {
            StatusMessage = "请先在左侧选择或新建一个项目方案，再载入数据库样本参数。";
        }
    }

    private void AttachDatabaseChangeSubscription()
    {
        var current = ActiveEngineeringDatabase;
        if (ReferenceEquals(_subscribedEngineeringDb, current))
        {
            return;
        }

        if (_subscribedEngineeringDb is not null)
        {
            _subscribedEngineeringDb.DataChanged -= OnEngineeringDatabaseDataChanged;
        }

        _subscribedEngineeringDb = current;
        _subscribedEngineeringDb.DataChanged += OnEngineeringDatabaseDataChanged;
    }

    private void OnEngineeringDatabaseDataChanged()
    {
        if (Interlocked.Exchange(ref _dbAutoRefreshScheduled, 1) != 0)
        {
            return;
        }

        void ApplyRefresh()
        {
            Interlocked.Exchange(ref _dbAutoRefreshScheduled, 0);
            try
            {
                if (_isDatabaseCenterPanelExpanded)
                {
                    RefreshDatabaseCenterData();
                }
                else
                {
                    _dbSummary = ActiveEngineeringDatabase.GetSummary();
                    NotifyDatabaseSummaryChanged();
                }
            }
            catch
            {
                // Keep UI responsive even if database is momentarily busy.
            }
        }

        var dispatcher = System.Windows.Application.Current?.Dispatcher;
        if (dispatcher is not null && !dispatcher.HasShutdownStarted && !dispatcher.HasShutdownFinished)
        {
            dispatcher.BeginInvoke(System.Windows.Threading.DispatcherPriority.Background, (Action)ApplyRefresh);
        }
        else
        {
            ApplyRefresh();
        }
    }

    private void NotifyDatabaseSummaryChanged()
    {
        OnPropertyChanged(nameof(DatabaseSummaryBadge));
        OnPropertyChanged(nameof(DbKpiTotalSamplesText));
        OnPropertyChanged(nameof(DbKpiSamplesSubText));
        OnPropertyChanged(nameof(DbKpiCacheHitText));
        OnPropertyChanged(nameof(DbKpiCasesSubText));
        OnPropertyChanged(nameof(DbKpiMapeText));
        OnPropertyChanged(nameof(DbKpiMapeSubText));
        OnPropertyChanged(nameof(DbKpiSeedMetaText));
    }
}
