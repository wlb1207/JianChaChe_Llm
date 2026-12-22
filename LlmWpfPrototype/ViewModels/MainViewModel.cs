using System.Collections.ObjectModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Threading;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Design;
using LlmWpfPrototype.Services.Project;
using LlmWpfPrototype.Services.Knowledge;
using LlmWpfPrototype.Services.Simulation;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel : ObservableObject
{
    private enum AssistantWorkflowStage
    {
        None,
        ModelNotOpened,
        ModelOpenedIdle,
        ModificationSucceededUnsaved,
        ModificationFailed,
        CleanupConfirmationPending,
        VisibleWindowCloseConfirmationPending,
        Saved
    }

    [Flags]
    private enum ModifiedDimensionKind
    {
        None = 0,
        SectionSize = 1,
        WallThickness = 2
    }

    private enum TrussRegion
    {
        Unknown,
        UpperTruss,
        LowerTruss,
        Both
    }

    private enum PendingModificationKind
    {
        Unknown,
        SectionSize,
        SectionAndWallThickness,
        WallThickness
    }

    private enum UserIntentKind
    {
        Greeting,
        CapabilityQuestion,
        NextStepQuery,
        OpenModelCommand,
        ClearModificationCommand,
        AmbiguousModificationCommand,
        Unknown
    }

    private const string StatusWaitingInput = "待输入";
    private const string StatusPendingConfirmation = "待确认";
    private const string StatusGenerating = "生成中";
    private const string StatusCompleted = "已完成";
    private const string StatusFailed = "失败";
    private const string LogCategoryAll = "全部";
    private const int MaxConversationHistoryMessages = ConversationMemoryStore.DefaultMaxMainMessages;
    private const int PendingModificationTimeoutMinutes = 5;

    private const string LogLevelAll = "全部";
    private const string LogActionAll = "全部动作";
    private static readonly Regex DeterministicSectionSpecRegex = new(
        @"(?<width>\d+(?:\.\d+)?)\s*[xX×*]\s*(?<height>\d+(?:\.\d+)?)\s*(?:[xX×*]\s*(?<thickness>\d+(?:\.\d+)?))?\s*(?:mm)?",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex DeterministicThicknessRegex = new(
        @"壁厚(?:改成|改为|调整为|采用)?\s*(?<value>\d+(?:\.\d+)?)\s*(?:mm)?",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);
    private static readonly Regex PendingSectionSpecRegex = new(
        @"^\s*(?:改成|改为|调整为|变成)?\s*(?<width>\d+(?:\.\d+)?)\s*(?:[xX×*]|\s+)\s*(?<height>\d+(?:\.\d+)?)\s*(?:(?:[xX×*]|\s+)\s*(?<thickness>\d+(?:\.\d+)?))?\s*(?:mm)?\s*$",
        RegexOptions.Compiled | RegexOptions.CultureInvariant);

    private readonly ILlmService _llmService;
    internal ILlmService SectionModel => _llmService;
    private readonly ParameterDictionaryService _parameterDictionaryService;
    private readonly ApdlReplacementService _apdlReplacementService;
    private readonly ISolidWorksService _solidWorksService;
    private readonly CommandDispatcher _commandDispatcher;
    private readonly ModelWorkspaceManager _workspaceManager;
    private readonly TrussChordSectionConfigService _trussChordSectionConfigService;
    private readonly EditableTrussMemberCatalogService _editableTrussMemberCatalogService;
    private readonly DimensionScanCatalogService _dimensionScanCatalogService;
    private readonly TrussParameterMappingRecommendationService _trussParameterMappingRecommendationService;
    private readonly TrussMemberCommandParser _trussMemberCommandParser;
    private readonly StringBuilder _logBuilder = new();
    private readonly AsyncRelayCommand _primaryActionCommand;
    private readonly AsyncRelayCommand _clearConversationCommand;
    private readonly AsyncRelayCommand _reparseCommand;
    private readonly AsyncRelayCommand _toggleAdvancedDebugCommand;
    private readonly AsyncRelayCommand _generateApdlCommand;
    private readonly AsyncRelayCommand _openApdlOutputFileCommand;
    private readonly AsyncRelayCommand _refreshMappingOptionsCommand;
    private readonly AsyncRelayCommand _applyRecommendedMappingsCommand;
    private readonly AsyncRelayCommand _validateParameterMappingsCommand;
    private readonly AsyncRelayCommand _saveParameterMappingsCommand;
    private readonly AsyncRelayCommand _openDimensionScanCsvCommand;
    private readonly AsyncRelayCommand _openEditableTrussMembersConfigCommand;
    private readonly AsyncRelayCommand _clearLogsCommand;
    private readonly AsyncRelayCommand _exportLogsCommand;
    private readonly AsyncRelayCommand _copyCurrentLogsCommand;
    private readonly AsyncRelayCommand _openLogFileCommand;
    private readonly AsyncRelayCommand _showErrorsOnlyCommand;
    private readonly AsyncRelayCommand _testLlmConnectionCommand;
    private readonly LlmOptions _options;
    private readonly string _logFilePath = Path.Combine(AppPaths.LogsDirectory, "app.log");
    private readonly ConversationMemoryStore _memoryStore = new();

    private string _selectedLogLevel = LogLevelAll;
    private string _selectedLogAction = LogActionAll;
    private bool _isLogAutoScrollEnabled = true;
    private string _userInput = string.Empty;
    private string _jsonOutput = string.Empty;
    private string _logs = string.Empty;
    private string _statusMessage = "等待输入设计需求。";
    private string _apdlPreviewContent = "尚未生成 APDL 修改文件。";
    private string _apdlOutputPath = "输出文件路径：尚未生成";
    private string _designStatus = StatusWaitingInput;
    private string _llmRuntimeStatus = "离线";
    private string _lastSubmittedInput = string.Empty;
    private string _selectedLogCategory = LogCategoryAll;
    private string _logSearchKeyword = string.Empty;
    private string? _lastLogExportDirectory;
    private string _dimensionScanSummary = "当前还没有可用的尺寸扫描结果。";
    private string _mappingGuideText = "当前可编辑参数已根据固定配置完成映射，可直接修改尺寸。";
    private string _mappingValidationSummary = "尚未验证映射。";
    private string? _latestApdlOutputFilePath;
    private bool _isAdvancedDebugExpanded;
    private bool _isGeneratingModel;
    private bool _lastDispatchHandled;
    private bool _lastDispatchSuppressDefaultReply;
    private bool _lastDispatchSucceeded;
    private bool _lastExecutableActionSucceeded;
    private bool _hasQueriedEditableParameters;
    private bool _pendingResetWorkspaceConfirmation;
    private AssistantWorkflowStage _workflowStage = AssistantWorkflowStage.None;
    private string _lastSuccessfulActionSummary = string.Empty;
    private string _lastModifiedParameterSummary = string.Empty;
    private bool _hasUnsavedModelChanges;
    private TrussRegion _lastModifiedRegion = TrussRegion.Unknown;
    private bool _hasModifiedUpperTruss;
    private bool _hasModifiedLowerTruss;
    private ModifiedDimensionKind _lastModifiedDimensionKind = ModifiedDimensionKind.None;
    private bool _hasModifiedSectionSize;
    private bool _hasModifiedWallThickness;
    private int _conversationTurn;
    private PendingModificationContext? _pendingModificationContext;
    private sealed record ReplyOnlyIntentContext(
        UserIntentKind Intent,
        string IntentLabel,
        string? FallbackReply = null);

    public MainViewModel(
        ILlmService llmService,
        ParameterDictionaryService parameterDictionaryService,
        ApdlReplacementService apdlReplacementService,
        ISolidWorksService solidWorksService,
        CommandDispatcher commandDispatcher,
        ModelWorkspaceManager workspaceManager,
        LlmOptions options,
        TrussChordSectionConfigService trussChordSectionConfigService,
        EditableTrussMemberCatalogService editableTrussMemberCatalogService,
        DimensionScanCatalogService dimensionScanCatalogService,
        TrussParameterMappingRecommendationService trussParameterMappingRecommendationService,
        TrussMemberCommandParser trussMemberCommandParser,
        SimulationOptions? simulationOptions = null,
        Action<string>? startAnsysLauncher = null,
        DesignProjectStoreService? projectStore = null)
    {
        _llmService = llmService;
        _parameterDictionaryService = parameterDictionaryService;
        _apdlReplacementService = apdlReplacementService;
        _solidWorksService = solidWorksService;
        _commandDispatcher = commandDispatcher;
        _workspaceManager = workspaceManager;
        _options = options;
        _trussChordSectionConfigService = trussChordSectionConfigService;
        _editableTrussMemberCatalogService = editableTrussMemberCatalogService;
        _dimensionScanCatalogService = dimensionScanCatalogService;
        _trussParameterMappingRecommendationService = trussParameterMappingRecommendationService;
        _trussMemberCommandParser = trussMemberCommandParser;
        _simulationOptions = simulationOptions ?? new SimulationOptions();
        _startAnsysLauncher = startAnsysLauncher ?? StartAnsysLauncher;
        _llmRuntimeStatus = string.Equals(_options.Mode, "Mock", StringComparison.OrdinalIgnoreCase)
            ? "离线模拟"
            : "连接中...";
        _llmStatusTooltip = string.Equals(_options.Mode, "Mock", StringComparison.OrdinalIgnoreCase)
            ? "当前为本地模拟模式（不访问云端模型）"
            : "正在检测 ChatGPT 服务连通性...";
        _llmService.DiagnosticLogEmitted += message => AppendLog(message, source: "LlmService");

        ChatMessages = new ObservableCollection<ChatMessage>();
        Parameters = new ObservableCollection<ParameterItem>();
        MissingItems = new ObservableCollection<string>();
        LogEntries = new ObservableCollection<LogEntryItem>();
        LogLevels = new ObservableCollection<string> { LogLevelAll, "Info", "Warning", "Error", "AI", "SolidWorks", "Workspace", "Action", "JSON", "Mapping" };
        LogCategories = new ObservableCollection<string> { LogCategoryAll };
        LogActions = new ObservableCollection<string> { LogActionAll };
        EditableTrussMemberMappings = new ObservableCollection<EditableTrussMemberMappingItemViewModel>();

        _primaryActionCommand = new AsyncRelayCommand(HandlePrimaryActionAsync, CanExecutePrimaryAction, allowConcurrentExecution: true);
        _primaryActionCommand.CanExecuteChanged += (_, _) => NotifyUiBusyAndConfirmationChanged();
        ChatMessages.CollectionChanged += (_, _) => NotifyWelcomeVisibilityChanged();
        _clearConversationCommand = new AsyncRelayCommand(ClearConversationAsync, () => !IsCurrentConversationBusy && !IsCadExclusiveOperationRunning);
        _reparseCommand = new AsyncRelayCommand(ReparseAsync, CanReparse);
        _toggleAdvancedDebugCommand = new AsyncRelayCommand(ToggleAdvancedDebugAsync);
        _generateApdlCommand = new AsyncRelayCommand(GenerateApdlAsync, CanGenerateApdl);
        _openApdlOutputFileCommand = new AsyncRelayCommand(OpenApdlOutputFileAsync, CanOpenApdlOutputFile);
        _refreshMappingOptionsCommand = new AsyncRelayCommand(RefreshMappingOptionsAsync);
        _applyRecommendedMappingsCommand = new AsyncRelayCommand(ApplyRecommendedMappingsAsync, CanApplyRecommendedMappings);
        _validateParameterMappingsCommand = new AsyncRelayCommand(ValidateParameterMappingsAsync, CanValidateParameterMappings);
        _saveParameterMappingsCommand = new AsyncRelayCommand(SaveParameterMappingsAsync, CanSaveParameterMappings);
        _openDimensionScanCsvCommand = new AsyncRelayCommand(OpenDimensionScanCsvAsync, CanOpenDimensionScanCsv);
        _openEditableTrussMembersConfigCommand = new AsyncRelayCommand(OpenEditableTrussMembersConfigAsync, CanOpenEditableTrussMembersConfig);
        _clearLogsCommand = new AsyncRelayCommand(ClearLogsAsync);
        _exportLogsCommand = new AsyncRelayCommand(ExportLogsAsync, CanOperateOnLogs);
        _copyCurrentLogsCommand = new AsyncRelayCommand(CopyCurrentLogsAsync, CanOperateOnLogs);
        _openLogFileCommand = new AsyncRelayCommand(OpenLogFileAsync, CanOpenLogFile);
        _showErrorsOnlyCommand = new AsyncRelayCommand(ShowErrorsOnlyAsync, CanOperateOnLogs);
        _testLlmConnectionCommand = new AsyncRelayCommand(TestLlmConnectionAsync);

        PrimaryActionCommand = _primaryActionCommand;
        ClearConversationCommand = _clearConversationCommand;
        ReparseCommand = _reparseCommand;
        ToggleAdvancedDebugCommand = _toggleAdvancedDebugCommand;
        GenerateApdlCommand = _generateApdlCommand;
        OpenApdlOutputFileCommand = _openApdlOutputFileCommand;
        RefreshMappingOptionsCommand = _refreshMappingOptionsCommand;
        ApplyRecommendedMappingsCommand = _applyRecommendedMappingsCommand;
        ValidateParameterMappingsCommand = _validateParameterMappingsCommand;
        SaveParameterMappingsCommand = _saveParameterMappingsCommand;
        OpenDimensionScanCsvCommand = _openDimensionScanCsvCommand;
        OpenEditableTrussMembersConfigCommand = _openEditableTrussMembersConfigCommand;
        ClearLogsCommand = _clearLogsCommand;
        ExportLogsCommand = _exportLogsCommand;
        CopyCurrentLogsCommand = _copyCurrentLogsCommand;
        OpenLogFileCommand = _openLogFileCommand;
        ShowErrorsOnlyCommand = _showErrorsOnlyCommand;
        TestLlmConnectionCommand = _testLlmConnectionCommand;
        InitializeImageInputCommands();
        InitializeMessageActionCommands();
        InitializeQuoteAndSideChatCommands();

        LoadMappingItems();
        RefreshScanState();

        AppendGlobalDiagnosticLogOnly($"已加载配置：Mode={_options.Mode}，Provider={_options.Provider}，Model={_options.Model}，ApiBaseUrl={_options.ApiBaseUrl}");
        AppendGlobalDiagnosticLogOnly($"参数字典路径：{_parameterDictionaryService.GetDictionaryPath()}");
        AppendGlobalDiagnosticLogOnly($"桁架弦杆截面参数配置路径：{_trussChordSectionConfigService.GetConfigPath()}");
        AppendGlobalDiagnosticLogOnly($"可编辑桁架弦杆配置路径：{_editableTrussMemberCatalogService.GetConfigPath()}");
        AppendGlobalDiagnosticLogOnly($"尺寸扫描结果路径：{_dimensionScanCatalogService.JsonPath}");
        AppendGlobalDiagnosticLogOnly("[VersionMarker] MainViewModel next-step guidance v5 loaded");
        AppendGlobalDiagnosticLogOnly("[VersionMarker] LinkedRedTubeCompensation runtime v1 loaded");
        AppendGlobalDiagnosticLogOnly("[VersionMarker] DeterministicLowerTrussGuard runtime v1 loaded");
        AppendGlobalDiagnosticLogOnly("[VersionMarker] UnifiedChatOrchestrator runtime v2 loaded");
        InitializeProjectManagement(projectStore);
        InitializeDatabaseCenterCommands();
        InitializeCrossSectionCommands();
        InitializeDesignCanvas();
    }

    public Func<string, string, string?>? SelectLogExportPathHandler { get; set; }

    public Func<string, Task<bool>>? ClipboardWriterOverride { get; set; }

    public string CurrentLogScopeSummary =>
        ActiveProject is { } active && _activeConversation is { } conv
            ? $"当前对话：{active.Name} / {conv.Title}（{LogEntries.Count} 条）"
            : LogEntries.Count > 0
                ? $"当前会话日志（{LogEntries.Count} 条）"
                : "当前无活动对话（系统级日志记录于 app.log）";

    public ObservableCollection<ChatMessage> ChatMessages { get; }

    public ObservableCollection<ParameterItem> Parameters { get; }

    public ObservableCollection<string> MissingItems { get; }

    public ObservableCollection<LogEntryItem> LogEntries { get; }

    public ObservableCollection<string> LogLevels { get; }

    public ObservableCollection<string> LogCategories { get; }

    public ObservableCollection<string> LogActions { get; }

    public ObservableCollection<EditableTrussMemberMappingItemViewModel> EditableTrussMemberMappings { get; }

    public AsyncRelayCommand PrimaryActionCommand { get; }

    public AsyncRelayCommand ClearConversationCommand { get; }

    public AsyncRelayCommand ReparseCommand { get; }

    public AsyncRelayCommand ToggleAdvancedDebugCommand { get; }

    public AsyncRelayCommand GenerateApdlCommand { get; }

    public AsyncRelayCommand OpenApdlOutputFileCommand { get; }

    public AsyncRelayCommand RefreshMappingOptionsCommand { get; }

    public AsyncRelayCommand ApplyRecommendedMappingsCommand { get; }

    public AsyncRelayCommand ValidateParameterMappingsCommand { get; }

    public AsyncRelayCommand SaveParameterMappingsCommand { get; }

    public AsyncRelayCommand OpenDimensionScanCsvCommand { get; }

    public AsyncRelayCommand OpenEditableTrussMembersConfigCommand { get; }

    public AsyncRelayCommand ClearLogsCommand { get; }

    public AsyncRelayCommand ExportLogsCommand { get; }

    public AsyncRelayCommand CopyCurrentLogsCommand { get; }

    public AsyncRelayCommand OpenLogFileCommand { get; }

    public AsyncRelayCommand ShowErrorsOnlyCommand { get; }

    public AsyncRelayCommand TestLlmConnectionCommand { get; }

    public string UserInput
    {
        get => _userInput;
        set
        {
            if (SetProperty(ref _userInput, value))
            {
                SaveDraftInputIfReady();
                RefreshActionState();
            }
        }
    }

    public string JsonOutput
    {
        get => _jsonOutput;
        private set => SetProperty(ref _jsonOutput, value);
    }

    public string Logs
    {
        get => _logs;
        private set => SetProperty(ref _logs, value);
    }

    public string StatusMessage
    {
        get => _statusMessage;
        private set
        {
            if (SetProperty(ref _statusMessage, value))
            {
                OnPropertyChanged(nameof(BusyBannerText));
            }
        }
    }

    public string ApdlPreviewContent
    {
        get => _apdlPreviewContent;
        private set => SetProperty(ref _apdlPreviewContent, value);
    }

    public string ApdlOutputPath
    {
        get => _apdlOutputPath;
        private set => SetProperty(ref _apdlOutputPath, value);
    }

    public bool IsAdvancedDebugExpanded
    {
        get => _isAdvancedDebugExpanded;
        set
        {
            if (SetProperty(ref _isAdvancedDebugExpanded, value))
            {
                OnPropertyChanged(nameof(AdvancedDebugButtonText));
            }
        }
    }

    public string DesignStatus
    {
        get => _designStatus;
        private set
        {
            if (SetProperty(ref _designStatus, value))
            {
                OnPropertyChanged(nameof(CurrentStatusText));
                OnPropertyChanged(nameof(GenerationHint));
                RefreshActionState();
            }
        }
    }

    public string LlmConfigSummary =>
        $"ChatGPT / {_llmRuntimeStatus}";

    public string GptStatusSummary =>
        $"ChatGPT / {_llmRuntimeStatus}";

    public string DesignModelType => "桥梁检查车";

    public string CurrentStatusText => DesignStatus;

    public string GenerationHint => DesignStatus == StatusPendingConfirmation
        ? (HasExecutableMappings() ? "可以生成模型" : "已识别参数，当前仅完成参数解析")
        : MissingItems.Count > 0
            ? "仍有参数缺失，需要继续补充"
            : "等待识别设计参数";

    public string MissingItemsSummary => MissingItems.Count > 0
        ? string.Join("。", MissingItems)
        : "无";

    public string OverallTargetSummary
    {
        get
        {
            var hasSolidWorks = Parameters.Any(parameter => parameter.Targets.Any(target => target.Contains("solidworks", StringComparison.OrdinalIgnoreCase)));
            var hasApdl = Parameters.Any(parameter => parameter.Targets.Any(target => target.Contains("apdl", StringComparison.OrdinalIgnoreCase) || target.Contains("mapdl", StringComparison.OrdinalIgnoreCase)));

            return (hasSolidWorks, hasApdl) switch
            {
                (true, true) => "SolidWorks / APDL",
                (true, false) => "SolidWorks",
                (false, true) => "APDL",
                _ => "待识别"
            };
        }
    }

    public string PrimaryActionText
    {
        get
        {
            if (_isGeneratingModel)
            {
                return "生成中...";
            }

            if (IsSimulationEntryInput(UserInput))
                return "发送";

            if (HasAnyPendingCadPlan)
            {
                return string.IsNullOrWhiteSpace(UserInput) ? "确认修改" : "发送";
            }

            if (DesignStatus != StatusPendingConfirmation)
            {
                return "发送";
            }

            return HasExecutableMappings()
                ? "确认并生成 SolidWorks 模型"
                : "确认参数";
        }
    }

    public string AdvancedDebugButtonText => IsAdvancedDebugExpanded ? "收起高级调试" : "高级调试";

    public string TrussChordSectionConfigPreview => _trussChordSectionConfigService.GetPreviewText();

    public string EditableTrussMembersConfigPreview => _editableTrussMemberCatalogService.GetPreviewText();

    public string SelectedLogCategory
    {
        get => _selectedLogCategory;
        set
        {
            if (SetProperty(ref _selectedLogCategory, value))
            {
                UpdateFilteredLogs();
            }
        }
    }

    public string SelectedLogLevel
    {
        get => _selectedLogLevel;
        set
        {
            if (SetProperty(ref _selectedLogLevel, value))
            {
                UpdateFilteredLogs();
            }
        }
    }

    public string SelectedLogAction
    {
        get => _selectedLogAction;
        set
        {
            if (SetProperty(ref _selectedLogAction, value))
            {
                UpdateFilteredLogs();
            }
        }
    }

    public string LogSearchKeyword
    {
        get => _logSearchKeyword;
        set
        {
            if (SetProperty(ref _logSearchKeyword, value))
            {
                UpdateFilteredLogs();
            }
        }
    }

    public bool IsLogAutoScrollEnabled
    {
        get => _isLogAutoScrollEnabled;
        set => SetProperty(ref _isLogAutoScrollEnabled, value);
    }

    public string DimensionScanSummary
    {
        get => _dimensionScanSummary;
        private set => SetProperty(ref _dimensionScanSummary, value);
    }

    public string MappingGuideText
    {
        get => _mappingGuideText;
        private set => SetProperty(ref _mappingGuideText, value);
    }

    public string MappingValidationSummary
    {
        get => _mappingValidationSummary;
        private set => SetProperty(ref _mappingValidationSummary, value);
    }

    public bool HasDimensionScanResult => _dimensionScanCatalogService.HasLatestScanResult();

    private bool CanExecutePrimaryAction()
    {
        if (IsCurrentConversationBusy || IsCadExclusiveOperationRunning)
        {
            return false;
        }

        if (HasPendingImages || HasPendingQuote)
        {
            return true;
        }

        if (IsSimulationEntryInput(UserInput))
            return true;

        if (DesignStatus == StatusPendingConfirmation)
        {
            return Parameters.Any() || _pendingFiveDomainCadPlan is not null || (_pendingBusinessPlan is not null && !string.IsNullOrWhiteSpace(UserInput));
        }

        return !string.IsNullOrWhiteSpace(UserInput);
    }

    private bool CanReparse()
    {
        return !IsCurrentConversationBusy && !IsCadExclusiveOperationRunning && !HasAnyPendingCadPlan &&
               ChatMessages.Count > 0 && !IsSimulationEntryInput(UserInput);
    }

    private bool CanGenerateApdl()
    {
        return Parameters.Any(parameter =>
            string.Equals(parameter.MappingStatus, "OK", StringComparison.OrdinalIgnoreCase) &&
            parameter.ApdlReplacements.Count > 0);
    }

    private bool CanOpenApdlOutputFile()
    {
        return !string.IsNullOrWhiteSpace(_latestApdlOutputFilePath) && File.Exists(_latestApdlOutputFilePath);
    }

    private bool CanOpenDimensionScanCsv()
    {
        return File.Exists(_dimensionScanCatalogService.CsvPath);
    }

    private bool CanOpenEditableTrussMembersConfig()
    {
        return File.Exists(_editableTrussMemberCatalogService.GetConfigPath());
    }

    private bool CanApplyRecommendedMappings()
    {
        return EditableTrussMemberMappings.Count > 0 && HasDimensionScanResult;
    }

    private bool CanValidateParameterMappings()
    {
        return EditableTrussMemberMappings.Count > 0 && HasDimensionScanResult;
    }

    private bool CanSaveParameterMappings()
    {
        return EditableTrussMemberMappings.Count > 0 && HasDimensionScanResult;
    }

    private static bool IsExplicitManualTrussMappingIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("手动配置桁架参数映射", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("打开桁架参数映射向导", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("配置上弦杆尺寸", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("配置下弦杆尺寸", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("我要手动选择尺寸", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("从扫描结果里选择尺寸", StringComparison.OrdinalIgnoreCase);
    }

    private bool CanOperateOnLogs()
    {
        return LogEntries.Count > 0;
    }

    private bool CanOpenLogFile()
    {
        return File.Exists(_logFilePath);
    }

    private async Task HandlePrimaryActionAsync()
    {
        try
        {
            if (IsSimulationEntryInput(UserInput))
            {
                await SendUserMessageAsync();
                return;
            }

            if (DesignStatus == StatusPendingConfirmation)
            {
                if (HasAnyPendingCadPlan)
                {
                    if (!string.IsNullOrWhiteSpace(UserInput) || HasPendingImages || HasPendingQuote)
                    {
                        await SendUserMessageAsync();
                        return;
                    }

                    if (_pendingFiveDomainCadPlan is not null)
                    {
                        await ExecuteConfirmedFiveDomainCadPlanAsync();
                    }
                    else
                    {
                        await ExecuteConfirmedBusinessPlanAsync();
                    }
                    return;
                }

                if (_lastExecutableActionSucceeded && _lastDispatchHandled && _lastDispatchSuppressDefaultReply)
                {
                    AppendLog("[Dispatch] HandlePrimaryActionAsync 检测到上一轮命令已真实执行成功，跳过旧 fallback。");
                    DesignStatus = StatusCompleted;
                    StatusMessage = "上一轮模型修改已完成。";
                    RefreshSummaryProperties();
                    RefreshActionState();
                    return;
                }

                if (!HasExecutableMappings())
                {
                    DesignStatus = StatusWaitingInput;
                    StatusMessage = "等待输入设计需求或模型修改指令。";
                    RefreshSummaryProperties();
                    RefreshActionState();
                    return;
                }

                await GenerateMainFlowAsync();
                return;
            }

            await SendUserMessageAsync();
        }
        finally
        {
            SaveActiveConversationLogsSnapshot();
        }
    }

    private Task SendUserMessageAsync() => SendUserMessageCoreAsync();

    private static string MainChatBody(string message)
    {
        // Withdraw and retry restore the rendered user message without a
        // pending quote chip. Accept only the body after the quoted lines.
        var body = message.AsSpan().Trim();
        while (body.StartsWith("> **引用内容**", StringComparison.Ordinal))
        {
            do
            {
                var end = body.IndexOf('\n');
                if (end < 0) return "请解释引用内容对当前方案的含义。";
                body = body[(end + 1)..];
            }
            while (body.StartsWith(">", StringComparison.Ordinal));
            body = body.TrimStart();
            if (body.IsEmpty) return "请解释引用内容对当前方案的含义。";
        }
        return body.ToString();
    }

    private async Task SendUserMessageCoreAsync(
        string? overrideUserDisplayText = null,
        string? overrideLlmPrompt = null,
        bool forceVisionReplyOnly = false)
    {
        var rawTypedInput = (UserInput ?? string.Empty).Trim();
        var attachedImages = PendingImageAttachments.ToList();
        var hasImages = attachedImages.Count > 0;
        string input;
        string? quoteTitleSeed = null;
        if (overrideUserDisplayText is not null)
        {
            input = overrideUserDisplayText.Trim();
        }
        else if (TryConsumePendingQuoteIntoInput(rawTypedInput, out var quotedComposed, out var titleFromQuote))
        {
            input = quotedComposed;
            quoteTitleSeed = titleFromQuote;
        }
        else
        {
            input = rawTypedInput;
        }

        // Quoted text is display context only. Executable routes inspect only
        // the newly typed body so quoted words cannot launch local engines.
        var effectiveUserText = !string.IsNullOrWhiteSpace(quoteTitleSeed) ? rawTypedInput : input;
        effectiveUserText = MainChatBody(effectiveUserText);

        if (!string.IsNullOrWhiteSpace(quoteTitleSeed) && effectiveUserText.Length == 0)
            effectiveUserText = "请解释引用内容对当前方案的含义。";
        if (!hasImages && string.IsNullOrWhiteSpace(effectiveUserText))
        {
            return;
        }

        await EnsureActiveProjectForIncomingMessageAsync();
        if (hasImages)
        {
            ClearPendingImageAttachments();
        }

        AddUserMessage(input, attachedImages);
        var autoTitleSeed = !string.IsNullOrWhiteSpace(quoteTitleSeed)
            ? quoteTitleSeed
            : (!string.IsNullOrWhiteSpace(input)
                ? input
                : (hasImages ? $"[图片识别] {attachedImages[0].FileName}" : string.Empty));
        PersistActiveConversationSnapshot(autoTitleSeed);
        if (!hasImages && IsSimulationChatCommand(effectiveUserText))
        {
            UserInput = string.Empty;
            await HandleSimulationChatAsync(effectiveUserText);
            return;
        }

        _lastSubmittedInput = effectiveUserText;
        UserInput = string.Empty;

        if (!hasImages && IsBusinessConfirmationText(effectiveUserText))
        {
            if (_pendingFiveDomainCadPlan is not null)
            {
                AppendLog("[Confirmation] FiveDomainChatConfirmationCommand=True");
                await ExecuteConfirmedFiveDomainCadPlanAsync();
            }
            else if (_pendingBusinessPlan is not null)
            {
                AppendLog("[Confirmation] ChatConfirmationCommand=True");
                await ExecuteConfirmedBusinessPlanAsync();
            }
            else if (FiveDomainSolidWorksPlanService.TryBuildPlan(
                         effectiveUserText,
                         ActiveProject,
                         _lastRecommendedFiveDomainOption,
                         _lastVerifiedFiveDomainReport,
                         out var colloquialPlan,
                         _lastPresentedFiveDomainOptions) &&
                     colloquialPlan is not null)
            {
                if (colloquialPlan.IsBlockedByGuardrail)
                {
                    AddAssistantMessage(colloquialPlan.GuardrailBlockMessage);
                    AppendConversationHistory(effectiveUserText, colloquialPlan.GuardrailBlockMessage);
                }
                else
                {
                    QueueFiveDomainCadPlanForConfirmation(colloquialPlan, effectiveUserText);
                }
            }
            else
            {
                const string noPendingReply = "当前没有待确认的尺寸修改。请先提交需要修改的构件和目标尺寸。";
                AddAssistantMessage(noPendingReply);
                AppendConversationHistory(effectiveUserText, noPendingReply);
            }
            return;
        }

        if (hasImages)
        {
            await HandleMultimodalVisionTurnAsync(
                MainChatBody(rawTypedInput),
                effectiveUserText,
                overrideLlmPrompt,
                attachedImages,
                forceVisionReplyOnly);
            return;
        }

        var task = BeginConversationTask("正在分析设计意图并准备上下文...");
        ReplyOnlyIntentContext? replyOnlyIntent = null;
        var streamingBuffer = new StringBuilder();
        try
        {
            _lastDispatchHandled = false;
            _lastDispatchSuppressDefaultReply = false;
            _lastDispatchSucceeded = false;
            _lastExecutableActionSucceeded = false;
            // An explicit market/news question can mention steel or a bridge while a design
            // is open. It must not update that design, run the section advisor or consume a CAD slot.
            var tier = ChatTurnRouter.ClassifyContext(effectiveUserText);
            if (tier is ChatContextTier.MetaQuestion or ChatContextTier.WebSearch)
            {
                var search = tier == ChatContextTier.WebSearch && CanUseDesktopWebSearch() && _llmService.IsLiveLlmAvailable
                    ? new WebKnowledgeFallbackService() : null;
                await SendConversationalReplyAsync(effectiveUserText, tier, task, streamingBuffer, search);
                return;
            }
            if (await TryHandleSectionConversationAsync(effectiveUserText, task)) return;
            if (quoteTitleSeed is null) RouteCrossSectionIntentToDrawer(effectiveUserText);
            var normalizedInput = NormalizeIntentText(effectiveUserText);
            var isNegativeOrCancel = IsNegativeActionIntent(effectiveUserText);
            var isQuestionOnlyInput = IsQuestionOnlyInput(effectiveUserText);
            var apdlLaunchCandidate = ApdlLaunchIntentPolicy.IsCandidate(effectiveUserText);
            AppendLogForTask(task, $"[APDL Intent] LlmClassificationCandidate={apdlLaunchCandidate}");
            var hasExplicitModificationCommand = !isQuestionOnlyInput && !isNegativeOrCancel && HasExplicitModificationCommand(effectiveUserText, normalizedInput);
            var isResetRequest = IsExplicitResetAndOpenRequest(effectiveUserText) ||
                                 IsPossibleResetWorkspaceRequest(effectiveUserText) ||
                                 (_pendingResetWorkspaceConfirmation && IsResetConfirmationCommand(effectiveUserText));

            if (HasAnyPendingCadPlan)
            {
                if (isNegativeOrCancel)
                {
                    ClearPendingBusinessPlan();
                    AppendLogForTask(task, "[Confirmation] DimensionPlanCancelledByUser; Dispatched=False");
                    const string cancellationReply = "已取消这项待确认的尺寸修改，未执行 CAD 写入。";
                    AddAssistantMessageForTask(task, cancellationReply);
                    RecordConversationTurnForTask(task, effectiveUserText, cancellationReply);
                    return;
                }

                if (!ChatTurnRouter.ShouldPreservePendingCadPlan(
                        effectiveUserText,
                        normalizedInput,
                        isNegativeOrCancel,
                        hasExplicitModificationCommand,
                        isResetRequest))
                {
                    ClearPendingBusinessPlan();
                    AppendLogForTask(task, "[Confirmation] DimensionPlanClearedByNewInput; Dispatched=False");
                    AddAssistantMessageForTask(task, "上一项尺寸修改尚未确认，已撤销。需要执行时，请重新发送修改要求。");
                }
                else
                {
                    AppendLogForTask(task, "[Confirmation] PendingDimensionPlanPreservedDuringSideTurn=True");
                }
            }

            AppendOpenModelIntentDiagnostics(effectiveUserText, normalizedInput);
            AppendResetIntentDiagnostics(effectiveUserText);

            if (isNegativeOrCancel)
            {
                AppendLogForTask(task, $"[IntentGuard] NegativeOrCancelDetected=True InputCategory=negative_or_cancel InputLength={effectiveUserText.Length}");
                AppendLogForTask(task, "[IntentGuard] BlockedModificationBecauseNegativeOrCancel=True");
                ClearPendingModificationIntent();
            }

            if (!isNegativeOrCancel && IsExplicitResetAndOpenRequest(effectiveUserText))
            {
                _pendingResetWorkspaceConfirmation = false;
                AppendLogForTask(task, "[IntentGuard] ExplicitResetAndOpenRequest=True");
                var resetParseResult = BuildResetAndOpenParseResult();
                await HandleParsedResultAsync(resetParseResult, string.Empty, effectiveUserText, isConfirmedCadPlan: true, task: task);
                return;
            }

            if (!isNegativeOrCancel && _pendingResetWorkspaceConfirmation && IsResetConfirmationCommand(effectiveUserText))
            {
                _pendingResetWorkspaceConfirmation = false;
                AppendLogForTask(task, "[IntentGuard] ExplicitResetAndOpenRequest=True");
                var resetParseResult = BuildResetAndOpenParseResult();
                await HandleParsedResultAsync(resetParseResult, string.Empty, effectiveUserText, isConfirmedCadPlan: true, task: task);
                return;
            }

            var hasExistingProjectModifications = (ActiveProject?.CurrentVersionNumber ?? 0) > 0 || _hasUnsavedModelChanges;
            if (!isNegativeOrCancel && hasExistingProjectModifications && IsPossibleResetWorkspaceRequest(effectiveUserText))
            {
                _pendingResetWorkspaceConfirmation = true;
                AppendLog("[IntentGuard] PossibleResetWorkspaceRequest=True");
                AppendLog("[IntentGuard] ResetWorkspaceRequiresConfirmation=True");
                AppendLog("[PendingConfirmation] Created Action=reset_model_workspace_then_open");
                replyOnlyIntent = new ReplyOnlyIntentContext(
                    UserIntentKind.Unknown,
                    "ResetWorkspaceConfirmationPrompt",
                    "你是想打开一份全新的、未修改过的初始模型吗？如果是，请发送：确认重置并打开初始模型。");
            }

            if (!isNegativeOrCancel && await TryHandleMaterialAndReleaseCommandsAsync(effectiveUserText, task))
            {
                return;
            }

            if (!isNegativeOrCancel && await TryHandleApdlSyncAndPostActionsAsync(effectiveUserText, task))
            {
                return;
            }

            if (!isNegativeOrCancel && await TryHandleFiveDomainApdlVerificationAsync(effectiveUserText, task))
            {
                return;
            }

            var hasNormativeSignal = ChatTurnRouter.HasStrongNormativeEngineeringSignal(effectiveUserText);
            var canTryDeterministicCadEdit = !isNegativeOrCancel && !isQuestionOnlyInput && !hasNormativeSignal;
            var hasExplicitStandardOrCheckQuery =
                Regex.IsMatch(effectiveUserText, @"(?:GB|JT|JTG|JB|NB|YB)\s*[/／]?\s*T?\s*[A-Z]?\d", RegexOptions.IgnoreCase) ||
                effectiveUserText.Contains("规范", StringComparison.Ordinal) ||
                effectiveUserText.Contains("标准", StringComparison.Ordinal) ||
                effectiveUserText.Contains("条文", StringComparison.Ordinal) ||
                effectiveUserText.Contains("条款", StringComparison.Ordinal) ||
                effectiveUserText.Contains("校核", StringComparison.Ordinal) ||
                effectiveUserText.Contains("计算书", StringComparison.Ordinal) ||
                effectiveUserText.Contains("许用", StringComparison.Ordinal) ||
                effectiveUserText.Contains("安全系数", StringComparison.Ordinal);
            var canTryMultiDomainCadEdit = !isNegativeOrCancel && !isQuestionOnlyInput && !hasExplicitStandardOrCheckQuery;

            if (canTryMultiDomainCadEdit &&
                FiveDomainSolidWorksPlanService.TryBuildPlan(
                    effectiveUserText,
                    ActiveProject,
                    _lastRecommendedFiveDomainOption,
                    _lastVerifiedFiveDomainReport,
                    out var fiveDomainCadPlan,
                    _lastPresentedFiveDomainOptions) &&
                fiveDomainCadPlan is not null)
            {
                ClearPendingModificationIntent();
                if (fiveDomainCadPlan.IsBlockedByGuardrail)
                {
                    if (ActiveProject is { } activeProjGuard)
                    {
                        activeProjGuard.Metrics.SafetyInterceptions++;
                        _projectStore.SaveProject(activeProjGuard);
                    }
                    AppendLogForTask(task, "[FiveDomainCAD] BlockedByGuardrail=True; Dispatched=False");
                    AddAssistantMessageForTask(task, fiveDomainCadPlan.GuardrailBlockMessage, sourceBadgeText: "⚙️ 本机工程护栏", sourceKind: "LocalEngine");
                    RecordConversationTurnForTask(task, effectiveUserText, fiveDomainCadPlan.GuardrailBlockMessage);
                    return;
                }

                QueueFiveDomainCadPlanForConfirmation(fiveDomainCadPlan, effectiveUserText);
                return;
            }

            var shouldBypassPendingForClarification = isNegativeOrCancel || apdlLaunchCandidate || ShouldBypassPendingModificationForClarification(
                    effectiveUserText,
                    normalizedInput,
                    hasExplicitModificationCommand);
            ExpirePendingModificationContextIfNeeded();
            if (shouldBypassPendingForClarification)
            {
                AppendLog("[PendingModification] BypassedBecauseClarificationOnly=True");
            }
            else if (await TryHandlePendingModificationContextAsync(effectiveUserText))
            {
                return;
            }

            StatusMessage = "正在思考并分析您的问题，请稍候...";
            AppendLog("开始分析用户输入。");
            AppendLog($"[System] UserInput=<redacted> Length={effectiveUserText.Length}");
            if (canTryDeterministicCadEdit)
            {
                var deterministicRouteNormalized = NormalizeIntentText(effectiveUserText);
                var inputContainsLowerTrussKeyword =
                    deterministicRouteNormalized.Contains("下桁架", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("下部桁架", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("下层桁架", StringComparison.OrdinalIgnoreCase);
                var inputContainsLowerChordKeyword =
                    deterministicRouteNormalized.Contains("下弦杆", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("下弦", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("底弦", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("桁架下弦杆", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("下部弦杆", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("全部下弦杆", StringComparison.OrdinalIgnoreCase) ||
                    deterministicRouteNormalized.Contains("三根下弦杆", StringComparison.OrdinalIgnoreCase);
                AppendLog("[DeterministicRouteProbe] Entered=True");
                AppendLog($"[DeterministicRouteProbe] InputContainsLowerTrussKeyword={inputContainsLowerTrussKeyword}");
                AppendLog($"[DeterministicRouteProbe] InputContainsLowerChordKeyword={inputContainsLowerChordKeyword}");
                AppendLog("[DeterministicRouteProbe] TryLowerTrussBeforeLowerChord=True");

                if (TryBuildDeterministicLowerTrussParseResult(effectiveUserText, out var lowerTrussParseResult))
                {
                    if (TryGetMatchedLowerTrussKeyword(deterministicRouteNormalized, out var lowerTrussKeyword))
                    {
                        AppendLog($"[DeterministicRouteProbe] LowerTrussMatchedKeyword={lowerTrussKeyword}");
                    }

                    AppendLog("[DeterministicRouteProbe] TryLowerTrussResult=True");
                    AppendLog("[Intent] DeterministicLowerTrussParse=True");
                    AppendLog("[Intent] DeterministicLowerTrussLinkedUpdate=True");
                    await RouteLocallyParsedChordEditAsync(lowerTrussParseResult, effectiveUserText);
                    return;
                }

                AppendLog("[DeterministicRouteProbe] TryLowerTrussResult=False");

                if (TryBuildDeterministicLowerChordParseResult(effectiveUserText, out var lowerChordParseResult))
                {
                    AppendLog(IsDeterministicLowerTrussParse(lowerChordParseResult)
                        ? "[Intent] DeterministicLowerTrussParse=True"
                        : "[Intent] DeterministicLowerChordParse=True");
                    await RouteLocallyParsedChordEditAsync(lowerChordParseResult, effectiveUserText);
                    return;
                }

                var deterministicReply = string.Empty;
                if (TryBuildDeterministicUpperChordParseResult(effectiveUserText, out var deterministicParseResult, out deterministicReply))
                {
                    AppendLog("[Intent] DeterministicUpperChordParse=True");
                    await RouteLocallyParsedChordEditAsync(deterministicParseResult, effectiveUserText);
                    return;
                }

                if (!string.IsNullOrWhiteSpace(deterministicReply))
                {
                    AppendLog("[Intent] DeterministicUpperChordParse=ClarificationRequired");
                    AppendLog($"[AI Reply] {deterministicReply}");
                    AddAssistantMessage(deterministicReply);
                    AppendConversationHistory(effectiveUserText, deterministicReply);
                    return;
                }
            }

            var classifiedIntent = ClassifyUserIntent(effectiveUserText);
            var isAppCapabilityOrStatusQuestion =
                classifiedIntent is UserIntentKind.Greeting or UserIntentKind.CapabilityQuestion or UserIntentKind.NextStepQuery ||
                IsModelStatusQuestion(effectiveUserText) ||
                IsModificationStatusQueryText(effectiveUserText) ||
                IsResetCapabilityQuestion(effectiveUserText) ||
                IsOpenModelCapabilityQuestion(effectiveUserText, normalizedInput);

            if (replyOnlyIntent is null && ShouldUseKnowledgeChat(
                    effectiveUserText,
                    normalizedInput,
                    isNegativeOrCancel,
                    isAppCapabilityOrStatusQuestion,
                    hasExplicitModificationCommand,
                    apdlLaunchCandidate))
            {
                AppendLogForTask(task, "[Intent] EngineeringQuestionRoutedTo=RAG");
                await SendAutomaticChatMessageAsync(effectiveUserText, task);
                return;
            }

            if (tier == ChatContextTier.GeneralChat && classifiedIntent == UserIntentKind.Unknown &&
                !isAppCapabilityOrStatusQuestion && !apdlLaunchCandidate && !hasExplicitModificationCommand &&
                !isNegativeOrCancel && !isResetRequest && !IsEngineeringFollowUp(effectiveUserText) &&
                !ChatTurnRouter.IsDemandDrivenIntelligentDesignRequest(effectiveUserText, normalizedInput))
            {
                await SendConversationalReplyAsync(effectiveUserText, tier, task, streamingBuffer);
                return;
            }

            replyOnlyIntent ??= BuildReplyOnlyIntentIfNeeded(
                effectiveUserText,
                normalizedInput,
                isNegativeOrCancel,
                isQuestionOnlyInput,
                apdlLaunchCandidate,
                hasExplicitModificationCommand,
                classifiedIntent);

            if (replyOnlyIntent is not null)
            {
                AppendLogForTask(task, $"[IntentGuard] ReplyOnlyMode=True IntentLabel={replyOnlyIntent.IntentLabel}");
                AppendLogForTask(task, "[IntentGuard] SuppressActionExecution=True");
                AppendLogForTask(task, "[IntentGuard] AllowedActionGeneration=False");
            }

            AppendLogForTask(task, "[Intent] OrdinaryInputRoutedTo=LLM");
            var introductory = classifiedIntent == UserIntentKind.Greeting ||
                (classifiedIntent == UserIntentKind.CapabilityQuestion && tier == ChatContextTier.GeneralChat);
            if (!introductory) AppendLogForTask(task, BuildCurrentSessionStateLog(effectiveUserText));

            if (!introductory && ChatTurnRouter.IsCurrentStructureDimensionQuestion(effectiveUserText, normalizedInput))
            {
                await RefreshLiveCadDimensionsSilentlyAsync();
            }

            IReadOnlyList<ConversationMessage> mainHistory = classifiedIntent == UserIntentKind.Greeting
                ? [] : _memoryStore.GetMainChatHistory();
            var runtimeContextSummary = BuildRuntimeContextSnapshot(effectiveUserText,
                isConversationalGuideTurn: classifiedIntent == UserIntentKind.NextStepQuery && tier == ChatContextTier.GeneralChat,
                tier: introductory ? ChatContextTier.GeneralChat : ChatContextTier.Engineering).ToPromptBlock();
            AppendLogForTask(task, $"[ConversationHistory] BeforeRequest HistoryCount={mainHistory.Count}");
            AppendLogForTask(task, $"[ConversationHistory] RequestMessages.Count={mainHistory.Count + 2}");
            var streamingCallback = CreateStreamingCallback(task, streamingBuffer);
            var requestOptions = apdlLaunchCandidate
                ? new LlmChatRequestOptions(
                    ReplyOnlyMode: replyOnlyIntent is not null,
                    IntentLabel: replyOnlyIntent?.IntentLabel ?? "APDLLauncherIntent",
                    AllowApdlLauncherAction: true,
                    RuntimeContextSummary: runtimeContextSummary)
                : replyOnlyIntent is not null
                    ? new LlmChatRequestOptions(
                        ReplyOnlyMode: true,
                        IntentLabel: replyOnlyIntent.IntentLabel,
                        AllowApdlLauncherAction: false,
                        RuntimeContextSummary: runtimeContextSummary,
                        OnStreamingDelta: streamingCallback)
                    : new LlmChatRequestOptions(
                        ReplyOnlyMode: false,
                        IntentLabel: null,
                        AllowApdlLauncherAction: false,
                        RuntimeContextSummary: runtimeContextSummary,
                        OnStreamingDelta: streamingCallback);
            UpdateTaskProgress(task, "ChatGPT 正在准备回复...");
            string json;
            try
            {
                json = await _llmService.ParseDesignRequirementAsync(effectiveUserText, mainHistory, requestOptions, task.Cancellation.Token);
            }
            finally
            {
                ClearStreamingPreview(task);
            }
            task.Cancellation.Token.ThrowIfCancellationRequested();
            if (task.SuppressCancelNotice)
            {
                return;
            }
            SetLlmRuntimeStatus("在线", "ChatGPT 服务已连接，点击可重新检测");

            var parseResult = DeserializeParseResult(json);
            if (IsTaskActiveOnUi(task))
            {
                JsonOutput = BuildDebugJsonDisplay(json, requestOptions, parseResult);
            }
            if (parseResult is null)
            {
                throw new LlmResponseParseException(
                    "智能理解结果解析失败。",
                    TruncateForLog(json));
            }

            if (apdlLaunchCandidate)
            {
                await HandleApdlLauncherActionAsync(parseResult, effectiveUserText, json);
            }
            else
            {
                await HandleParsedResultAsync(parseResult, json, effectiveUserText, replyOnlyIntent, task: task);
            }
        }
        catch (OperationCanceledException)
        {
            if (task.SuppressCancelNotice)
            {
                AppendLogForTask(task, "[Task] 用户在思考期间撤回或重发，已静默中止旧任务。");
                return;
            }

            var partialStreamed = StreamingPreviewText(streamingBuffer.ToString());
            if (!string.IsNullOrWhiteSpace(partialStreamed) && IsTaskActiveOnUi(task))
            {
                var pausedText = $"{partialStreamed}\n\n> *（已手动停止生成，已取消等待；可点击下方「立即重试」重新生成或「撤回并重新编辑」修改提问）*";
                var (badge, kind) = ResolveLlmReplySourceBadge();
                ChatMessages.Add(new ChatMessage
                {
                    RoleDisplay = "智能设计助手", SourceBadgeText = badge, SourceKind = kind,
                    Text = pausedText, IsFailureOrCancelled = true
                });

                AppendLogForTask(task, $"[Task] 用户手动暂停流式生成，保留已输出正文（chars={partialStreamed.Length}）。");
                if (_pendingBusinessPlan is null)
                {
                    DesignStatus = StatusWaitingInput;
                }
                StatusMessage = "已手动停止生成，已保留当前已输出正文。";
                PersistActiveConversationSnapshot();
                RefreshSummaryProperties();
                return;
            }

            const string cancelReply = "已取消等待，当前操作已停止。";
            AppendLogForTask(task, "[Task] 用户主动取消当前任务。");
            AddAssistantMessageForTask(task, cancelReply, roleDisplay: "系统");
            if (IsTaskActiveOnUi(task))
            {
                if (_pendingBusinessPlan is null)
                {
                    DesignStatus = StatusWaitingInput;
                }
                StatusMessage = cancelReply;
                PersistActiveConversationSnapshot();
                RefreshSummaryProperties();
            }
        }
        catch (LlmResponseParseException ex)
        {
            if (replyOnlyIntent is not null)
            {
                SetLlmRuntimeStatus("异常", "ChatGPT 返回格式解析失败，点击可重新检测");
                if (IsTaskActiveOnUi(task) && _pendingBusinessPlan is null)
                {
                    DesignStatus = StatusWaitingInput;
                    Parameters.Clear();
                    MissingItems.Clear();
                }
                if (IsTaskActiveOnUi(task))
                {
                    StatusMessage = "LLM 回复解析失败，已使用本地安全说明。";
                }
                AppendLogForTask(task, $"[AI] 智能理解结果解析失败：{ex.Message}");
                AppendLogForTask(task, $"[AI] RawResponsePreview={ex.RawResponsePreview}");
                AppendLogForTask(task, "[IntentGuard] FallbackLocalReply=True");
                AppendLogForTask(task, "[IntentGuard] FallbackReason=LLMParseFailed");
                AppendLogForTask(task, "[IntentGuard] LlmLocalReplyFallback=True");
                AppendLogForTask(task, "[IntentGuard] LocalReplyMode=Template");
                var fallbackReply = !string.IsNullOrWhiteSpace(replyOnlyIntent.FallbackReply)
                    ? replyOnlyIntent.FallbackReply
                    : BuildQuestionOnlySafetyReply(effectiveUserText);
                AppendLogForTask(task, $"[AI Reply] {fallbackReply}");
                AddAssistantMessageForTask(task, fallbackReply, sourceBadgeText: "⚙️ 本地安全兜底", sourceKind: "LocalEngine");
                RecordConversationTurnForTask(task, effectiveUserText, fallbackReply);
                if (IsTaskActiveOnUi(task))
                {
                    RefreshSummaryProperties();
                }
                return;
            }

            SetLlmRuntimeStatus("异常", "ChatGPT 返回格式解析失败，点击可重新检测");
            if (IsTaskActiveOnUi(task) && _pendingBusinessPlan is null)
            {
                DesignStatus = StatusFailed;
                Parameters.Clear();
                MissingItems.Clear();
            }
            if (IsTaskActiveOnUi(task))
            {
                StatusMessage = "智能理解结果解析失败，请稍后重试或换一种说法。";
            }
            AppendLogForTask(task, $"[AI] 智能理解结果解析失败：{ex.Message}");
            AppendLogForTask(task, $"[AI] RawResponsePreview={ex.RawResponsePreview}");
            AddAssistantMessageForTask(task, "智能理解结果解析失败，请稍后重试或换一种说法。");
            if (IsTaskActiveOnUi(task))
            {
                RefreshSummaryProperties();
            }
        }
        catch (Exception ex)
        {

            if (task.SuppressCancelNotice)
            {
                return;
            }

            if (replyOnlyIntent is not null)
            {
                var isTimeout = ex is TimeoutException ||
                                ex.InnerException is TimeoutException ||
                                (ex is TaskCanceledException && !task.Cancellation.IsCancellationRequested) ||
                                ex.Message.Contains("超时", StringComparison.OrdinalIgnoreCase);
                SetLlmRuntimeStatus("异常", $"ChatGPT 连接异常：{ex.Message}，点击立即重试");
                if (IsTaskActiveOnUi(task) && _pendingBusinessPlan is null)
                {
                    DesignStatus = StatusWaitingInput;
                    Parameters.Clear();
                    MissingItems.Clear();
                }
                if (IsTaskActiveOnUi(task))
                {
                    StatusMessage = isTimeout
                        ? "云端大模型响应超时，请点击重试或稍后再试。"
                        : "LLM 调用失败，已使用本地安全说明。";
                }
                AppendLogForTask(task, $"[AI] LLM 处理失败：{ex.Message}", ex, "MainViewModel");
                AppendLogForTask(task, "[IntentGuard] FallbackLocalReply=True");
                AppendLogForTask(task, isTimeout ? "[IntentGuard] FallbackReason=LLMTimeout" : "[IntentGuard] FallbackReason=LLMFailed");
                AppendLogForTask(task, "[IntentGuard] LlmLocalReplyFallback=True");
                AppendLogForTask(task, "[IntentGuard] LocalReplyMode=Template");
                string fallbackReply;
                IReadOnlyList<ChatSuggestedAction>? fallbackActions = null;
                if (isTimeout)
                {
                    fallbackReply =
                        $"⚠️ **云端大模型本次响应超时（等待超过 {_options.TimeoutSeconds} s 未返回正文）**\n\n" +
                        "- 上游大模型网关当前响应较慢，您的提问与项目参数均已完整保留，未修改任何模型。\n" +
                        "- 请点击下方 **「🔄 立即重试」** 重新发送，或直接选择下方本机 ANSYS 实算 / 自主寻优入口。";
                    var retryList = new List<ChatSuggestedAction>
                    {
                        new("🔄 立即重试刚才的提问", effectiveUserText, "Explore")
                    };
                    if (_pendingTurnSuggestedActions.Count > 0)
                    {
                        retryList.AddRange(_pendingTurnSuggestedActions.Take(3));
                        _pendingTurnSuggestedActions = [];
                    }
                    fallbackActions = retryList;
                }
                else
                {
                    fallbackReply = !string.IsNullOrWhiteSpace(replyOnlyIntent.FallbackReply)
                        ? replyOnlyIntent.FallbackReply
                        : BuildQuestionOnlySafetyReply(effectiveUserText);
                }
                AppendLogForTask(task, $"[AI Reply] {fallbackReply}");
                AddAssistantMessageForTask(
                    task,
                    fallbackReply,
                    suggestedActions: fallbackActions,
                    sourceUserInput: effectiveUserText,
                    sourceBadgeText: isTimeout ? "⚙️ 云端超时兜底" : "⚙️ 本地安全兜底",
                    sourceKind: "LocalEngine");
                RecordConversationTurnForTask(task, effectiveUserText, fallbackReply);
                if (IsTaskActiveOnUi(task))
                {
                    RefreshSummaryProperties();
                }
                return;
            }

            SetLlmRuntimeStatus("异常", $"ChatGPT 连接异常：{ex.Message}，点击立即重试");
            if (IsTaskActiveOnUi(task) && _pendingBusinessPlan is null)
            {
                DesignStatus = StatusFailed;
                Parameters.Clear();
                MissingItems.Clear();
            }
            if (IsTaskActiveOnUi(task))
            {
                StatusMessage = "智能理解服务调用失败，请检查网络、API Key 或模型配置。";
            }
            AppendLogForTask(task, $"[AI] LLM 处理失败：{ex.Message}", ex, "MainViewModel");
            AddAssistantMessageForTask(task, "智能理解服务调用失败，请检查网络、API Key 或模型配置。");
            if (IsTaskActiveOnUi(task))
            {
                RefreshSummaryProperties();
            }
        }
        finally
        {
            EndConversationTask(task);
        }
    }

    private static string StreamingPreviewText(string text)
    {
        var start = text.TrimStart().TrimStart('\uFEFF').TrimStart();
        // A fenced JSON header can itself arrive as several independent SSE events.
        const string fence = "```json";
        if (start.StartsWith('{') || fence.StartsWith(start, StringComparison.OrdinalIgnoreCase) ||
            start.StartsWith(fence, StringComparison.OrdinalIgnoreCase))
            return string.Empty;
        return KnowledgeDisclosureGuard.SanitizeUserFacingText(LlmService.SanitizeExternalWebCitations(text));
    }

    private Action<string> CreateStreamingCallback(ActiveConversationTask task, StringBuilder buffer, bool withWebSources = false)
    {
        long lastFlush = 0;
        return delta =>
        {
            if (string.IsNullOrEmpty(delta) || task.SuppressCancelNotice || task.Cancellation.IsCancellationRequested)
                return;
            // The SSE reader delivers deltas serially. Only the throttled preview touches WPF.
            buffer.Append(delta);
            var now = Stopwatch.GetTimestamp();
            if (lastFlush != 0 && Stopwatch.GetElapsedTime(lastFlush, now).TotalMilliseconds < 65) return;
            lastFlush = now;
            var visible = StreamingPreviewText(buffer.ToString());
            if (string.IsNullOrWhiteSpace(visible)) return;
            ExecuteOnUiThread(() =>
            {
                if (task.SuppressCancelNotice || task.Cancellation.IsCancellationRequested || !IsTaskActiveOnUi(task)) return;
                if (task.StreamingPreview is null || !ChatMessages.Contains(task.StreamingPreview))
                {
                    var (badge, kind) = ResolveLlmReplySourceBadge();
                    task.StreamingPreview = new ChatMessage
                    {
                        RoleDisplay = "智能设计助手", SourceBadgeText = withWebSources ? WebChatBadge : task.IsRag ? "ChatGPT · 生成中" : badge,
                        SourceKind = kind, Text = visible
                    };
                    ChatMessages.Add(task.StreamingPreview);
                    if (!task.IsRag && !withWebSources) UpdateTaskProgress(task, "ChatGPT 正在实时生成回复...");
                }
                else task.StreamingPreview.Text = visible;
            });
        };
    }

    private void ClearStreamingPreview(ActiveConversationTask task)
    {
        if (task.StreamingPreview is not { } preview) return;
        ChatMessages.Remove(preview);
        task.StreamingPreview = null;
    }

    private async Task HandleOpenInitialModelAsync()
    {
        try
        {
            StatusMessage = "正在打开初始检查车模型。";
            AppendLog("收到本地命令：打开初始检查车模型。");

            var success = await _solidWorksService.OpenInitialInspectionCarModelAsync(message => AppendLog(message));
            if (success)
            {
                StatusMessage = "已打开初始检查车模型。";
                AddAssistantMessage("已打开初始检查车模型。");
                return;
            }

            var openFailure = _solidWorksService.GetLastOpenFailureMessage();
            var failureText = string.IsNullOrWhiteSpace(openFailure)
                ? "打开初始检查车模型失败，请查看高级调试日志并确认 SolidWorks 可用。"
                : openFailure;
            StatusMessage = failureText;
            AddAssistantMessage(failureText);
        }
        catch (Exception ex)
        {
            StatusMessage = "打开初始检查车模型失败，请检查 SolidWorks、模型路径和许可证。";
            AppendLog($"打开初始检查车模型失败：{ex.Message}");
            AddAssistantMessage("打开初始检查车模型失败，请检查 SolidWorks、模型路径和许可证。");
        }
    }

    private async Task HandleOpenSolidWorksAsync()
    {
        try
        {
            StatusMessage = "正在打开 SolidWorks。";
            AppendLog("收到本地命令：打开 SolidWorks。");

            var success = await _solidWorksService.EnsureSolidWorksAsync(message => AppendLog(message));
            if (success)
            {
                StatusMessage = "SolidWorks 已打开，可以开始建模。";
                AddAssistantMessage("SolidWorks 已打开，可以开始建模。");
                return;
            }

            StatusMessage = "打开 SolidWorks 失败，请确认本机已安装 SolidWorks，并且许可证可用。";
            AddAssistantMessage(StatusMessage + _solidWorksService.GetLastOpenFailureMessage());
        }
        catch (Exception ex)
        {
            StatusMessage = "打开 SolidWorks 失败，请确认本机已安装 SolidWorks，并且许可证可用。";
            AppendLog($"打开 SolidWorks 失败：{ex.Message}");
            AddAssistantMessage(StatusMessage + _solidWorksService.GetLastOpenFailureMessage());
        }
    }

    private async Task HandleOpenWorkingModelAsync()
    {
        try
        {
            StatusMessage = "正在打开即将修改的新模型。";
            AppendLog("收到本地命令：打开即将修改的新模型。");

            AppendLog($"正在初始化新模型工作区：{_workspaceManager.WorkingModelFolder}");
            await _workspaceManager.EnsureWorkingModelAvailableForOpenAsync(message => AppendLog(message));
            AppendLog("新模型工作区初始化完成，准备打开装配体。");
            var assemblyPath = _workspaceManager.GetWorkingAssemblyPath();
            AppendLog($"即将修改的新模型路径：{assemblyPath}");

            var success = await _solidWorksService.OpenAssemblyAsync(assemblyPath, message => AppendLog(message));
            if (success)
            {
                var activePath = _solidWorksService.GetActiveDocumentPath();
                AppendLog($"[SolidWorks] 实际打开路径：{activePath}");
                _workspaceManager.MarkWorkingModelOpened(assemblyPath, activePath, message => AppendLog(message));
                _workflowStage = AssistantWorkflowStage.ModelOpenedIdle;
                _hasUnsavedModelChanges = false;
                _lastSuccessfulActionSummary = "当前模型已经打开";
                StatusMessage = "已打开桥梁检查车模型。";
                AppendLog("[Intent] OpenModelCommandCompleted=True");
                AddAssistantMessage(BuildModelOpenedGuidanceReply());
                return;
            }

            StatusMessage = "打开即将修改的新模型失败，请检查新模型路径、SolidWorks 和许可证状态。";
            AppendLog("[Intent] OpenModelCommandCompleted=False");
            AddAssistantMessage("""
模型未能打开。

原因：
打开即将修改的新模型失败，请检查新模型路径、SolidWorks 和许可证状态。

请确认 SolidWorks 可用，且模型文件路径存在。
""".Trim());
        }
        catch (Exception ex)
        {
            StatusMessage = "打开即将修改的新模型失败，请检查新模型路径、SolidWorks 和许可证状态。";
            AppendLog($"打开即将修改的新模型失败：{ex.Message}");
            AppendLog("[Intent] OpenModelCommandCompleted=False");
            AddAssistantMessage($"""
模型未能打开。

原因：
打开即将修改的新模型失败：{ex.Message}

请确认 SolidWorks 可用，且模型文件路径存在。
""".Trim());
        }
    }

    private (string BadgeText, string SourceKind) ResolveLlmReplySourceBadge(bool isVisionTurn = false)
    {
        if (isVisionTurn)
        {
            return _llmService.IsLiveLlmAvailable
                ? ("🧠 云端大模型工程识图", "Llm")
                : ("⚙️ 离线模拟识图", "LocalEngine");
        }

        return _llmService.IsLiveLlmAvailable
            ? ("🧠 云端大模型推理", "Llm")
            : ("⚙️ 离线模拟回复", "LocalEngine");
    }

    private async Task HandleParsedResultAsync(
        LlmParseResult parseResult,
        string rawResponse,
        string userInput,
        ReplyOnlyIntentContext? replyOnlyIntent = null,
        bool isConfirmedCadPlan = false,
        ActiveConversationTask? task = null,
        bool isVisionTurn = false)
    {
        var (llmBadgeText, llmSourceKind) = ResolveLlmReplySourceBadge(isVisionTurn);
        if (replyOnlyIntent is not null)
        {
            AppendLogForTask(task, "[IntentGuard] ReplyOnlyMode=True");
            if ((parseResult.Actions?.Count ?? 0) > 0 || (parseResult.Commands?.Count ?? 0) > 0)
            {
                AppendLogForTask(task, "[LLM Chat] StructuredActionsIgnoredBecauseReplyOnly=True");
            }

            parseResult.Actions = [];
            parseResult.Commands = [];
            parseResult.Parameters = [];
            parseResult.NeedConfirmation = false;
            parseResult.Questions = [];
        }

        if (HasApdlLauncherAction(parseResult))
        {
            await HandleApdlLauncherActionAsync(parseResult, userInput);
            return;
        }

        if (await TryHandleSimulationActionFromLlmAsync(parseResult, userInput))
        {
            return;
        }

        var preservePendingCadBindings = _pendingBusinessPlan is not null &&
                                         !isConfirmedCadPlan &&
                                         !HasDispatchCommands(parseResult) &&
                                         parseResult.Parameters.Count == 0;
        if (IsTaskActiveOnUi(task) && !preservePendingCadBindings)
        {
            BindParameters(parseResult);
        }

        var llmReply = ResolveAssistantReply(parseResult, rawResponse);
        if (replyOnlyIntent is not null)
        {
            llmReply = RewriteReplyOnlyAssistantReplyIfNeeded(llmReply, userInput, replyOnlyIntent);
            AppendLogForTask(task, "[IntentGuard] SuppressActionExecution=True");
            AppendLogForTask(task, "[IntentGuard] LocalReplyMode=LlmReplyOnly");
            AppendLogForTask(task, "[IntentGuard] LlmLocalReplyFallback=False");
            AppendLogForTask(task, "[IntentGuard] LlmActionsEmpty=True DoNotInferModification=True");
            var finalReplyOnlyText = !string.IsNullOrWhiteSpace(llmReply)
                ? llmReply
                : (!string.IsNullOrWhiteSpace(replyOnlyIntent.FallbackReply)
                    ? replyOnlyIntent.FallbackReply
                    : BuildQuestionOnlySafetyReply(userInput));
            var starterActions = replyOnlyIntent.Intent is UserIntentKind.Greeting or UserIntentKind.CapabilityQuestion
                ? BuildStarterSuggestedActions(IsModelOpenForLocalReply())
                : null;
            AppendLogForTask(task, $"[AI Reply] {finalReplyOnlyText}");
            AddAssistantMessageForTask(task, finalReplyOnlyText, suggestedActions: starterActions, sourceUserInput: userInput, sourceBadgeText: llmBadgeText, sourceKind: llmSourceKind);
            RecordConversationTurnForTask(task, userInput, finalReplyOnlyText);
            if (IsTaskActiveOnUi(task))
            {
                StatusMessage = replyOnlyIntent.Intent is UserIntentKind.Greeting or UserIntentKind.CapabilityQuestion
                    ? "已就绪，请输入您的设计需求。"
                    : "已完成大模型工程分析。";
            }
            return;
        }

        if (ShouldBlockDispatchBecauseQuestion(userInput, parseResult))
        {
            AppendLogForTask(task, "[IntentGuard] ActionExecutionBlockedBecauseQuestion=True");
            AppendLogForTask(task, "[IntentGuard] LlmReturnedActionButInputIsQuestion=True");
            foreach (var action in (parseResult.Actions ?? []).Where(action => !string.IsNullOrWhiteSpace(action)))
            {
                AppendLogForTask(task, $"[IntentGuard] BlockedAction={action.Trim()}");
            }

            foreach (var command in (parseResult.Commands ?? []).Where(command => !string.IsNullOrWhiteSpace(command)))
            {
                AppendLogForTask(task, $"[IntentGuard] BlockedAction={command.Trim()}");
            }

            AppendLogForTask(task, "[IntentGuard] SuppressActionExecution=True");
            var questionReply = BuildBlockedActionSafetyReply(parseResult);
            AppendLogForTask(task, "[IntentGuard] AssistantReplyRewrittenBecauseActionBlocked=True");
            AppendLogForTask(task, $"[AI Reply] {questionReply}");
            AddAssistantMessageForTask(task, questionReply, sourceUserInput: userInput, sourceBadgeText: llmBadgeText, sourceKind: llmSourceKind);
            RecordConversationTurnForTask(task, userInput, questionReply);
            return;
        }

        if (TryBuildDeterministicValidationReply(parseResult, out var validationReply))
        {
            AppendLogForTask(task, $"[AI Reply] {validationReply}");
            AddAssistantMessageForTask(task, validationReply, sourceUserInput: userInput, sourceBadgeText: "⚙️ 本机工程护栏", sourceKind: "LocalEngine");
            RecordConversationTurnForTask(task, userInput, validationReply);
            return;
        }

        // Bridge GPT-parsed multi-domain / non-chord parameters (G2C/G3/G4/G5/G6/G7/G8) directly to the 8-domain SolidWorks
        // confirmation gate even when GPT sets needConfirmation=true (with no open clarification questions), so GPT edits
        // NEVER get swallowed as plain text or fall into legacy chord-only PendingMapping!
        if (!isConfirmedCadPlan &&
            (parseResult.Questions is null || parseResult.Questions.Count == 0) &&
            parseResult.Actions.Any(action => string.Equals(action, "update_solidworks_dimensions", StringComparison.OrdinalIgnoreCase)) &&
            FiveDomainSolidWorksPlanService.TryBuildPlanFromLlmParameters(parseResult, ActiveProject, out var earlyBridgedPlan) &&
            earlyBridgedPlan is not null)
        {
            if (!IsTaskActiveOnUi(task))
            {
                const string switchedNotice = "因您已切换至其他对话，本轮尺寸修改计划未排队，请切回本对话后重新提交。";
                AddAssistantMessageForTask(task, switchedNotice, roleDisplay: "系统");
                return;
            }

            if (_pendingBusinessPlan is not null)
            {
                ClearPendingBusinessPlan();
            }

            if (earlyBridgedPlan.IsBlockedByGuardrail)
            {
                if (ActiveProject is { } activeProjGuard)
                {
                    activeProjGuard.Metrics.SafetyInterceptions++;
                    _projectStore.SaveProject(activeProjGuard);
                }
                AppendLogForTask(task, "[FiveDomainCAD] BridgedFromLlmBlockedByGuardrail=True; Dispatched=False");
                AddAssistantMessageForTask(task, earlyBridgedPlan.GuardrailBlockMessage, sourceBadgeText: "⚙️ 本机工程护栏", sourceKind: "LocalEngine");
                RecordConversationTurnForTask(task, userInput, earlyBridgedPlan.GuardrailBlockMessage);
                return;
            }

            AppendLogForTask(task, $"[FiveDomainCAD] BridgedFromLlmParameters=True; Parts={earlyBridgedPlan.TotalAffectedParts}; Instances={earlyBridgedPlan.TotalAffectedInstances}");
            QueueFiveDomainCadPlanForConfirmation(earlyBridgedPlan, userInput);
            return;
        }

        if (parseResult.NeedConfirmation)
        {
            AppendLogForTask(task, "[IntentGuard] BlockedModificationBecauseNeedConfirmation=True");
            AppendLogForTask(task, "[Intent] NeedConfirmation=True, skip dispatch");
            var confirmationReply = !string.IsNullOrWhiteSpace(llmReply)
                ? llmReply
                : "当前信息还不够完整，请补充缺少的构件或参数。";
            confirmationReply = RewriteAssistantReplyIfExecutionNotSucceeded(
                confirmationReply,
                userInput,
                parseResult,
                actionRequested: HasDispatchCommands(parseResult),
                handled: false,
                succeeded: false,
                fallbackReply: "当前信息还不够完整，请补充缺少的构件或参数。");
            AppendLogForTask(task, $"[AI Reply] {confirmationReply}");
            AddAssistantMessageForTask(task, confirmationReply, sourceUserInput: userInput, sourceBadgeText: llmBadgeText, sourceKind: llmSourceKind);
            RecordConversationTurnForTask(task, userInput, confirmationReply);
            return;
        }

        if (!HasDispatchCommands(parseResult))
        {
            if (IsQuestionOnlyInput(userInput))
            {
                AppendLogForTask(task, "[IntentGuard] ActionExecutionBlockedBecauseQuestion=True");
            }

            AppendLogForTask(task, "[IntentGuard] LlmActionsEmpty=True DoNotInferModification=True");
            var safeReply = RewriteAssistantReplyIfExecutionNotSucceeded(
                llmReply,
                userInput,
                parseResult,
                actionRequested: false,
                handled: false,
                succeeded: false,
                fallbackReply: "我没有解析到可执行动作，请换一种说法或提供更明确的参数。");
            if (!string.IsNullOrWhiteSpace(safeReply))
            {
                AppendLogForTask(task, $"[AI Reply] {safeReply}");
                AddAssistantMessageForTask(task, safeReply, sourceUserInput: userInput, sourceBadgeText: llmBadgeText, sourceKind: llmSourceKind);
                RecordConversationTurnForTask(task, userInput, safeReply);
            }
            else
            {
                const string fallbackReply = "我没有解析到可执行动作，请换一种说法或提供更明确的参数。";
                AppendLogForTask(task, $"[AI Reply] {fallbackReply}");
                AddAssistantMessageForTask(task, fallbackReply, sourceUserInput: userInput, sourceBadgeText: llmBadgeText, sourceKind: llmSourceKind);
                RecordConversationTurnForTask(task, userInput, fallbackReply);
            }

            return;
        }

        if (IsBlockedModificationDispatch(parseResult))
        {
            AppendLogForTask(task, "[IntentGuard] BlockedModificationBecauseNoCompleteParameters=True");
            var blockedReply = !string.IsNullOrWhiteSpace(llmReply)
                ? llmReply
                : "当前还没有形成完整的修改请求，请补充明确的构件和尺寸参数。";
            blockedReply = RewriteAssistantReplyIfExecutionNotSucceeded(
                blockedReply,
                userInput,
                parseResult,
                actionRequested: true,
                handled: false,
                succeeded: false,
                fallbackReply: "当前还没有形成完整的修改请求，请补充明确的构件和尺寸参数。");
            AppendLogForTask(task, $"[AI Reply] {blockedReply}");
            AddAssistantMessageForTask(task, blockedReply, sourceUserInput: userInput, sourceBadgeText: llmBadgeText, sourceKind: llmSourceKind);
            RecordConversationTurnForTask(task, userInput, blockedReply);
            return;
        }

        // Unified CAD modification confirmation gate: every SolidWorks dimension write requires explicit confirmation.
        if (!isConfirmedCadPlan &&
            parseResult.Actions.Any(action => string.Equals(action, "update_solidworks_dimensions", StringComparison.OrdinalIgnoreCase)))
        {
            if (!IsTaskActiveOnUi(task))
            {
                const string switchedNotice = "因您已切换至其他对话，本轮尺寸修改计划未排队，请切回本对话后重新提交。";
                AddAssistantMessageForTask(task, switchedNotice, roleDisplay: "系统");
                return;
            }

            if (_pendingBusinessPlan is not null)
            {
                ClearPendingBusinessPlan();
            }

            // Bridge GPT-parsed multi-domain / non-chord parameters (G2C/G3/G4/G5/G6/G7/G8) directly to the 8-domain SolidWorks actuator
            // so GPT edits NEVER fall into legacy chord-only PendingMapping!
            if (FiveDomainSolidWorksPlanService.TryBuildPlanFromLlmParameters(parseResult, ActiveProject, out var bridgedFiveDomainPlan) &&
                bridgedFiveDomainPlan is not null)
            {
                if (bridgedFiveDomainPlan.IsBlockedByGuardrail)
                {
                    if (ActiveProject is { } activeProjGuard)
                    {
                        activeProjGuard.Metrics.SafetyInterceptions++;
                        _projectStore.SaveProject(activeProjGuard);
                    }
                    AppendLogForTask(task, "[FiveDomainCAD] BridgedFromLlmBlockedByGuardrail=True; Dispatched=False");
                    AddAssistantMessageForTask(task, bridgedFiveDomainPlan.GuardrailBlockMessage);
                    RecordConversationTurnForTask(task, userInput, bridgedFiveDomainPlan.GuardrailBlockMessage);
                    return;
                }

                AppendLogForTask(task, $"[FiveDomainCAD] BridgedFromLlmParameters=True; Parts={bridgedFiveDomainPlan.TotalAffectedParts}; Instances={bridgedFiveDomainPlan.TotalAffectedInstances}");
                QueueFiveDomainCadPlanForConfirmation(bridgedFiveDomainPlan, userInput);
                return;
            }

            parseResult.NeedConfirmation = true;
            BindParameters(parseResult);
            QueueBusinessPlanForConfirmation(parseResult, userInput);
            return;
        }

        // Unified workspace reset confirmation gate.
        if (!isConfirmedCadPlan &&
            parseResult.Actions.Any(action => string.Equals(action, "reset_model_workspace", StringComparison.OrdinalIgnoreCase)) &&
            !IsExplicitResetAndOpenRequest(userInput))
        {
            if (IsTaskActiveOnUi(task))
            {
                _pendingResetWorkspaceConfirmation = true;
            }
            const string resetConfirmReply = "重置工作区会恢复到未修改的初始模型。如果确认执行，请发送：确认重置并打开初始模型。";
            AppendLogForTask(task, "[IntentGuard] ResetWorkspaceRequiresConfirmation=True");
            AddAssistantMessageForTask(task, resetConfirmReply);
            RecordConversationTurnForTask(task, userInput, resetConfirmReply);
            return;
        }

        if (ContainsCadExclusiveAction(parseResult))
        {
            if (task is not null && !TryPromoteTaskToCadExclusive(task, DescribeCadExclusiveProgress(parseResult)))
            {
                const string abortedMsg = "因已切换至其他项目，本轮 SolidWorks 三维操作已自动中止以避免工作区冲突。";
                AppendLogForTask(task, "[TaskIsolation] Aborted CAD dispatch because active project changed during LLM call.");
                AddAssistantMessageForTask(task, abortedMsg, roleDisplay: "系统");
                return;
            }
        }

        var dispatchResult = await TryDispatchCommandsAsync(parseResult, task);
        _lastDispatchHandled = dispatchResult.Handled;
        _lastDispatchSuppressDefaultReply = dispatchResult.SuppressDefaultReply;
        _lastDispatchSucceeded = dispatchResult.Succeeded;
        AppendLog($"[Dispatch] Handled={dispatchResult.Handled}, SuppressDefaultReply={dispatchResult.SuppressDefaultReply}, Succeeded={dispatchResult.Succeeded}, AssistantMessages.Count={dispatchResult.AssistantMessages.Count}");
        if (dispatchResult.ScanResult is not null)
        {
            RefreshScanState(dispatchResult.ScanResult);
        }

        if (dispatchResult.Handled)
        {
            ClearConversationHistoryIfNeeded(parseResult, dispatchResult);
            _lastExecutableActionSucceeded = dispatchResult.Succeeded;
            UpdateWorkflowStateFromDispatchResult(parseResult, dispatchResult);
        }

        var dispatchReply = MergeAssistantMessages(dispatchResult.AssistantMessages);
        var finalReply = BuildFinalAssistantReply(parseResult, dispatchResult, llmReply, dispatchReply);
        finalReply = RewriteAssistantReplyIfExecutionNotSucceeded(
            finalReply,
            userInput,
            parseResult,
            actionRequested: HasDispatchCommands(parseResult),
            handled: dispatchResult.Handled,
            succeeded: dispatchResult.Handled && dispatchResult.Succeeded,
            fallbackReply: dispatchResult.Handled
                ? dispatchReply
                : BuildBlockedActionSafetyReply(parseResult));

        if (!string.IsNullOrWhiteSpace(finalReply))
        {
            var isQueryEditableParams = (parseResult?.Actions ?? []).Any(action =>
                string.Equals(action, "query_editable_parameters", StringComparison.OrdinalIgnoreCase));
            IReadOnlyList<ChatSuggestedAction>? extraActions = isQueryEditableParams
                ? BuildEditableParametersSuggestedActions()
                : null;
            IReadOnlyList<ChatImageAttachment>? extraImages = isQueryEditableParams
                ? TryBuildEditableZonesGuideAttachments()
                : null;

            AppendLog($"[AI Reply] {finalReply}");
            AddAssistantMessageForTask(
                task,
                finalReply,
                suggestedActions: extraActions,
                attachedImages: extraImages);
            AppendLog("[System] 最终回复如下：");
            if (dispatchResult.Handled)
            {
                _memoryStore.RecordActionTurn(
                    userInput,
                    finalReply,
                    BuildDispatchActionAuditName(parseResult),
                    BuildDispatchActionAuditSummary(parseResult, dispatchResult),
                    dispatchResult.Succeeded,
                    ConversationTurnKind.CadAction);
                PersistActiveConversationSnapshot(userInput);
            }
            else
            {
                AppendConversationHistory(userInput, finalReply);
            }
        }

        if (!dispatchResult.Handled)
        {
            return;
        }

        if (dispatchResult.SuppressDefaultReply && DesignStatus == StatusPendingConfirmation)
        {
            AppendLog("[Dispatch] 本轮命令已由 CommandDispatcher 真实处理，重置 PendingConfirmation 状态。");
            DesignStatus = dispatchResult.Succeeded ? StatusCompleted : StatusFailed;
            StatusMessage = dispatchResult.Succeeded ? "模型修改已完成。" : "模型修改执行失败。";
            RefreshSummaryProperties();
            RefreshActionState();
        }
    }

    private static bool HasApdlLauncherAction(LlmParseResult parseResult) =>
        (parseResult.Actions ?? []).Concat(parseResult.Commands ?? [])
            .Any(action => string.Equals(action?.Trim(), "open_apdl_launcher", StringComparison.OrdinalIgnoreCase));

    private async Task HandleApdlLauncherActionAsync(
        LlmParseResult parseResult,
        string userInput,
        string rawResponse = "")
    {
        if (!HasApdlLauncherAction(parseResult))
        {
            AppendLog("[APDL Intent] StructuredActionReturned=False");
            var clarificationReply = ResolveAssistantReply(parseResult, rawResponse);
            if (string.IsNullOrWhiteSpace(clarificationReply))
                clarificationReply = "本轮没有确认到启动 APDL 的意图，因此没有启动软件。你可以说“打开仿真软件”或“打开 APDL”。";
            clarificationReply = RewriteAssistantReplyIfExecutionNotSucceeded(
                clarificationReply, userInput, parseResult,
                actionRequested: false, handled: false, succeeded: false,
                fallbackReply: "本轮没有实际启动 APDL。你可以说“打开仿真软件”或“打开 APDL”。");
            AppendLog($"[AI Reply] {clarificationReply}");
            AddAssistantMessage(clarificationReply);
            AppendConversationHistory(userInput, clarificationReply);
            return;
        }

        var actions = (parseResult.Actions ?? []).Concat(parseResult.Commands ?? [])
            .Where(action => !string.IsNullOrWhiteSpace(action))
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToArray();
        var hasAdditionalAction = actions.Any(action =>
            !string.Equals(action.Trim(), "open_apdl_launcher", StringComparison.OrdinalIgnoreCase));

        string reply;
        if (!ApdlLaunchIntentPolicy.IsCandidate(userInput))
        {
            AppendLog("[APDL Intent] BlockedReason=InputDoesNotRequestLauncher");
            reply = "我没有确认到启动 APDL 的明确意图，因此本轮没有启动软件。你可以说“打开仿真软件”或“打开 APDL”。";
        }
        else if (hasAdditionalAction || parseResult.Parameters.Count > 0 || parseResult.NeedConfirmation)
        {
            AppendLog("[APDL Intent] BlockedReason=MixedOrIncompleteAction");
            reply = "这句话还包含其他操作或待确认内容。为避免误操作，本轮没有启动 APDL；请把启动软件的请求单独发送。";
        }
        else
        {
            AppendLog("[APDL Intent] StructuredActionAccepted=True");
            await HandleSimulationChatAsync(userInput, launcherSelectedByLlm: true);
            return;
        }

        AppendLog($"[AI Reply] {reply}");
        AddAssistantMessage(reply);
        AppendConversationHistory(userInput, reply);
    }

    private async Task GenerateMainFlowAsync()
    {
        _isGeneratingModel = true;
        DesignStatus = StatusGenerating;
        StatusMessage = "正在生成 SolidWorks 模型。";
        RefreshActionState();

        try
        {
            AddAssistantMessage("已确认参数，正在进入 SolidWorks 模型生成流程。");

            await GenerateApdlAsync();

            DesignStatus = StatusCompleted;
            StatusMessage = "SolidWorks 模型生成流程已完成。";
            AddAssistantMessage("本轮对话已完成。当前原型阶段已保留参数识别结果，并同步生成了 APDL 调试产物。");
        }
        catch (Exception ex)
        {
            DesignStatus = StatusFailed;
            StatusMessage = $"生成失败：{ex.Message}";
            AddAssistantMessage($"生成过程失败：{ex.Message}");
        }
        finally
        {
            _isGeneratingModel = false;
            RefreshActionState();
        }
    }

    private async Task ClearConversationAsync()
    {
        ClearPendingBusinessPlan();
        ClearPendingImageAttachments();
        ChatMessages.Clear();
        Parameters.Clear();
        MissingItems.Clear();
        await _workspaceManager.StartNewSessionAsync();
        JsonOutput = string.Empty;
        ApdlPreviewContent = "尚未生成 APDL 修改文件。";
        ApdlOutputPath = "输出文件路径：尚未生成";
        StatusMessage = "等待输入设计需求。";
        DesignStatus = StatusWaitingInput;
        _workflowStage = AssistantWorkflowStage.None;
        _lastSuccessfulActionSummary = string.Empty;
        _lastModifiedParameterSummary = string.Empty;
        _hasUnsavedModelChanges = false;
        _lastModifiedRegion = TrussRegion.Unknown;
        _hasModifiedUpperTruss = false;
        _hasModifiedLowerTruss = false;
        _lastModifiedDimensionKind = ModifiedDimensionKind.None;
        _hasModifiedSectionSize = false;
        _hasModifiedWallThickness = false;
        _latestApdlOutputFilePath = null;
        _lastSubmittedInput = string.Empty;
        _lastDispatchHandled = false;
        _lastDispatchSuppressDefaultReply = false;
        _lastDispatchSucceeded = false;
        _lastExecutableActionSucceeded = false;
        _hasQueriedEditableParameters = false;
        _pendingResetWorkspaceConfirmation = false;
        _conversationTurn = 0;
        ClearPendingModificationContext("clear_conversation");
        ClearConversationHistory("clear_conversation");
        LoadConversationLogEntries([]);
        IsChatBriefingExpanded = false;
        AppendLog("已开启新的设计会话，工作区标记已重置为未初始化。");
        AddWelcomeAnchorMessage(BuildWelcomeMessage());
        PersistActiveConversationSnapshot();
        RefreshSummaryProperties();
        RefreshActionState();
    }

    private void AppendConversationHistory(string userInput, string assistantReply)
    {
        _memoryStore.RecordChatTurn(userInput, assistantReply);
        AppendLog("[ConversationHistory] Appended UserAndAssistant=True");
        PersistActiveConversationSnapshot(userInput);
    }

    private void ClearConversationHistory(string reason)
    {
        _memoryStore.Clear();
        _chatRetrievalTopic = null;
        AppendLog($"[ConversationHistory] Cleared Reason={reason}");
    }

    private void ClearConversationHistoryIfNeeded(LlmParseResult? parseResult, CommandDispatchResult dispatchResult)
    {
        if (!dispatchResult.Succeeded || parseResult is null)
        {
            return;
        }

        var actions = parseResult.Actions
            .Where(action => !string.IsNullOrWhiteSpace(action))
            .Select(action => action.Trim())
            .ToList();

        if (actions.Any(action => string.Equals(action, "open_working_model", StringComparison.OrdinalIgnoreCase)))
        {
            ClearPendingModificationContext("open_working_model");
            if (_projectStore is not null && ActiveProject is { } openProject)
            {
                openProject.IsWorkspaceMaterialized = true;
                _projectStore.SaveProject(openProject);
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
            }
            return;
        }

        if (actions.Any(action => string.Equals(action, "reset_model_workspace", StringComparison.OrdinalIgnoreCase)))
        {
            ClearPendingModificationContext("reset_model_workspace");
            if (_projectStore is not null && ActiveProject is { } resetProject)
            {
                _projectStore.ResetProjectSnapshotToBaseline(resetProject);
                TrySyncProjectToApdlAfterCadCommit(resetProject, task: null);
                SyncVersionHistoryCollection();
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
            }
        }
    }

    private async Task<bool> TryHandlePendingModificationContextAsync(string input)
    {
        var normalized = NormalizeIntentText(input);
        if (ShouldBypassPendingModificationForClarification(
                input,
                normalized,
                HasExplicitModificationCommand(input, normalized)))
        {
            AppendLog("[PendingModification] SkipConsumeBecauseClarificationOnly=True");
            return false;
        }

        if (_pendingModificationContext?.IsActive == true)
        {
            if (string.Equals(_pendingModificationContext.MissingSlot, "size", StringComparison.OrdinalIgnoreCase) &&
                !TryResolvePendingTargetMember(normalized, out _, out _) &&
                TryExtractPendingSectionValues(input, out var pendingWidth, out var pendingHeight, out var pendingThickness))
            {
                _pendingModificationContext.SectionWidth = pendingWidth;
                _pendingModificationContext.SectionHeight = pendingHeight;
                _pendingModificationContext.WallThickness = pendingThickness;
                _pendingModificationContext.MissingSlot = null;
                AppendLog($"[PendingModification] Filled Size={FormatSectionSpec(pendingWidth, pendingHeight, pendingThickness)}");

                if (TryBuildParseResultFromPendingContext(_pendingModificationContext, out var completedParseResult, out var synthesizedInput))
                {
                    _lastSubmittedInput = synthesizedInput;
                    AppendLog("[PendingModification] Completed -> update_solidworks_dimensions");
                    await RouteLocallyParsedChordEditAsync(completedParseResult, input);
                    return true;
                }
            }

            if (string.Equals(_pendingModificationContext.MissingSlot, "member", StringComparison.OrdinalIgnoreCase) &&
                TryResolvePendingTargetMember(normalized, out var targetMember, out var targetMemberDisplayName))
            {
                _pendingModificationContext.TargetMember = targetMember;
                _pendingModificationContext.TargetMemberDisplayName = targetMemberDisplayName;
                _pendingModificationContext.MissingSlot = null;
                AppendLog($"[PendingModification] Filled TargetMember={targetMember}");

                if (TryBuildParseResultFromPendingContext(_pendingModificationContext, out var completedParseResult, out var synthesizedInput))
                {
                    _lastSubmittedInput = synthesizedInput;
                    AppendLog("[PendingModification] Completed -> update_solidworks_dimensions");
                    await RouteLocallyParsedChordEditAsync(completedParseResult, input);
                    return true;
                }
            }
        }

        if (TryCreatePendingContextForMemberWithoutSize(input, normalized, out var memberReply))
        {
            AppendLog($"[AI Reply] {memberReply}");
            AddAssistantMessage(memberReply);
            AppendConversationHistory(input, memberReply);
            return true;
        }

        if (TryCreatePendingContextForThicknessWithoutMember(input, normalized, out var thicknessReply))
        {
            AppendLog($"[AI Reply] {thicknessReply}");
            AddAssistantMessage(thicknessReply);
            AppendConversationHistory(input, thicknessReply);
            return true;
        }

        if (TryCreatePendingContextForSizeWithoutMember(input, normalized, out var sizeReply))
        {
            AppendLog($"[AI Reply] {sizeReply}");
            AddAssistantMessage(sizeReply);
            AppendConversationHistory(input, sizeReply);
            return true;
        }

        return false;
    }

    private bool TryCreatePendingContextForMemberWithoutSize(string input, string normalized, out string reply)
    {
        reply = string.Empty;
        if (!LooksLikeIncompleteModificationIntent(input, normalized) ||
            !TryResolvePendingTargetMember(normalized, out var targetMember, out var targetMemberDisplayName) ||
            ContainsIntentKeyword(normalized, "壁厚", "厚度") ||
            TryExtractSectionValues(input, out _, out _, out _) ||
            TryExtractThicknessValue(input, out _))
        {
            return false;
        }

        _pendingModificationContext = new PendingModificationContext
        {
            IsActive = true,
            TargetMember = targetMember,
            TargetMemberDisplayName = targetMemberDisplayName,
            MissingSlot = "size",
            CreatedAt = DateTime.Now,
            SourceUserText = input
        };

        AppendLog($"[PendingModification] Created TargetMember={targetMember} MissingSlot=size");
        reply = $"要把{targetMemberDisplayName}截面改成多少？可以直接输入类似 60x60、70x70x4 或 80x80x5 的目标截面尺寸。";
        return true;
    }

    private bool TryCreatePendingContextForSizeWithoutMember(string input, string normalized, out string reply)
    {
        reply = string.Empty;
        if (TryResolvePendingTargetMember(normalized, out _, out _) ||
            !TryExtractPendingSectionValues(input, out var width, out var height, out var thickness) ||
            !HasExplicitModificationCommand(input, normalized) ||
            ShouldBypassPendingModificationForClarification(input, normalized, hasExplicitModificationCommand: true))
        {
            return false;
        }

        _pendingModificationContext = new PendingModificationContext
        {
            IsActive = true,
            SectionWidth = width,
            SectionHeight = height,
            WallThickness = thickness,
            MissingSlot = "member",
            CreatedAt = DateTime.Now,
            SourceUserText = input
        };

        AppendLog($"[PendingModification] Created Size={FormatSectionSpec(width, height, thickness)} MissingSlot=member");
        reply = $"要把 {FormatSectionSpec(width, height, thickness)} 应用于哪一组杆件？请说明是桁架上弦杆还是桁架下弦杆。";
        return true;
    }

    private bool TryCreatePendingContextForThicknessWithoutMember(string input, string normalized, out string reply)
    {
        reply = string.Empty;
        if (TryResolvePendingTargetMember(normalized, out _, out _) ||
            !HasExplicitModificationCommand(input, normalized) ||
            !TryExtractThicknessValue(input, out var thickness) ||
            DeterministicSectionSpecRegex.IsMatch(input) ||
            TryResolveMostRecentModifiedChordMember(out _, out _))
        {
            return false;
        }

        _pendingModificationContext = new PendingModificationContext
        {
            IsActive = true,
            WallThickness = thickness,
            MissingSlot = "member",
            CreatedAt = DateTime.Now,
            SourceUserText = input
        };

        AppendLog($"[PendingModification] Created WallThickness={thickness.ToString(CultureInfo.InvariantCulture)} MissingSlot=member");
        reply = $"要把壁厚 {thickness.ToString(CultureInfo.InvariantCulture)} 应用于哪一组杆件？请说明是桁架上弦杆还是桁架下弦杆。";
        return true;
    }

    private void ExpirePendingModificationContextIfNeeded()
    {
        if (_pendingModificationContext is null || !_pendingModificationContext.IsActive)
        {
            return;
        }

        if (DateTime.Now - _pendingModificationContext.CreatedAt <= TimeSpan.FromMinutes(PendingModificationTimeoutMinutes))
        {
            return;
        }

        AppendLog("[PendingModification] Expired=True");
        ClearPendingModificationContext("expired");
    }

    private void ClearPendingModificationContext(string reason)
    {
        if (_pendingModificationContext is null)
        {
            return;
        }

        if (string.Equals(reason, "user_cancel", StringComparison.OrdinalIgnoreCase))
        {
            AppendLog("[PendingModification] Cancelled Reason=user_cancel");
        }

        _pendingModificationContext = null;
        AppendLog($"[PendingModification] Cleared Reason={reason}");
    }

    private static bool TryResolvePendingTargetMember(string normalized, out string memberKey, out string displayName)
    {
        memberKey = string.Empty;
        displayName = string.Empty;

        if (ContainsIntentKeyword(normalized, "桁架上弦杆", "上弦杆", "桁架上弦", "上弦"))
        {
            memberKey = "upper_chord";
            displayName = "桁架上弦杆";
            return true;
        }

        if (ContainsIntentKeyword(normalized, "桁架下弦杆", "下弦杆", "桁架下弦", "下弦"))
        {
            memberKey = "lower_chord";
            displayName = "桁架下弦杆";
            return true;
        }

        return false;
    }

    private static bool LooksLikeIncompleteModificationIntent(string input, string normalized)
    {
        if (IsParameterSupplementConsultationOnly(input, normalized) ||
            (IsQuestionOnlyInput(input) && !HasExplicitModificationCommand(input, normalized)))
        {
            return false;
        }

        var hasModifyVerb = ContainsIntentKeyword(normalized, "改成", "改为", "修改为", "调整为", "变成", "把");
        var hasMemberKeyword = ContainsIntentKeyword(normalized, "桁架上弦杆", "桁架下弦杆", "上弦杆", "下弦杆", "上弦", "下弦");
        var hasParameterKeyword = ContainsIntentKeyword(normalized, "截面", "宽高", "尺寸", "壁厚", "厚度");
        var hasExecutableValue = ContainsExecutableValue(input);
        return hasModifyVerb &&
               (hasMemberKeyword || hasParameterKeyword) &&
               !hasExecutableValue;
    }

    private static bool TryExtractPendingSectionValues(
        string input,
        out decimal width,
        out decimal height,
        out decimal? thickness)
    {
        width = 0;
        height = 0;
        thickness = null;

        if (TryExtractSectionValues(input, out width, out height, out thickness))
        {
            return true;
        }

        var match = PendingSectionSpecRegex.Match(input);
        if (!match.Success)
        {
            return false;
        }

        if (!decimal.TryParse(match.Groups["width"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out width) ||
            !decimal.TryParse(match.Groups["height"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out height))
        {
            return false;
        }

        if (match.Groups["thickness"].Success &&
            decimal.TryParse(match.Groups["thickness"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsedThickness))
        {
            thickness = parsedThickness;
        }

        return true;
    }

    private static string FormatSectionSpec(decimal width, decimal height, decimal? thickness)
    {
        var widthText = width.ToString(CultureInfo.InvariantCulture);
        var heightText = height.ToString(CultureInfo.InvariantCulture);
        if (!thickness.HasValue)
        {
            return $"{widthText}x{heightText}";
        }

        return $"{widthText}x{heightText}x{thickness.Value.ToString(CultureInfo.InvariantCulture)}";
    }

    private static bool TryBuildParseResultFromPendingContext(
        PendingModificationContext context,
        out LlmParseResult parseResult,
        out string synthesizedInput)
    {
        parseResult = new LlmParseResult();
        synthesizedInput = string.Empty;

        if (string.IsNullOrWhiteSpace(context.TargetMember))
        {
            return false;
        }

        var parameters = new List<LlmParsedParameter>();
        var modificationKind = GetPendingModificationKind(context);
        if (modificationKind == PendingModificationKind.Unknown)
        {
            return false;
        }

        switch (context.TargetMember)
        {
            case "upper_chord":
                if (modificationKind is PendingModificationKind.SectionSize or PendingModificationKind.SectionAndWallThickness)
                {
                    parameters.Add(CreateParsedParameter("truss_top_chord_section_width", "桁架上弦杆截面宽度", context.SectionWidth!.Value));
                    parameters.Add(CreateParsedParameter("truss_top_chord_section_height", "桁架上弦杆截面高度", context.SectionHeight!.Value));
                }

                if (modificationKind is PendingModificationKind.SectionAndWallThickness or PendingModificationKind.WallThickness)
                {
                    parameters.Add(CreateParsedParameter("truss_top_chord_wall_thickness", "桁架上弦杆壁厚", context.WallThickness!.Value));
                }

                break;
            case "lower_chord":
                if (modificationKind is PendingModificationKind.SectionSize or PendingModificationKind.SectionAndWallThickness)
                {
                    parameters.Add(CreateParsedParameter("truss_bottom_chord_section_width", "桁架下弦杆截面宽度", context.SectionWidth!.Value));
                    parameters.Add(CreateParsedParameter("truss_bottom_chord_section_height", "桁架下弦杆截面高度", context.SectionHeight!.Value));
                }

                if (modificationKind is PendingModificationKind.SectionAndWallThickness or PendingModificationKind.WallThickness)
                {
                    parameters.Add(CreateParsedParameter("truss_bottom_chord_wall_thickness", "桁架下弦杆壁厚", context.WallThickness!.Value));
                }

                break;
            default:
                return false;
        }

        synthesizedInput = modificationKind switch
        {
            PendingModificationKind.SectionSize => $"把{context.TargetMemberDisplayName}截面改成 {FormatSectionSpec(context.SectionWidth!.Value, context.SectionHeight!.Value, null)}",
            PendingModificationKind.SectionAndWallThickness => $"把{context.TargetMemberDisplayName}截面改成 {FormatSectionSpec(context.SectionWidth!.Value, context.SectionHeight!.Value, context.WallThickness)}",
            PendingModificationKind.WallThickness => $"把{context.TargetMemberDisplayName}壁厚改成 {context.WallThickness!.Value.ToString(CultureInfo.InvariantCulture)}",
            _ => synthesizedInput
        };
        parseResult = CreateDeterministicParseResult($"已识别为{context.TargetMemberDisplayName}参数修改命令。", parameters);
        return true;
    }

    private static PendingModificationKind GetPendingModificationKind(PendingModificationContext context)
    {
        var hasSectionSize = context.SectionWidth.HasValue && context.SectionHeight.HasValue;
        var hasWallThickness = context.WallThickness.HasValue;
        if (hasSectionSize && hasWallThickness)
        {
            return PendingModificationKind.SectionAndWallThickness;
        }

        if (hasSectionSize)
        {
            return PendingModificationKind.SectionSize;
        }

        if (hasWallThickness)
        {
            return PendingModificationKind.WallThickness;
        }

        return PendingModificationKind.Unknown;
    }

    private async Task ReparseAsync()
    {
        if (_isGeneratingModel || IsSimulationEntryInput(UserInput))
        {
            return;
        }

        DesignStatus = StatusWaitingInput;
        Parameters.Clear();
        MissingItems.Clear();
        StatusMessage = "已重置识别状态，请重新发送需求。";
        RefreshSummaryProperties();

        var inputToReparse = !string.IsNullOrWhiteSpace(UserInput)
            ? UserInput.Trim()
            : _lastSubmittedInput;

        if (!string.IsNullOrWhiteSpace(inputToReparse))
        {
            UserInput = inputToReparse;
            AddAssistantMessage("正在重新解析最近一次需求。");
            await SendUserMessageAsync();
        }
    }

    private Task ToggleAdvancedDebugAsync()
    {
        IsAdvancedDebugExpanded = !IsAdvancedDebugExpanded;
        return Task.CompletedTask;
    }

    private Task GenerateApdlAsync()
    {
        var logs = _apdlReplacementService.GenerateModifiedFiles(Parameters);
        if (logs.Count == 0)
        {
            AppendLog("未生成 APDL 修改文件：没有可处理的 OK 状态参数。");
            return Task.CompletedTask;
        }

        foreach (var log in logs)
        {
            AppendLog(log.Message);
        }

        var outputFilePath = logs
            .Select(item => item.OutputFilePath)
            .LastOrDefault(path => !string.IsNullOrWhiteSpace(path) && File.Exists(path));

        if (!string.IsNullOrWhiteSpace(outputFilePath))
        {
            _latestApdlOutputFilePath = outputFilePath;
            ApdlOutputPath = $"输出文件路径：{outputFilePath}";
            ApdlPreviewContent = File.ReadAllText(outputFilePath);
            AppendLog("已加载 APDL 修改文件预览。");
        }
        else
        {
            ApdlOutputPath = "输出文件路径：未找到生成文件";
            ApdlPreviewContent = "未找到可预览的 APDL 输出文件。";
        }

        _openApdlOutputFileCommand.RaiseCanExecuteChanged();
        _generateApdlCommand.RaiseCanExecuteChanged();
        return Task.CompletedTask;
    }

    private Task OpenApdlOutputFileAsync()
    {
        if (string.IsNullOrWhiteSpace(_latestApdlOutputFilePath) || !File.Exists(_latestApdlOutputFilePath))
        {
            AppendLog("无法打开输出文件：文件不存在。");
            return Task.CompletedTask;
        }

        Process.Start(new ProcessStartInfo
        {
            FileName = _latestApdlOutputFilePath,
            UseShellExecute = true
        });
        AppendLog($"已打开输出文件：{_latestApdlOutputFilePath}");
        return Task.CompletedTask;
    }

    private async Task TestLlmConnectionAsync()
    {
        const string testPrompt = "请只回复 pong";

        SetLlmRuntimeStatus("连接中...", "正在执行 ChatGPT 详细连通性测试...");
        AppendLog("[LLM Test] 开始测试大模型连接。");
        var result = await _llmService.TestConnectionAsync(testPrompt);

        AppendLog($"[LLM Test] ApiBaseUrl={result.ApiBaseUrl}");
        AppendLog($"[LLM Test] ModelName={result.ModelName}");
        AppendLog($"[LLM Test] ApiKeyExists={result.ApiKeyExists}");
        AppendLog($"[LLM Test] HTTP StatusCode={(result.StatusCode?.ToString() ?? "n/a")}");
        AppendLog($"[LLM Test] ElapsedMilliseconds={(result.ElapsedMilliseconds?.ToString() ?? "n/a")}");
        AppendLog($"[LLM Test] ResponseId={result.ResponseId ?? "n/a"}");
        AppendLog($"[LLM Test] ResponseObject={result.ResponseObject ?? "n/a"}");
        AppendLog($"[LLM Test] ResponseModel={result.ResponseModel ?? "n/a"}");
        AppendLog($"[LLM Test] UsagePromptTokens={(result.UsagePromptTokens?.ToString() ?? "n/a")}");
        AppendLog($"[LLM Test] UsageCompletionTokens={(result.UsageCompletionTokens?.ToString() ?? "n/a")}");
        AppendLog($"[LLM Test] UsageTotalTokens={(result.UsageTotalTokens?.ToString() ?? "n/a")}");
        AppendLog($"[LLM Test] FinishReason={result.FinishReason ?? "n/a"}");
        AppendLog($"[LLM Test] RawAssistantContentPreview={result.RawAssistantContentPreview}");
        AppendLog($"[LLM Test] RawResponsePreview={result.RawResponsePreview}");
        AppendLog($"[LLM Test] ErrorResponsePreview={result.ErrorResponsePreview ?? "n/a"}");
        AppendLog($"[LLM Test] ExceptionType={result.ExceptionType ?? "n/a"}");
        AppendLog($"[LLM Test] ExceptionMessage={result.ExceptionMessage ?? "n/a"}");
        AppendLog($"[LLM Test] InnerExceptionMessage={result.InnerExceptionMessage ?? "n/a"}");

        if (result.Succeeded)
        {
            SetLlmRuntimeStatus("在线", $"ChatGPT 服务已连接（耗时 {result.ElapsedMilliseconds ?? 0} ms），点击可重新检测");
            StatusMessage = "LLM 连接测试成功。";
        }
        else
        {
            SetLlmRuntimeStatus("异常", $"连接测试失败：{result.ExceptionMessage ?? "未知错误"}，点击立即重试");
            StatusMessage = $"LLM 连接测试失败：{result.ExceptionMessage ?? "未知错误"}";
        }

        SaveActiveConversationLogsSnapshot();
    }

    private Task OpenDimensionScanCsvAsync()
    {
        var path = _dimensionScanCatalogService.CsvPath;
        if (!File.Exists(path))
        {
            AppendLog($"扫描结果 CSV 不存在：{path}");
            MappingValidationSummary = "当前还没有可打开的扫描结果 CSV。";
            return Task.CompletedTask;
        }

        Process.Start(new ProcessStartInfo
        {
            FileName = path,
            UseShellExecute = true
        });
        AppendLog($"已打开扫描结果 CSV：{path}");
        return Task.CompletedTask;
    }

    private Task OpenEditableTrussMembersConfigAsync()
    {
        var path = _editableTrussMemberCatalogService.GetConfigPath();
        if (!File.Exists(path))
        {
            AppendLog($"editable-truss-members.json 不存在：{path}");
            MappingValidationSummary = "当前无法打开 editable-truss-members.json。";
            return Task.CompletedTask;
        }

        Process.Start(new ProcessStartInfo
        {
            FileName = path,
            UseShellExecute = true
        });
        AppendLog($"已打开 editable-truss-members.json：{path}");
        return Task.CompletedTask;
    }

    private Task RefreshMappingOptionsAsync()
    {
        RefreshScanState();
        foreach (var item in EditableTrussMemberMappings)
        {
            item.ReloadOptions();
        }

        AppendLog("已刷新参数映射页的扫描结果选项。");
        return Task.CompletedTask;
    }

    private Task SaveParameterMappingsAsync()
    {
        var members = EditableTrussMemberMappings
            .Select(item => item.ToEditableTrussMemberItem())
            .ToList();

        _editableTrussMemberCatalogService.SaveMembers(members);
        _editableTrussMemberCatalogService.Reload();
        AppendLog("已将参数映射页中的绑定结果保存到 editable-truss-members.json。");
        MappingGuideText = "映射已保存。你现在可以再问“我现在可以修改哪些参数？”，或直接输入弦杆截面修改指令。";
        OnPropertyChanged(nameof(EditableTrussMembersConfigPreview));
        return Task.CompletedTask;
    }

    private Task ClearLogsAsync()
    {
        LoadConversationLogEntries([]);
        SaveActiveConversationLogsSnapshot();
        StatusMessage = "已清空当前对话的日志显示。";
        return Task.CompletedTask;
    }

    private async Task ExportLogsAsync()
    {
        var rawBody = BuildSanitizedLogTextForExportOrCopy();
        if (string.IsNullOrWhiteSpace(rawBody))
        {
            StatusMessage = "当前对话暂无可导出的日志。";
            return;
        }

        if (!TryBuildSafeCopyLogText(rawBody, out var safeBody))
        {
            AppendLog("[Privacy] ExportLogSensitiveCheck=Failed ExportCancelled=True");
            StatusMessage = "日志仍包含疑似敏感内容，已取消导出。";
            return;
        }

        var defaultFileName = BuildDefaultLogExportFileName();
        var initialDirectory = ResolveLogExportInitialDirectory();
        var exportPath = SelectLogExportPathHandler is not null
            ? SelectLogExportPathHandler(defaultFileName, initialDirectory)
            : PromptLogExportSavePath(defaultFileName, initialDirectory);

        if (string.IsNullOrWhiteSpace(exportPath))
        {
            StatusMessage = "已取消导出日志。";
            return;
        }

        var exportContent = BuildExportedLogDocumentText(safeBody);

        try
        {
            var directory = Path.GetDirectoryName(exportPath);
            if (!string.IsNullOrWhiteSpace(directory))
            {
                Directory.CreateDirectory(directory);
                _lastLogExportDirectory = directory;
            }

            File.WriteAllText(exportPath, exportContent, new UTF8Encoding(encoderShouldEmitUTF8Identifier: true));
        }
        catch (Exception ex)
        {
            AppendLog($"[LogExport] 导出日志文件失败：{ex.Message}", ex);
            StatusMessage = $"导出日志失败：{ex.Message}";
            return;
        }

        var copiedToClipboard = await TrySetClipboardTextAsync(exportContent);
        var exportedFileName = Path.GetFileName(exportPath);
        StatusMessage = copiedToClipboard
            ? $"日志已导出至 {exportedFileName}，并已同步复制到剪贴板。"
            : $"日志已导出至 {exportedFileName}（剪贴板暂被占用，未同步复制）。";
    }

    private string BuildDefaultLogExportFileName()
    {
        var projectSegment = SanitizeFileNameSegment(ActiveProject?.Name, "未命名项目");
        var convSegment = SanitizeFileNameSegment(_activeConversation?.Title, "当前对话");
        return $"{projectSegment}_{convSegment}_日志_{DateTime.Now:yyyyMMdd_HHmmss}.txt";
    }

    private static string SanitizeFileNameSegment(string? raw, string fallback)
    {
        if (string.IsNullOrWhiteSpace(raw))
        {
            return fallback;
        }

        var invalidChars = Path.GetInvalidFileNameChars();
        var sb = new StringBuilder(raw.Length);
        foreach (var ch in raw.Trim())
        {
            if (Array.IndexOf(invalidChars, ch) >= 0 || char.IsWhiteSpace(ch))
            {
                if (sb.Length > 0 && sb[^1] != '_')
                {
                    sb.Append('_');
                }
            }
            else
            {
                sb.Append(ch);
            }
        }

        var cleaned = sb.ToString().Trim('_', '.', '…');
        if (string.IsNullOrWhiteSpace(cleaned))
        {
            return fallback;
        }

        return cleaned.Length <= 24 ? cleaned : cleaned[..24];
    }

    private string ResolveLogExportInitialDirectory()
    {
        if (!string.IsNullOrWhiteSpace(_lastLogExportDirectory) && Directory.Exists(_lastLogExportDirectory))
        {
            return _lastLogExportDirectory;
        }

        var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        if (!string.IsNullOrWhiteSpace(desktop) && Directory.Exists(desktop))
        {
            return desktop;
        }

        Directory.CreateDirectory(AppPaths.LogsDirectory);
        return AppPaths.LogsDirectory;
    }

    private static string? PromptLogExportSavePath(string defaultFileName, string initialDirectory)
    {
        var dialog = new Microsoft.Win32.SaveFileDialog
        {
            Title = "导出当前对话日志",
            Filter = "文本文件 (*.txt)|*.txt|日志文件 (*.log)|*.log|所有文件 (*.*)|*.*",
            DefaultExt = ".txt",
            AddExtension = true,
            OverwritePrompt = true,
            FileName = defaultFileName,
            InitialDirectory = initialDirectory
        };

        return dialog.ShowDialog() == true ? dialog.FileName : null;
    }

    private string BuildExportedLogDocumentText(string safeLogBody)
    {
        var projectName = SanitizeLogText(ActiveProject?.Name ?? "未指定项目");
        var versionBadge = SanitizeLogText(ActiveProject?.VersionBadgeText ?? "无版本快照");
        var conversationTitle = SanitizeLogText(_activeConversation?.Title ?? "当前对话");
        var header = new StringBuilder();
        header.AppendLine("============================================================");
        header.AppendLine("桥梁检查车智能设计平台 - 单对话运行日志");
        header.AppendLine($"所属项目：{projectName}（{versionBadge}）");
        header.AppendLine($"所属对话：{conversationTitle}");
        header.AppendLine($"导出时间：{DateTime.Now:yyyy-MM-dd HH:mm:ss}");
        header.AppendLine($"日志条数：{LogEntries.Count} 条");
        header.AppendLine("============================================================");
        header.AppendLine();
        header.Append(safeLogBody);
        return header.ToString();
    }

    private async Task CopyCurrentLogsAsync()
    {
        var text = BuildSanitizedLogTextForExportOrCopy();
        if (!string.IsNullOrWhiteSpace(text))
        {
            if (!TryBuildSafeCopyLogText(text, out var safeText))
            {
                AppendLog("[Privacy] CopyLogSensitiveCheck=Failed CopyCancelled=True");
                StatusMessage = "日志仍包含疑似敏感内容，已取消复制。";
                return;
            }

            AppendLog("[Privacy] CopyLogSensitiveCheck=Passed");

            if (await TrySetClipboardTextAsync(safeText))
            {
                AppendLog("[Clipboard] WriteSucceeded=True");
                if (TryValidateClipboardReadback(out var clipboardContentRedacted))
                {
                    AppendLog("[Clipboard] ReadbackAvailable=True");
                    AppendLog($"[Privacy] ClipboardContentRedacted={clipboardContentRedacted}");
                }
                else
                {
                    AppendLog("[Clipboard] ReadbackAvailable=False");
                    AppendLog("[Privacy] ClipboardContentRedacted=Unknown");
                }

                StatusMessage = "当前日志已复制到剪贴板。";
            }
            else
            {
                AppendLog("[Clipboard] WriteSucceeded=False");
                StatusMessage = "剪贴板暂时被占用，请稍后重试。";
            }
        }

        return;
    }

    private Task OpenLogFileAsync()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(_logFilePath)!);
        if (!File.Exists(_logFilePath))
        {
            File.WriteAllText(_logFilePath, string.Empty, Encoding.UTF8);
        }

        Process.Start(new ProcessStartInfo
        {
            FileName = _logFilePath,
            UseShellExecute = true
        });
        return Task.CompletedTask;
    }

    private Task ShowErrorsOnlyAsync()
    {
        SelectedLogLevel = "Error";
        return Task.CompletedTask;
    }

    private Task OpenManualTrussMappingGuideAsync()
    {
        IsAdvancedDebugExpanded = true;
        MappingGuideText = "当前可编辑参数已经由系统固定配置完成映射，无需手动选择零件或尺寸。";
        AddAssistantMessage("""
当前可编辑参数已经由系统固定配置完成映射，无需手动选择零件或尺寸。

当前映射状态：
1. 桁架上弦杆截面宽度：已映射，置信度 100%
2. 桁架上弦杆截面高度：已映射，置信度 100%
3. 桁架下弦杆截面宽度：已映射，置信度 100%
4. 桁架下弦杆截面高度：已映射，置信度 100%
5. 壁厚：已映射，置信度 100%

你可以直接输入要修改的参数，例如：“把下弦杆宽度改成 120”。
""");
        return Task.CompletedTask;
    }

    private Task ApplyRecommendedMappingsAsync()
    {
        if (!_trussParameterMappingRecommendationService.TryBuildConfirmedMappings(out var mappings, out var failureMessage))
        {
            MappingValidationSummary = failureMessage;
            AddAssistantMessage(failureMessage);
            return Task.CompletedTask;
        }

        var mappingById = mappings.ToDictionary(item => item.MemberId, StringComparer.OrdinalIgnoreCase);
        foreach (var item in EditableTrussMemberMappings)
        {
            if (mappingById.TryGetValue(item.Id, out var mapping))
            {
                item.ApplyRecommendedMapping(mapping);
            }
        }

        MappingValidationSummary = "已应用推荐映射，请继续验证或保存。";
        AddAssistantMessage(_trussParameterMappingRecommendationService.BuildConfirmPreviewReply(mappings));
        return Task.CompletedTask;
    }

    private Task ValidateParameterMappingsAsync()
    {
        var errors = new List<string>();
        foreach (var item in EditableTrussMemberMappings)
        {
            var result = item.ValidateMapping();
            if (!result.IsValid)
            {
                errors.AddRange(result.Errors);
            }
        }

        MappingValidationSummary = errors.Count == 0
            ? "映射验证通过。"
            : string.Join(Environment.NewLine, errors);
        return Task.CompletedTask;
    }

    private LlmParseResult? DeserializeParseResult(string json)
    {
        if (string.IsNullOrWhiteSpace(json))
        {
            return null;
        }

        var trimmed = json.Trim();

        try
        {
            return JsonSerializer.Deserialize<LlmParseResult>(trimmed, new JsonSerializerOptions
            {
                PropertyNameCaseInsensitive = true
            });
        }
        catch (JsonException)
        {
            if (LooksLikeJsonPayload(trimmed))
            {
                return null;
            }

            return new LlmParseResult
            {
                Reply = trimmed,
                Message = trimmed,
                AssistantText = trimmed,
                Actions = [],
                Commands = []
            };
        }
    }

    private static string ResolveAssistantReply(LlmParseResult? parseResult, string rawResponse)
    {
        var reply = ResolveAssistantReply(parseResult);
        if (!string.IsNullOrWhiteSpace(reply))
        {
            return reply;
        }

        if (TryExtractAssistantReplyFromJson(rawResponse, out var extractedReply))
        {
            return extractedReply;
        }

        var trimmed = rawResponse?.Trim() ?? string.Empty;
        return LooksLikeJsonPayload(trimmed) ? string.Empty : trimmed;
    }

    private static bool HasDispatchCommands(LlmParseResult? parseResult)
    {
        return parseResult?.Actions.Any(action => !string.IsNullOrWhiteSpace(action)) == true;
    }

    private static bool IsBlockedModificationDispatch(LlmParseResult? parseResult)
    {
        if (parseResult is null)
        {
            return false;
        }

        var hasModificationAction = parseResult.Actions.Any(action =>
            string.Equals(action, "update_solidworks_dimensions", StringComparison.OrdinalIgnoreCase));
        if (!hasModificationAction)
        {
            return false;
        }

        return parseResult.Parameters.Count == 0 ||
               parseResult.Parameters.Any(parameter => string.IsNullOrWhiteSpace(parameter.Name)) ||
               parseResult.Parameters.Any(parameter => parameter.Value is null || parameter.Value.Value.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined);
    }

    private static bool IsNegativeOrCancelModificationText(string text)
    {
        var normalized = NormalizeIntentText(text);
        return normalized.Contains("我没让你修改", StringComparison.Ordinal) ||
               normalized.Contains("我也没让你修改", StringComparison.Ordinal) ||
               normalized.Contains("没让你改", StringComparison.Ordinal) ||
               normalized.Contains("不要修改", StringComparison.Ordinal) ||
               normalized.Contains("别修改", StringComparison.Ordinal) ||
               normalized.Contains("不要把", StringComparison.Ordinal) ||
               normalized.Contains("别把", StringComparison.Ordinal) ||
               normalized.Contains("不要改", StringComparison.Ordinal) ||
               normalized.Contains("不改了", StringComparison.Ordinal) ||
               normalized.Equals("取消", StringComparison.Ordinal) ||
               normalized.Equals("取消修改", StringComparison.Ordinal) ||
               normalized.Contains("算了", StringComparison.Ordinal) ||
               normalized.Contains("停止", StringComparison.Ordinal);
    }

    private static bool IsBusinessConfirmationText(string text)
    {
        if (string.IsNullOrWhiteSpace(text) || IsNegativeOrCancelModificationText(text))
        {
            return false;
        }

        var normalized = NormalizeIntentText(text).TrimEnd('。', '！', '.', '!');
        if (normalized is "确认修改" or "确认本次修改" or "确认执行" or "确认执行改模"
            or "直接改" or "直接改吧" or "你直接改吧" or "你直接改了吧" or "改了吧" or "好的直接改")
        {
            return true;
        }

        var hasDigits = normalized.Any(char.IsDigit);
        return !hasDigits && normalized.Length <= 24 &&
               (normalized.StartsWith("确认修改", StringComparison.Ordinal) ||
                normalized.StartsWith("确认本次修改", StringComparison.Ordinal) ||
                normalized.StartsWith("确认执行改模", StringComparison.Ordinal));
    }

    private Task RouteLocallyParsedChordEditAsync(LlmParseResult plan, string input)
    {
        if (TryBuildDeterministicValidationReply(plan, out var validationReply))
        {
            AddAssistantMessage(validationReply);
            AppendConversationHistory(input, validationReply);
            return Task.CompletedTask;
        }

        if (_pendingBusinessPlan is not null)
        {
            ClearPendingBusinessPlan();
        }

        plan.NeedConfirmation = true;
        BindParameters(plan);
        QueueBusinessPlanForConfirmation(plan, input);
        return Task.CompletedTask;
    }

    private static bool IsModificationStatusQueryText(string text)
    {
        var normalized = NormalizeIntentText(text);
        return normalized.Contains("你修改了吗", StringComparison.Ordinal) ||
               normalized.Contains("修改了吗", StringComparison.Ordinal) ||
               normalized.Contains("你有修改吗", StringComparison.Ordinal) ||
               normalized.Contains("改了吗", StringComparison.Ordinal);
    }

    private static bool IsModelStatusQuestion(string text)
    {
        if (ChatTurnRouter.IsModelIdentityQuestion(text)) return false;
        var normalized = NormalizeIntentText(text);
        var hasModelKeyword = normalized.Contains("模型", StringComparison.Ordinal) ||
                              normalized.Contains("装配体", StringComparison.Ordinal) ||
                              normalized.Contains("solidworks", StringComparison.OrdinalIgnoreCase);
        if (!hasModelKeyword)
        {
            return false;
        }

        return (normalized.Contains("打开", StringComparison.Ordinal) && normalized.Contains("吗", StringComparison.Ordinal)) ||
               normalized.Contains("有没有", StringComparison.Ordinal) ||
               normalized.Contains("是否", StringComparison.Ordinal) ||
               normalized.Contains("开着吗", StringComparison.Ordinal) ||
               normalized.EndsWith("了吗", StringComparison.Ordinal) ||
               normalized.EndsWith("吗", StringComparison.Ordinal) ||
               normalized.EndsWith("吗？", StringComparison.Ordinal) ||
               normalized.EndsWith("么", StringComparison.Ordinal) ||
               normalized.EndsWith("么？", StringComparison.Ordinal);
    }

    private string BuildModificationStatusReply()
    {
        return string.IsNullOrWhiteSpace(_lastModifiedParameterSummary)
            ? "我还没有成功执行过模型尺寸修改。"
            : $"刚才已经完成了：{_lastModifiedParameterSummary}。";
    }

    private string BuildModelStatusReply()
    {
        var diag = _solidWorksService.GetSessionDiagnostics();
        return diag.State switch
        {
            SolidWorksSessionState.NotRunning =>
                "当前未检测到运行中的 SolidWorks 进程，工作模型尚未打开。需要打开时，可以直接说“打开当前模型”。",
            SolidWorksSessionState.ProcessRunningComUnavailable =>
                $"{diag.DetailMessage}{Environment.NewLine}建议关闭现有 SolidWorks 窗口后发送“打开当前模型”重新打开（新方式会自动注册系统 COM 通道，后续重启软件也能直接识别）。",
            SolidWorksSessionState.ConnectedNoActiveDocument =>
                "已连接到 SolidWorks，但当前尚未打开任何模型文档。需要打开本项目工作模型时，请说“打开当前模型”。",
            SolidWorksSessionState.ConnectedDifferentDocument when diag.HasOpenWorkingAssemblyInSession =>
                $"{diag.DetailMessage}{Environment.NewLine}工作区目录：{(string.IsNullOrWhiteSpace(_workspaceManager.CurrentAssemblyPath) ? diag.OpenWorkingAssemblyPath : _workspaceManager.CurrentAssemblyPath)}",
            SolidWorksSessionState.ConnectedDifferentDocument =>
                $"{diag.DetailMessage}{Environment.NewLine}请发送“打开当前模型”，切换至本项目隔离工作副本后再进行修改。",
            _ => string.IsNullOrWhiteSpace(_workspaceManager.CurrentAssemblyPath)
                ? $"当前模型已打开：{diag.ActiveDocumentName}。"
                : $"当前模型已打开：{diag.ActiveDocumentName}。{Environment.NewLine}当前装配体路径：{_workspaceManager.CurrentAssemblyPath}"
        };
    }

    private static LlmParseResult BuildResetAndOpenParseResult()
    {
        return new LlmParseResult
        {
            Reply = string.Empty,
            NeedConfirmation = false,
            Actions = new List<string> { "reset_model_workspace", "open_working_model" },
            Commands = new List<string> { "reset_model_workspace", "open_working_model" }
        };
    }

    private static string BuildResetCapabilityReply()
    {
        return """
可以。

如果你想打开一个全新的、未修改过的初始模型，可以这样说：

“重置模型并打开初始模型”
或
“恢复到未修改的初始模型并打开”

注意：这会关闭当前工作模型，并从初始模板重新复制一份新的工作模型。
确认要执行时，请发送：
“确认重置并打开初始模型”
""".Trim();
    }

    private void ClearPendingModificationIntent()
    {
        ClearPendingModificationContext("user_cancel");
        _pendingResetWorkspaceConfirmation = false;
        Parameters.Clear();
        MissingItems.Clear();
        DesignStatus = StatusWaitingInput;
        StatusMessage = "已取消未完成的修改意图。";
        RefreshSummaryProperties();
        RefreshActionState();
    }

    private static string MergeAssistantReplies(string llmReply, string dispatchReply)
    {
        if (string.IsNullOrWhiteSpace(llmReply))
        {
            return dispatchReply.Trim();
        }

        if (string.IsNullOrWhiteSpace(dispatchReply))
        {
            return llmReply.Trim();
        }

        if (string.Equals(llmReply.Trim(), dispatchReply.Trim(), StringComparison.Ordinal))
        {
            return llmReply.Trim();
        }

        return $"{llmReply.Trim()}{Environment.NewLine}{Environment.NewLine}{dispatchReply.Trim()}";
    }

    private string BuildFinalAssistantReply(
        LlmParseResult? parseResult,
        CommandDispatchResult dispatchResult,
        string llmReply,
        string dispatchReply)
    {
        var actions = parseResult?.Actions ?? [];

        if (actions.Any(action => string.Equals(action, "open_working_model", StringComparison.OrdinalIgnoreCase)))
        {
            return BuildOpenModelUserReply(dispatchResult, dispatchReply);
        }

        if (actions.Any(action => string.Equals(action, "update_solidworks_dimensions", StringComparison.OrdinalIgnoreCase)))
        {
            return BuildDimensionModificationUserReply(parseResult, dispatchResult, dispatchReply);
        }

        if (actions.Any(action => string.Equals(action, "query_editable_parameters", StringComparison.OrdinalIgnoreCase)))
        {
            return BuildEditableParametersUserReply(dispatchReply);
        }

        return MergeAssistantReplies(llmReply, dispatchReply);
    }

    private static string BuildBlockedActionSafetyReply(LlmParseResult? parseResult)
    {
        var actions = parseResult?.Actions ?? [];
        if (actions.Any(action => string.Equals(action, "open_working_model", StringComparison.OrdinalIgnoreCase)))
        {
            return "我理解你可能想查看当前模型。为避免误操作，我还没有执行打开动作。如果你确认要打开，请输入：打开当前模型。";
        }

        if (actions.Any(action => string.Equals(action, "update_solidworks_dimensions", StringComparison.OrdinalIgnoreCase)))
        {
            return "我理解你可能想修改模型参数。为避免误操作，我还没有执行修改。请用明确命令说明要修改的构件和目标尺寸，例如：把桁架上弦杆改成 80x80x6。";
        }

        return "我理解你可能在询问如何操作。为避免误操作，我还没有执行任何动作。如果你确认要执行，请用明确命令重新说明。";
    }

    private string BuildEditableParametersUserReply(string dispatchReply)
    {
        var isModelOpened = IsModelOpenForLocalReply();
        var builder = new StringBuilder();
        builder.AppendLine("### 📋 当前可编辑项 · 全车 8 大部位一眼看懂");
        builder.AppendLine();
        builder.AppendLine("您**不需要记任何零件编号或尺寸名**，直接对照下方示意图说出想改的部位就行（软件会自动防碰撞、防报错，改模前先出清单待您确认，原厂模型始终受保护）：");
        builder.AppendLine();
        builder.AppendLine("| 图中编号与部位 | 在车上起什么作用 | 支持怎么改（安全范围） | 直接可以这样说 |");
        builder.AppendLine("| :--- | :--- | :--- | :--- |");
        builder.AppendLine("| **① 主桁架上、下弦杆** | 整车最核心的承力主梁 | 方管/强轴矩形管（`60~100 mm`）和壁厚（`4~8 mm`），横向红管自动跟着防撞 | `把上弦杆改成 70×80×5` |");
        builder.AppendLine("| **② 主桁架腹杆（斜撑/横撑）** | 连接上下弦的斜杆与横杆 | 外观不变，调管壁厚薄（`4~8 mm`） | `把腹杆壁厚改成 4 mm` |");
        builder.AppendLine("| **③ 端部过渡立柱** | 主桁架两端的竖向连接柱 | 外观不变，调管壁厚薄（`4~8 mm`） | `把端柱壁厚改成 4 mm` |");
        builder.AppendLine("| **④ 悬臂端塔架与爬梯** | 悬臂最远端的塔架与爬梯骨架 | 外观不变，调管壁厚薄（`4~8 mm`，**减重最划算**） | `把端部塔架壁厚改成 4 mm` |");
        builder.AppendLine("| **⑤ 上部桥面门架（H150）** | 架在桥面上撑起整车的门架 | 保持轨距不变，调翼缘（`5.5~8.5 mm`）和腹板（`7~10 mm`），内部加劲肋自动跟着修切 | `把门架翼缘改成 6 mm 腹板改成 8 mm` |");
        builder.AppendLine("| **⑥ 全车走道花纹板（三分区）** | 工人站立踩踏的防滑板与侧踢脚板 | 支持中跨/斜坡分调（钢≥`3.5`·铝≥`5.0 mm`）+ 5件防坠踢脚板独立减薄（`2~6 mm`） | `把防坠踢脚板改成 2.5 mm` |");
        builder.AppendLine("| **⑦ 全车安全护栏** | 走道两侧的防护栏杆 | 支持外廓 `30~40 mm`（斜段贴面锁 30 防撞）+ 壁厚 `2.5~4.5 mm` | `把护栏改成 35×35×3.5` |");
        builder.AppendLine("| **⑧ 桁架对接法兰板** | 各段桁架之间的螺栓连接板 | 调钢板厚度（`16~24 mm`） | `把法兰板厚度改成 16 mm` |");
        builder.AppendLine();
        builder.AppendLine("> 💡 **不懂尺寸怎么搭配也没关系**：直接说出您的想法（比如“我想减重但悬臂不能变软”或“载重提到 2.2 吨”），大模型会自动替您搭配这 8 个部位的尺寸并调用本机 ANSYS 算好再请您确认。");
        builder.AppendLine();
        builder.Append(isModelOpened
            ? "下方附有 **整车 8 大可改部位高清示意图**（点击可放大）和 **一键体验按钮**，直接点一个试试看即可！"
            : "下方附有 **整车 8 大可改部位高清示意图**（点击可放大）和 **一键体验按钮**；您也可以直接点击体验（先出清单待您确认，确认后会自动按需打开模型副本）。");
        return builder.ToString().TrimEnd();
    }

    private static IReadOnlyList<ChatSuggestedAction> BuildEditableParametersSuggestedActions() =>
    [
        new ChatSuggestedAction(
            Label: "🤖 不想自己选尺寸？让大模型自主多轮寻优",
            Prompt: "请针对中腐蚀环境下兼顾减重与悬臂抗风刚度，让大模型自主多轮实算寻优（最多2轮）",
            Kind: "Sim"),
        new ChatSuggestedAction(
            Label: "🔧 试试改上部门架（翼缘6 / 腹板8 mm）",
            Prompt: "把门架 H150 翼缘改成 6 mm 腹板改成 8 mm",
            Kind: "Cad"),
        new ChatSuggestedAction(
            Label: "🔧 试试把端部塔架减薄到 4 mm",
            Prompt: "把端部塔架壁厚改成 4 mm",
            Kind: "Cad"),
        new ChatSuggestedAction(
            Label: "🔧 试试走道花纹板减薄到 3.5 mm",
            Prompt: "把走道花纹板厚度改成 3.5 mm",
            Kind: "Cad")
    ];

    private static IReadOnlyList<ChatImageAttachment>? TryBuildEditableZonesGuideAttachments()
    {
        var candidates = new[]
        {
            Path.Combine(AppPaths.BaseDirectory, "Assets", "FiveDomain", "fig_vehicle_editable_zones.png"),
            Path.Combine(AppPaths.ProjectRoot, "Assets", "FiveDomain", "fig_vehicle_editable_zones.png")
        };

        var sourcePath = candidates.FirstOrDefault(File.Exists);
        if (string.IsNullOrWhiteSpace(sourcePath))
        {
            return null;
        }

        try
        {
            var att = ChatImageAttachmentService.SaveFromFile(sourcePath, scopeFolder: "guide_figures");
            att.FileName = "整车8大可改部位3D实体图解（点击放大）.png";
            return [att];
        }
        catch
        {
            return null;
        }
    }

    private List<string> BuildEditableParameterLines()
    {
        var lines = new List<string>();
        foreach (var member in _editableTrussMemberCatalogService.GetEnabledMembers())
        {
            var capabilities = new List<string>();
            if (_editableTrussMemberCatalogService.CanExecuteFullSectionUpdate(member))
            {
                capabilities.Add("截面规格");
            }
            else
            {
                if (_editableTrussMemberCatalogService.CanExecuteWidthUpdate(member))
                {
                    capabilities.Add("宽度");
                }

                if (_editableTrussMemberCatalogService.CanExecuteHeightUpdate(member))
                {
                    capabilities.Add("高度");
                }
            }

            if (_editableTrussMemberCatalogService.CanExecuteThicknessUpdate(member))
            {
                capabilities.Add("壁厚");
            }

            var displayName = string.IsNullOrWhiteSpace(member.Name)
                ? member.Id
                : member.Name.Trim();
            lines.Add(capabilities.Count == 0
                ? displayName
                : $"{displayName}：可修改{string.Join("、", capabilities)}");
        }

        lines.Add("整车 8 域零干涉扩展白名单（总装实测 71 件 / 435 实例，覆盖 88.66% 整车 Q355B 钢材，含 2 组跨零件防干涉联动）：");
        lines.Add("G2C 70系端框过渡柱（2件/12实例）：锁70×70外廓，可调壁厚 4.0~8.0 mm（零干涉）");
        lines.Add("G3 主桁架50系腹杆（24件/151实例）：锁50×50外廓，全量闭合可调壁厚 4.0~8.0 mm（零干涉）");
        lines.Add("G4 悬臂端部塔架与上下爬梯（11件/108实例）：锁50×50外廓，100%闭合可调壁厚 4.0~8.0 mm（零干涉）");
        lines.Add("G5 上部固定/活动门架H150（5件/44实例）：锁150×150外廓，可调翼缘 5.5~8.5 mm、腹板 7.0~10.0 mm，自动联动修切 24 件内焊加劲肋与 8 件角部筋板");
        lines.Add("G6 全车走道花纹板与端平台板（11件/45实例，含3件折弯双壁厚板）：纯钢 3.5~8.0 mm 或 5052 铝板 5.0~8.0 mm");
        lines.Add("G7 全车30×30安全护栏（4件/12实例）：锁30×30外廓，可调壁厚 2.5~4.5 mm");
        lines.Add("G8 桁架分段对接法兰板（3件/24实例）：可调板厚 16.0~24.0 mm（已隔离29号凸台法兰）");

        return lines;
    }

    private static string TruncateForLog(string value)
    {
        if (string.IsNullOrEmpty(value))
        {
            return string.Empty;
        }

        return value.Length <= 500 ? value : value[..500];
    }

    private async Task<CommandDispatchResult> TryDispatchCommandsAsync(LlmParseResult? parseResult, ActiveConversationTask? task = null)
    {
        if (parseResult is null)
        {
            return CommandDispatchResult.NotHandled;
        }

        var ct = task?.Cancellation.Token ?? CancellationToken.None;
        return await _commandDispatcher.ExecuteAsync(
            parseResult,
            Parameters.ToList(),
            _lastSubmittedInput,
            message => AppendLogForTask(task, message),
            ct);
    }

    private void BindParameters(LlmParseResult? parseResult)
    {
        Parameters.Clear();
        MissingItems.Clear();

        if (parseResult is null)
        {
            DesignStatus = StatusFailed;
            StatusMessage = "模型返回的 JSON 无法解析。";
            return;
        }

        var mappedParameters = parseResult.Parameters.Select(MapToParameterItem).ToList();
        var enrichedParameters = _parameterDictionaryService.EnrichParameters(mappedParameters);
        foreach (var item in enrichedParameters)
        {
            Parameters.Add(item);
            AppendLog($"参数 {item.Name} 的映射状态为 {item.MappingStatus}");
        }

        foreach (var question in parseResult.Questions)
        {
            MissingItems.Add(question);
            AppendLog($"待确认问题：{question}");
        }

        if (parseResult.NeedConfirmation || Parameters.Count == 0 || Parameters.Any(parameter => string.IsNullOrWhiteSpace(parameter.Value)))
        {
            DesignStatus = StatusWaitingInput;
            StatusMessage = MissingItems.Count > 0 ? "参数尚不完整，请继续补充。" : "尚未识别到完整参数。";
        }
        else
        {
            DesignStatus = StatusPendingConfirmation;
            StatusMessage = HasExecutableMappings()
                ? "参数已识别完成，等待你确认后生成 SolidWorks 模型。"
                : "参数已识别完成，当前阶段仅保留桁架参数识别结果。";
        }

        AppendLog($"动作列表：{(parseResult.Actions.Count == 0 ? "无" : string.Join("、", parseResult.Actions))}");
        RefreshSummaryProperties();
        RefreshActionState();
    }

    private static string ResolveAssistantReply(LlmParseResult? parseResult)
    {
        if (parseResult is null)
        {
            return string.Empty;
        }

        if (!string.IsNullOrWhiteSpace(parseResult.Reply))
        {
            return parseResult.Reply.Trim();
        }

        if (!string.IsNullOrWhiteSpace(parseResult.Message))
        {
            return parseResult.Message.Trim();
        }

        if (!string.IsNullOrWhiteSpace(parseResult.AssistantText))
        {
            return parseResult.AssistantText.Trim();
        }

        if (parseResult.Questions.Count > 0)
        {
            return string.Join(Environment.NewLine, parseResult.Questions.Where(item => !string.IsNullOrWhiteSpace(item)));
        }

        return string.Empty;
    }

    private string RewriteReplyOnlyAssistantReplyIfNeeded(
        string llmReply,
        string userInput,
        ReplyOnlyIntentContext replyOnlyIntent)
    {
        return RewriteAssistantReplyIfExecutionNotSucceeded(
            llmReply,
            userInput,
            parseResult: null,
            actionRequested: false,
            handled: false,
            succeeded: false,
            fallbackReply: !string.IsNullOrWhiteSpace(replyOnlyIntent.FallbackReply)
                ? replyOnlyIntent.FallbackReply
                : BuildQuestionOnlySafetyReply(userInput));
    }

    private string RewriteAssistantReplyIfExecutionNotSucceeded(
        string reply,
        string userInput,
        LlmParseResult? parseResult,
        bool actionRequested,
        bool handled,
        bool succeeded,
        string? fallbackReply = null)
    {
        if (succeeded)
        {
            return reply;
        }

        var isModelCurrentlyOpen = !actionRequested && IsModelOpenForLocalReply();
        if (!string.IsNullOrWhiteSpace(reply) && !ContainsUnsafeSuccessClaim(reply, isModelCurrentlyOpen))
        {
            return reply;
        }

        AppendLog("[IntentGuard] FallbackLocalReply=True");
        AppendLog(string.IsNullOrWhiteSpace(reply)
            ? "[IntentGuard] FallbackReason=LLMFailed"
            : "[IntentGuard] FallbackReason=UnsafeLlmReply");
        AppendLog(handled
            ? "[IntentGuard] ActionExecutionFailedOrCancelled=True"
            : actionRequested
                ? "[IntentGuard] ActionExecutionSkipped=True"
                : "[IntentGuard] ActionExecutionNotRequested=True");

        if (!string.IsNullOrWhiteSpace(fallbackReply))
        {
            return fallbackReply;
        }

        if (actionRequested)
        {
            return BuildBlockedActionSafetyReply(parseResult);
        }

        return BuildQuestionOnlySafetyReply(userInput);
    }

    private static bool ContainsUnsafeSuccessClaim(string reply, bool isModelCurrentlyOpen = false)
    {
        if (string.IsNullOrWhiteSpace(reply))
        {
            return false;
        }

        if (reply.Contains("已为你打开", StringComparison.Ordinal) ||
            reply.Contains("已帮你", StringComparison.Ordinal) ||
            reply.Contains("已执行", StringComparison.Ordinal) ||
            reply.Contains("已经执行", StringComparison.Ordinal) ||
            reply.Contains("执行完成", StringComparison.Ordinal) ||
            reply.Contains("已处理", StringComparison.Ordinal) ||
            reply.Contains("处理完成", StringComparison.Ordinal) ||
            reply.Contains("已更新", StringComparison.Ordinal) ||
            reply.Contains("更新完成", StringComparison.Ordinal) ||
            reply.Contains("已完成修改", StringComparison.Ordinal) ||
            reply.Contains("已经修改", StringComparison.Ordinal) ||
            reply.Contains("修改完成", StringComparison.Ordinal) ||
            reply.Contains("已保存", StringComparison.Ordinal) ||
            reply.Contains("已经保存", StringComparison.Ordinal) ||
            reply.Contains("操作完成", StringComparison.Ordinal))
        {
            return true;
        }

        if (!isModelCurrentlyOpen &&
            (reply.Contains("已打开", StringComparison.Ordinal) ||
             reply.Contains("已经打开", StringComparison.Ordinal) ||
             reply.Contains("模型已打开", StringComparison.Ordinal)))
        {
            return true;
        }

        if (Regex.IsMatch(
                reply,
                @"(?:已|已经)完成(?:本次|该|此次|模型|尺寸|截面|壁厚|参数|改模|修改|更新|打开|保存|操作|执行)",
                RegexOptions.CultureInvariant))
        {
            return true;
        }

        return false;
    }

    private static string BuildQuestionOnlySafetyReply(string input)
    {
        var normalized = NormalizeIntentText(input);
        if (IsOpenModelCapabilityQuestion(input, normalized))
        {
            return "可以帮助打开当前工作模型。如果你要执行打开，请直接输入：打开当前模型。";
        }

        return "我可以先为你解释当前能力和操作方式；如果你要执行模型操作，请直接给出明确命令。";
    }

    private bool TryBuildDeterministicUpperChordParseResult(
        string input,
        out LlmParseResult parseResult,
        out string clarificationReply)
    {
        parseResult = new LlmParseResult();
        clarificationReply = string.Empty;

        var normalized = NormalizeIntentText(input);
        var explicitlyMentionsUpperChord = MentionsUpperChord(normalized);
        var explicitlyMentionsLowerChord = MentionsLowerChord(normalized);
        var hasContextualThickness = TryExtractThicknessValue(input, out var contextualThickness);
        var thicknessOnlyWithoutMember = !explicitlyMentionsUpperChord &&
                                         !explicitlyMentionsLowerChord &&
                                         hasContextualThickness &&
                                         !DeterministicSectionSpecRegex.IsMatch(input);

        if (!explicitlyMentionsUpperChord && !thicknessOnlyWithoutMember)
        {
            return false;
        }

        var resolvedToUpperChord = explicitlyMentionsUpperChord;
        var resolvedMemberKey = "upper_chord";
        var resolvedMemberDisplayName = "桁架上弦杆";
        if (explicitlyMentionsLowerChord)
        {
            resolvedMemberKey = "lower_chord";
            resolvedMemberDisplayName = "桁架下弦杆";
        }

        if (!resolvedToUpperChord && thicknessOnlyWithoutMember)
        {
            if (TryResolveMostRecentModifiedChordMember(out resolvedMemberKey, out resolvedMemberDisplayName))
            {
                resolvedToUpperChord = string.Equals(resolvedMemberKey, "upper_chord", StringComparison.OrdinalIgnoreCase);
                AppendLog($"[Intent] ImplicitWallThicknessResolvedTo={resolvedMemberKey}");
            }
            else
            {
                return false;
            }
        }

        if (!resolvedToUpperChord && !string.Equals(resolvedMemberKey, "lower_chord", StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        var parameters = new List<LlmParsedParameter>();
        if (TryExtractSectionValues(input, out var width, out var height, out var thickness))
        {
            parameters.Add(CreateParsedParameter(
                string.Equals(resolvedMemberKey, "lower_chord", StringComparison.OrdinalIgnoreCase)
                    ? "truss_bottom_chord_section_width"
                    : "truss_top_chord_section_width",
                $"{resolvedMemberDisplayName}截面宽度",
                width));
            parameters.Add(CreateParsedParameter(
                string.Equals(resolvedMemberKey, "lower_chord", StringComparison.OrdinalIgnoreCase)
                    ? "truss_bottom_chord_section_height"
                    : "truss_top_chord_section_height",
                $"{resolvedMemberDisplayName}截面高度",
                height));
            if (thickness.HasValue)
            {
                parameters.Add(CreateParsedParameter(
                    string.Equals(resolvedMemberKey, "lower_chord", StringComparison.OrdinalIgnoreCase)
                        ? "truss_bottom_chord_wall_thickness"
                        : "truss_top_chord_wall_thickness",
                    $"{resolvedMemberDisplayName}壁厚",
                    thickness.Value));
            }
            else if (TryExtractThicknessValue(input, out var supplementalThickness))
            {
                parameters.Add(CreateParsedParameter(
                    string.Equals(resolvedMemberKey, "lower_chord", StringComparison.OrdinalIgnoreCase)
                        ? "truss_bottom_chord_wall_thickness"
                        : "truss_top_chord_wall_thickness",
                    $"{resolvedMemberDisplayName}壁厚",
                    supplementalThickness));
            }
        }
        else if (TryExtractThicknessValue(input, out var thicknessOnly))
        {
            parameters.Add(CreateParsedParameter(
                string.Equals(resolvedMemberKey, "lower_chord", StringComparison.OrdinalIgnoreCase)
                    ? "truss_bottom_chord_wall_thickness"
                    : "truss_top_chord_wall_thickness",
                $"{resolvedMemberDisplayName}壁厚",
                thicknessOnly));
        }

        if (parameters.Count == 0)
        {
            return false;
        }

        parseResult = CreateDeterministicParseResult($"已识别为{resolvedMemberDisplayName}参数修改命令。", parameters);
        return true;
    }

    private bool TryBuildDeterministicLowerChordParseResult(
        string input,
        out LlmParseResult parseResult)
    {
        parseResult = new LlmParseResult();

        if (!_trussMemberCommandParser.TryParse(input, out var trussParseResult))
        {
            return false;
        }

        if (trussParseResult.TargetMemberIds.Count == 0 ||
            trussParseResult.TargetMemberIds.Any(memberId =>
                !memberId.StartsWith("lower_chord", StringComparison.OrdinalIgnoreCase) &&
                !string.Equals(memberId, EditableTrussMemberCatalogService.LowerTrussMemberId, StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        var isDedicatedLowerTruss = trussParseResult.TargetMemberIds.All(memberId =>
            string.Equals(memberId, EditableTrussMemberCatalogService.LowerTrussMemberId, StringComparison.OrdinalIgnoreCase));
        var targetDisplayName = isDedicatedLowerTruss ? "下桁架" : "桁架下弦杆";

        var parameters = new List<LlmParsedParameter>();
        if (trussParseResult.Width.HasValue)
        {
            parameters.Add(CreateParsedParameter(
                isDedicatedLowerTruss
                    ? "lower_truss_section_width"
                    : "truss_bottom_chord_section_width",
                $"{targetDisplayName}截面宽度",
                trussParseResult.Width.Value));
        }

        if (trussParseResult.Height.HasValue)
        {
            parameters.Add(CreateParsedParameter(
                isDedicatedLowerTruss
                    ? "lower_truss_section_height"
                    : "truss_bottom_chord_section_height",
                $"{targetDisplayName}截面高度",
                trussParseResult.Height.Value));
        }

        if (trussParseResult.Thickness.HasValue)
        {
            parameters.Add(CreateParsedParameter(
                isDedicatedLowerTruss
                    ? "lower_truss_wall_thickness"
                    : "truss_bottom_chord_wall_thickness",
                $"{targetDisplayName}壁厚",
                trussParseResult.Thickness.Value));
        }

        if (parameters.Count == 0)
        {
            return false;
        }

        parseResult = CreateDeterministicParseResult(
            isDedicatedLowerTruss ? "已识别为下桁架参数修改命令。" : "已识别为桁架下弦杆参数修改命令。",
            parameters);
        return true;
    }

    private bool TryBuildDeterministicLowerTrussParseResult(
        string input,
        out LlmParseResult parseResult)
    {
        parseResult = new LlmParseResult();

        var normalized = NormalizeIntentText(input);
        if (!IsDedicatedLowerTrussIntent(normalized))
        {
            return false;
        }

        if (!TryExtractSectionValues(input, out var width, out var height, out var thickness))
        {
            return false;
        }

        decimal effectiveThickness;
        if (thickness.HasValue)
        {
            effectiveThickness = thickness.Value;
        }
        else if (TryExtractThicknessValue(input, out var supplementalThickness))
        {
            effectiveThickness = supplementalThickness;
        }
        else
        {
            return false;
        }

        var parameters = new List<LlmParsedParameter>
        {
            CreateParsedParameter("lower_truss_section_width", "下桁架截面宽度", width),
            CreateParsedParameter("lower_truss_section_height", "下桁架截面高度", height),
            CreateParsedParameter("lower_truss_wall_thickness", "下桁架壁厚", effectiveThickness)
        };

        parseResult = CreateDeterministicParseResult("已识别为下桁架参数修改命令。", parameters);
        return true;
    }

    private static bool IsDeterministicLowerTrussParse(LlmParseResult parseResult)
    {
        return parseResult.Parameters.Any(parameter =>
            string.Equals(parameter.Name, "lower_truss_section_width", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(parameter.Name, "lower_truss_section_height", StringComparison.OrdinalIgnoreCase) ||
            string.Equals(parameter.Name, "lower_truss_wall_thickness", StringComparison.OrdinalIgnoreCase));
    }

    private static bool IsDedicatedLowerTrussIntent(string normalized)
    {
        var mentionsLowerTruss =
            normalized.Contains("下桁架", StringComparison.OrdinalIgnoreCase) ||
            normalized.Contains("下部桁架", StringComparison.OrdinalIgnoreCase) ||
            normalized.Contains("下层桁架", StringComparison.OrdinalIgnoreCase);

        if (!mentionsLowerTruss)
        {
            return false;
        }

        return !normalized.Contains("下弦杆", StringComparison.OrdinalIgnoreCase) &&
               !normalized.Contains("下弦", StringComparison.OrdinalIgnoreCase) &&
               !normalized.Contains("底弦", StringComparison.OrdinalIgnoreCase) &&
               !normalized.Contains("桁架下弦杆", StringComparison.OrdinalIgnoreCase) &&
               !normalized.Contains("下部弦杆", StringComparison.OrdinalIgnoreCase) &&
               !normalized.Contains("全部下弦杆", StringComparison.OrdinalIgnoreCase) &&
               !normalized.Contains("三根下弦杆", StringComparison.OrdinalIgnoreCase);
    }

    private static bool TryGetMatchedLowerTrussKeyword(string normalized, out string keyword)
    {
        foreach (var candidate in new[] { "下桁架", "下部桁架", "下层桁架" })
        {
            if (normalized.Contains(candidate, StringComparison.OrdinalIgnoreCase))
            {
                keyword = candidate;
                return true;
            }
        }

        keyword = string.Empty;
        return false;
    }

    private static bool TryExtractSectionValues(
        string input,
        out decimal width,
        out decimal height,
        out decimal? thickness)
    {
        width = 0;
        height = 0;
        thickness = null;

        var match = DeterministicSectionSpecRegex.Match(input);
        if (!match.Success)
        {
            return false;
        }

        if (!decimal.TryParse(match.Groups["width"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out width) ||
            !decimal.TryParse(match.Groups["height"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out height))
        {
            return false;
        }

        if (match.Groups["thickness"].Success &&
            decimal.TryParse(match.Groups["thickness"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsedThickness))
        {
            thickness = parsedThickness;
        }

        return true;
    }

    private static bool TryExtractThicknessValue(string input, out decimal thickness)
    {
        thickness = 0;
        var match = DeterministicThicknessRegex.Match(input);
        return match.Success &&
               decimal.TryParse(match.Groups["value"].Value, NumberStyles.Float, CultureInfo.InvariantCulture, out thickness);
    }

    private static bool MentionsUpperChord(string normalizedInput)
    {
        return normalizedInput.Contains("桁架上弦杆", StringComparison.Ordinal) ||
               normalizedInput.Contains("上弦杆", StringComparison.Ordinal) ||
               normalizedInput.Contains("桁架上弦", StringComparison.Ordinal) ||
               normalizedInput.Contains("上弦方管", StringComparison.Ordinal);
    }

    private static bool MentionsLowerChord(string normalizedInput)
    {
        return normalizedInput.Contains("桁架下弦杆", StringComparison.Ordinal) ||
               normalizedInput.Contains("下弦杆", StringComparison.Ordinal) ||
               normalizedInput.Contains("桁架下弦", StringComparison.Ordinal) ||
               normalizedInput.Contains("下弦方管", StringComparison.Ordinal);
    }

    private bool ShouldResolveImplicitThicknessToUpperChord()
    {
        if (_lastModifiedRegion == TrussRegion.UpperTruss && _lastModifiedRegion != TrussRegion.LowerTruss)
        {
            return true;
        }

        return _hasModifiedUpperTruss &&
               !_hasModifiedLowerTruss &&
               _lastModifiedDimensionKind.HasFlag(ModifiedDimensionKind.SectionSize | ModifiedDimensionKind.WallThickness);
    }

    private bool TryResolveMostRecentModifiedChordMember(out string memberKey, out string displayName)
    {
        memberKey = string.Empty;
        displayName = string.Empty;

        switch (_lastModifiedRegion)
        {
            case TrussRegion.UpperTruss:
                memberKey = "upper_chord";
                displayName = "桁架上弦杆";
                return true;
            case TrussRegion.LowerTruss:
                memberKey = "lower_chord";
                displayName = "桁架下弦杆";
                return true;
            default:
                return false;
        }
    }

    private string? TryResolveGlobalWallThicknessParameterName()
    {
        try
        {
            var definition = _parameterDictionaryService.LoadDefinitions().FirstOrDefault(item =>
                string.Equals(item.Name, "wall_thickness", StringComparison.OrdinalIgnoreCase));
            return definition?.Name;
        }
        catch
        {
            return null;
        }
    }

    private static LlmParseResult CreateDeterministicParseResult(string reply, IReadOnlyList<LlmParsedParameter> parameters)
    {
        return new LlmParseResult
        {
            Reply = reply,
            Message = reply,
            AssistantText = reply,
            NeedConfirmation = false,
            Actions = ["update_solidworks_dimensions"],
            Commands = ["update_solidworks_dimensions"],
            Parameters = parameters.ToList()
        };
    }

    private static LlmParsedParameter CreateParsedParameter(string name, string displayName, decimal value)
    {
        return new LlmParsedParameter
        {
            Name = name,
            DisplayName = displayName,
            Value = CreateNumericJsonElement(value),
            Unit = "mm",
            Confidence = 1.0,
            Target = ["solidworks"]
        };
    }

    private static JsonElement CreateNumericJsonElement(decimal value)
    {
        using var document = JsonDocument.Parse(value.ToString(CultureInfo.InvariantCulture));
        return document.RootElement.Clone();
    }

    private static bool TryBuildDeterministicValidationReply(LlmParseResult parseResult, out string reply)
    {
        reply = string.Empty;
        var groups = new (string WidthName, string HeightName, string ThicknessName, decimal MaxThickness)[]
        {
            ("truss_top_chord_section_width", "truss_top_chord_section_height", "truss_top_chord_wall_thickness", 12m),
            ("truss_bottom_chord_section_width", "truss_bottom_chord_section_height", "truss_bottom_chord_wall_thickness", 12m),
            ("lower_truss_section_width", "lower_truss_section_height", "lower_truss_wall_thickness", 20m)
        };

        foreach (var group in groups)
        {
            var width = TryGetDeterministicParameterValue(parseResult, group.WidthName);
            var height = TryGetDeterministicParameterValue(parseResult, group.HeightName);
            var thickness = TryGetDeterministicParameterValue(parseResult, group.ThicknessName);
            if (!thickness.HasValue)
            {
                continue;
            }

            if (thickness.Value <= 0m || thickness.Value > group.MaxThickness)
            {
                reply = "壁厚数值超出允许范围，已取消修改。请确认截面尺寸和壁厚。";
                return true;
            }

            if ((width.HasValue && width.Value - (2m * thickness.Value) <= 0m) ||
                (height.HasValue && height.Value - (2m * thickness.Value) <= 0m))
            {
                reply = "壁厚数值过大（已不小于截面宽度或高度的一半），已取消修改。请确认截面尺寸和壁厚。";
                return true;
            }
        }

        return false;
    }

    private static decimal? TryGetDeterministicParameterValue(LlmParseResult parseResult, string parameterName)
    {
        var parameter = parseResult.Parameters.FirstOrDefault(item =>
            string.Equals(item.Name, parameterName, StringComparison.OrdinalIgnoreCase));
        return parameter is null ? null : TryGetDecimalValue(parameter.Value);
    }

    private static bool TryExtractAssistantReplyFromJson(string rawResponse, out string reply)
    {
        reply = string.Empty;
        if (string.IsNullOrWhiteSpace(rawResponse))
        {
            return false;
        }

        try
        {
            using var document = JsonDocument.Parse(rawResponse);
            var root = document.RootElement;
            foreach (var propertyName in new[] { "reply", "message", "assistantText" })
            {
                if (root.ValueKind == JsonValueKind.Object &&
                    root.TryGetProperty(propertyName, out var property) &&
                    property.ValueKind == JsonValueKind.String)
                {
                    var value = property.GetString()?.Trim() ?? string.Empty;
                    if (!string.IsNullOrWhiteSpace(value))
                    {
                        reply = value;
                        return true;
                    }
                }
            }
        }
        catch (JsonException)
        {
            return false;
        }

        return false;
    }

    private static bool LooksLikeJsonPayload(string value)
    {
        if (string.IsNullOrWhiteSpace(value))
        {
            return false;
        }

        var trimmed = value.TrimStart();
        return trimmed.StartsWith("{", StringComparison.Ordinal) ||
               trimmed.StartsWith("[", StringComparison.Ordinal) ||
               trimmed.StartsWith("```", StringComparison.Ordinal);
    }

    private void BuildAssistantReply()
    {
        if (DesignStatus == StatusPendingConfirmation)
        {
            var summary = Parameters.Count == 0
                ? "暂未识别到参数。"
                : string.Join("。", Parameters.Select(parameter =>
                    $"{ResolveParameterDisplayName(parameter)} = {parameter.Value} {parameter.Unit}".Trim()));

            var followUp = HasExecutableMappings()
                ? "如果这些参数无误，请点击“确认并生成 SolidWorks 模型”。"
                : "当前阶段将先保留这些参数识别结果，不会凭空修改 SolidWorks 模型。";
            AddAssistantMessage($"我已识别到以下设计参数：{summary}。{followUp}");
            return;
        }

        if (MissingItems.Count > 0)
        {
            AddAssistantMessage($"我还需要你补充以下信息：{string.Join("。", MissingItems)}");
            return;
        }

        AddAssistantMessage("我还没有获得足够的设计参数，请继续描述模型类型、尺寸和目标。");
    }

    private void HandleLocalNextStepGuidance(string reason)
    {
        var message = BuildNextStepSuggestionMessage();
        AppendLog($"[NextStep] Local next-step guidance handled {reason}");
        AppendLog($"[NextStep] WorkflowStage={_workflowStage}");
        AppendLog($"[NextStep] HasUnsavedModelChanges={_hasUnsavedModelChanges}");
        AppendLog($"[NextStep] LastModifiedParameterSummary={FormatSessionLogValue(_lastModifiedParameterSummary)}");
        AppendLog($"[NextStep] GeneratedMessage={message.Replace(Environment.NewLine, " ", StringComparison.Ordinal)}");
        AddAssistantMessage(message);
    }

    private bool TryHandleDispatchedNextStepGuidance(LlmParseResult? parseResult)
    {
        if (parseResult?.Actions is null || parseResult.Actions.Count == 0)
        {
            return false;
        }

        if (!parseResult.Actions.Any(action => string.Equals(action, "next_step_guidance", StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        AppendLog("[NextStep] next_step_guidance action intercepted after parse");
        HandleLocalNextStepGuidance("after parse");
        return true;
    }

    private void UpdateWorkflowStateFromDispatchResult(LlmParseResult? parseResult, CommandDispatchResult dispatchResult)
    {
        if (!dispatchResult.Handled)
        {
            return;
        }

        var actions = parseResult?.Actions ?? [];
        var isModificationAction = actions.Any(action => string.Equals(action, "update_solidworks_dimensions", StringComparison.OrdinalIgnoreCase));
        var isOpenModelAction = actions.Any(action => string.Equals(action, "open_working_model", StringComparison.OrdinalIgnoreCase));
        var isQueryEditableParametersAction = actions.Any(action => string.Equals(action, "query_editable_parameters", StringComparison.OrdinalIgnoreCase));
        var isSaveAction = actions.Any(action => string.Equals(action, "save_model", StringComparison.OrdinalIgnoreCase) || string.Equals(action, "save", StringComparison.OrdinalIgnoreCase));
        var dispatchSucceeded = dispatchResult.Succeeded;

        AppendLog($"[Workflow] IsModificationAction={isModificationAction}");
        AppendLog($"[Workflow] DispatchSucceeded={dispatchSucceeded}");

        if (isOpenModelAction && dispatchSucceeded)
        {
            _workflowStage = AssistantWorkflowStage.ModelOpenedIdle;
            _hasUnsavedModelChanges = false;
            _hasQueriedEditableParameters = false;
            _lastSuccessfulActionSummary = "当前模型已经打开";
            if (_projectStore is not null && ActiveProject is { } openedProject)
            {
                openedProject.IsWorkspaceMaterialized = true;
                _projectStore.SaveProject(openedProject);
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
            }
        }
        else if (isOpenModelAction && _workspaceManager.IsWorkspaceInitialized &&
                 _projectStore is not null && ActiveProject is { IsWorkspaceMaterialized: false } materializedProject)
        {
            materializedProject.IsWorkspaceMaterialized = true;
            _projectStore.SaveProject(materializedProject);
            RefreshProjectHudProperties();
            RebuildProjectSidebarItems();
        }

        if (actions.Any(action => string.Equals(action, "reset_model_workspace", StringComparison.OrdinalIgnoreCase)) && dispatchSucceeded)
        {
            if (_projectStore is not null && ActiveProject is { } resetProject)
            {
                _projectStore.ResetProjectSnapshotToBaseline(resetProject);
                TrySyncProjectToApdlAfterCadCommit(resetProject, task: null);
                SyncVersionHistoryCollection();
                RefreshProjectHudProperties();
                RebuildProjectSidebarItems();
            }
        }

        if (isQueryEditableParametersAction && dispatchSucceeded)
        {
            _hasQueriedEditableParameters = true;
        }

        if (isModificationAction && !dispatchSucceeded)
        {
            _workflowStage = AssistantWorkflowStage.ModificationFailed;
            AppendLog("[Workflow] ModificationSucceeded=False");
            AppendLog($"[Workflow] WorkflowStage={_workflowStage}");
            AppendLog($"[Workflow] HasUnsavedModelChanges={_hasUnsavedModelChanges}");
            return;
        }

        if (isModificationAction && dispatchSucceeded)
        {
            _lastModifiedParameterSummary = BuildModificationSummary(parseResult, dispatchResult);
            _lastSuccessfulActionSummary = _lastModifiedParameterSummary;
            _hasUnsavedModelChanges = false;
            _workflowStage = AssistantWorkflowStage.Saved;
            UpdateModificationProfile(parseResult, _lastModifiedParameterSummary);
            RecordConfirmedModificationIntoProject(parseResult, _lastModifiedParameterSummary);
            ClearPendingModificationContext("modification_succeeded");
            PersistActiveConversationSnapshot();

            AppendLog("[Workflow] ModificationSucceeded=True");
            AppendLog($"[Workflow] LastModifiedParameterSummary={_lastModifiedParameterSummary}");
            AppendLog($"[Workflow] LastSuccessfulActionSummary={_lastSuccessfulActionSummary}");
            AppendLog($"[Workflow] WorkflowStage={_workflowStage}");
            AppendLog($"[Workflow] HasUnsavedModelChanges={_hasUnsavedModelChanges}");
            AppendLog($"[ModificationProfile] ModifiedDimensionKind={FormatModifiedDimensionKind(_lastModifiedDimensionKind)}");
            AppendLog("[Workflow] ClearPendingModificationAfterSuccess=True");
            return;
        }

        if (isSaveAction && dispatchSucceeded)
        {
            _workflowStage = AssistantWorkflowStage.Saved;
            _hasUnsavedModelChanges = false;
            _lastSuccessfulActionSummary = "当前模型已经保存";
            AppendLog("[Workflow] SaveSucceeded=True");
            AppendLog($"[Workflow] WorkflowStage={_workflowStage}");
            AppendLog($"[Workflow] HasUnsavedModelChanges={_hasUnsavedModelChanges}");
        }
    }

    private string BuildModificationSummary(LlmParseResult? parseResult, CommandDispatchResult dispatchResult)
    {
        var fromParameters = TryBuildModificationSummaryFromParameters(parseResult?.Parameters);
        if (!string.IsNullOrWhiteSpace(fromParameters))
        {
            AppendLog($"[Workflow] StructuredModificationSummary={fromParameters}");
            return fromParameters;
        }

        var mergedAssistantReply = MergeAssistantMessages(dispatchResult.AssistantMessages);
        var fromText = TryExtractModificationSummaryFromText(mergedAssistantReply);
        AppendLog($"[Workflow] TextFallbackUsed={!string.IsNullOrWhiteSpace(fromText)}");
        return string.IsNullOrWhiteSpace(fromText) ? "模型参数修改已完成" : fromText;
    }

    private static string TryBuildModificationSummaryFromParameters(IReadOnlyList<LlmParsedParameter>? parameters)
    {
        if (parameters is null || parameters.Count == 0)
        {
            return string.Empty;
        }

        decimal? upperWidth = null;
        decimal? upperHeight = null;
        decimal? upperThickness = null;
        decimal? lowerWidth = null;
        decimal? lowerHeight = null;
        decimal? lowerThickness = null;

        foreach (var parameter in parameters)
        {
            var normalizedName = NormalizeIntentText($"{parameter.Name}{parameter.DisplayName}");
            var value = TryGetDecimalValue(parameter.Value);
            if (value is null)
            {
                continue;
            }

            if (normalizedName.Contains("上弦杆截面宽度", StringComparison.OrdinalIgnoreCase))
            {
                upperWidth = value;
            }
            else if (normalizedName.Contains("上弦杆截面高度", StringComparison.OrdinalIgnoreCase))
            {
                upperHeight = value;
            }
            else if (normalizedName.Contains("上弦杆壁厚", StringComparison.OrdinalIgnoreCase))
            {
                upperThickness = value;
            }
            else if (normalizedName.Contains("下弦杆截面宽度", StringComparison.OrdinalIgnoreCase))
            {
                lowerWidth = value;
            }
            else if (normalizedName.Contains("下桁架截面宽度", StringComparison.OrdinalIgnoreCase))
            {
                lowerWidth = value;
            }
            else if (normalizedName.Contains("下弦杆截面高度", StringComparison.OrdinalIgnoreCase))
            {
                lowerHeight = value;
            }
            else if (normalizedName.Contains("下桁架截面高度", StringComparison.OrdinalIgnoreCase))
            {
                lowerHeight = value;
            }
            else if (normalizedName.Contains("下弦杆壁厚", StringComparison.OrdinalIgnoreCase))
            {
                lowerThickness = value;
            }
            else if (normalizedName.Contains("下桁架壁厚", StringComparison.OrdinalIgnoreCase))
            {
                lowerThickness = value;
            }
        }

        if (upperWidth.HasValue && upperHeight.HasValue)
        {
            return upperThickness.HasValue
                ? $"桁架上弦杆截面 {upperWidth:0.##}mm x {upperHeight:0.##}mm x {upperThickness:0.##}mm"
                : $"桁架上弦杆截面 {upperWidth:0.##}mm x {upperHeight:0.##}mm";
        }

        if (lowerWidth.HasValue && lowerHeight.HasValue)
        {
            return lowerThickness.HasValue
                ? $"桁架下弦杆截面 {lowerWidth:0.##}mm x {lowerHeight:0.##}mm x {lowerThickness:0.##}mm"
                : $"桁架下弦杆截面 {lowerWidth:0.##}mm x {lowerHeight:0.##}mm";
        }

        return string.Empty;
    }

    private string BuildClearModificationUserReply(
        LlmParseResult? parseResult,
        CommandDispatchResult dispatchResult,
        string fallbackReply)
    {
        if (dispatchResult.Succeeded)
        {
            return BuildClearModificationSuccessReply(parseResult);
        }

        var reason = string.IsNullOrWhiteSpace(fallbackReply)
            ? "执行失败，但当前没有返回更详细的错误信息。"
            : fallbackReply.Trim();

        return $"""
修改未完成。

原因：
{reason}

请确认模型已打开，且对应构件支持修改。
""".Trim();
    }

    private string BuildDimensionModificationUserReply(
        LlmParseResult? parseResult,
        CommandDispatchResult dispatchResult,
        string fallbackReply)
    {
        if (dispatchResult.Succeeded &&
            !string.IsNullOrWhiteSpace(fallbackReply) &&
            fallbackReply.Contains("模型路径：", StringComparison.Ordinal) &&
            fallbackReply.Contains("已修改尺寸：", StringComparison.Ordinal))
        {
            return fallbackReply.Trim();
        }

        var friendlyReply = BuildFriendlyParameterModificationSuccessReply(dispatchResult);
        if (!string.IsNullOrWhiteSpace(friendlyReply))
        {
            return BuildContextualModificationSuccessReply(friendlyReply, parseResult);
        }

        return BuildClearModificationUserReply(parseResult, dispatchResult, fallbackReply);
    }

    private string BuildClearModificationSuccessReply(LlmParseResult? parseResult)
    {
        var summary = BuildShortSuccessfulModificationReply(parseResult);
        if (!string.IsNullOrWhiteSpace(summary))
        {
            return BuildContextualModificationSuccessReply(summary, parseResult);
        }

        var details = BuildClearModificationDetails(parseResult);
        if (details.Count == 0)
        {
            return BuildContextualModificationSuccessReply("已完成模型尺寸修改。", parseResult);
        }

        var headline = $"已完成：{string.Join("；", details)}。";
        return BuildContextualModificationSuccessReply(headline, parseResult);
    }

    private string BuildFriendlyParameterModificationSuccessReply(CommandDispatchResult dispatchResult)
    {
        if (!dispatchResult.Succeeded || Parameters.Count == 0)
        {
            return string.Empty;
        }

        var displayLines = Parameters
            .Where(parameter => string.Equals(parameter.MappingStatus, "OK", StringComparison.OrdinalIgnoreCase))
            .Select(parameter => new
            {
                Name = ResolveParameterDisplayName(parameter).Trim(),
                Value = (parameter.Value ?? string.Empty).Trim(),
                Unit = string.IsNullOrWhiteSpace(parameter.Unit) ? "mm" : parameter.Unit.Trim()
            })
            .Where(item => !string.IsNullOrWhiteSpace(item.Name) && !string.IsNullOrWhiteSpace(item.Value))
            .Select(item => $"{item.Name}修改为 {item.Value} {item.Unit}".Trim())
            .Distinct(StringComparer.Ordinal)
            .ToList();

        return displayLines.Count == 1
            ? $"已完成：{displayLines[0]}。"
            : string.Empty;
    }

    private string BuildShortSuccessfulModificationReply(LlmParseResult? parseResult)
    {
        var summary = TryBuildModificationSummaryFromParameters(parseResult?.Parameters);
        if (string.IsNullOrWhiteSpace(summary))
        {
            return string.Empty;
        }

        summary = summary.Replace("截面 ", string.Empty, StringComparison.Ordinal);
        return $"已完成：{summary}。";
    }

    private List<string> BuildClearModificationDetails(LlmParseResult? parseResult)
    {
        var details = new List<string>();
        if (parseResult?.Parameters is null || parseResult.Parameters.Count == 0)
        {
            return details;
        }

        decimal? upperWidth = null;
        decimal? upperHeight = null;
        decimal? upperThickness = null;
        decimal? lowerWidth = null;
        decimal? lowerHeight = null;
        decimal? lowerThickness = null;

        foreach (var parameter in parseResult.Parameters)
        {
            var normalizedName = NormalizeIntentText($"{parameter.Name}{parameter.DisplayName}");
            var value = TryGetDecimalValue(parameter.Value);
            if (value is null)
            {
                continue;
            }

            if (normalizedName.Contains("上弦杆截面宽度", StringComparison.OrdinalIgnoreCase))
            {
                upperWidth = value;
            }
            else if (normalizedName.Contains("上弦杆截面高度", StringComparison.OrdinalIgnoreCase))
            {
                upperHeight = value;
            }
            else if (normalizedName.Contains("上弦杆壁厚", StringComparison.OrdinalIgnoreCase))
            {
                upperThickness = value;
            }
            else if (normalizedName.Contains("下弦杆截面宽度", StringComparison.OrdinalIgnoreCase))
            {
                lowerWidth = value;
            }
            else if (normalizedName.Contains("下弦杆截面高度", StringComparison.OrdinalIgnoreCase))
            {
                lowerHeight = value;
            }
            else if (normalizedName.Contains("下弦杆壁厚", StringComparison.OrdinalIgnoreCase))
            {
                lowerThickness = value;
            }
        }

        AppendClearModificationDetails(details, "桁架上弦杆", upperWidth, upperHeight, upperThickness);
        AppendClearModificationDetails(details, "桁架下弦杆", lowerWidth, lowerHeight, lowerThickness);
        return details;
    }

    private string BuildModelOpenedGuidanceReply() => BuildContextualModelOpenedReply();

    private string BuildOpenModelUserReply(CommandDispatchResult dispatchResult, string fallbackReply)
    {
        if (dispatchResult.Succeeded)
        {
            return BuildModelOpenedGuidanceReply();
        }

        var reason = string.IsNullOrWhiteSpace(fallbackReply)
            ? "打开模型失败，但当前没有返回更详细的错误信息。"
            : fallbackReply.Trim();

        return $"""
模型未能打开。

原因：
{reason}

请确认 SolidWorks 可用，且模型文件路径存在。
""".Trim();
    }

    private static void AppendClearModificationDetails(
        ICollection<string> details,
        string memberName,
        decimal? width,
        decimal? height,
        decimal? thickness)
    {
        if (!width.HasValue && !height.HasValue && !thickness.HasValue)
        {
            return;
        }

        details.Add($"构件：{memberName}");

        if (width.HasValue && height.HasValue)
        {
            details.Add($"截面：{width:0.##}x{height:0.##}");
        }

        if (thickness.HasValue)
        {
            details.Add($"壁厚：{thickness:0.##}mm");
        }
    }

    private static decimal? TryGetDecimalValue(JsonElement? element)
    {
        if (element is null || element.Value.ValueKind == JsonValueKind.Null || element.Value.ValueKind == JsonValueKind.Undefined)
        {
            return null;
        }

        var value = element.Value;
        return value.ValueKind switch
        {
            JsonValueKind.Number when value.TryGetDecimal(out var numericValue) => numericValue,
            JsonValueKind.String when decimal.TryParse(value.GetString(), NumberStyles.Any, CultureInfo.InvariantCulture, out var stringValue) => stringValue,
            JsonValueKind.String when decimal.TryParse(value.GetString(), NumberStyles.Any, CultureInfo.CurrentCulture, out var localValue) => localValue,
            _ => null
        };
    }

    private static string TryExtractModificationSummaryFromText(string text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return string.Empty;
        }

        var match = Regex.Match(text, @"(\d+(?:\.\d+)?)\s*mm\s*[x×]\s*(\d+(?:\.\d+)?)\s*mm(?:\s*[x×]\s*(\d+(?:\.\d+)?)\s*mm)?", RegexOptions.IgnoreCase);
        if (!match.Success)
        {
            return string.Empty;
        }

        return match.Groups[3].Success
            ? $"桁架上弦杆截面 {match.Groups[1].Value}mm x {match.Groups[2].Value}mm x {match.Groups[3].Value}mm"
            : $"桁架上弦杆截面 {match.Groups[1].Value}mm x {match.Groups[2].Value}mm";
    }

    private void UpdateModificationProfile(LlmParseResult? parseResult, string summary)
    {
        var region = InferTrussRegion(parseResult, summary);
        var dimensionKind = InferModifiedDimensionKind(parseResult, summary);

        _lastModifiedRegion = region;
        _lastModifiedDimensionKind = dimensionKind;

        if (region is TrussRegion.UpperTruss or TrussRegion.Both)
        {
            _hasModifiedUpperTruss = true;
        }

        if (region is TrussRegion.LowerTruss or TrussRegion.Both)
        {
            _hasModifiedLowerTruss = true;
        }

        if (dimensionKind.HasFlag(ModifiedDimensionKind.SectionSize))
        {
            _hasModifiedSectionSize = true;
        }

        if (dimensionKind.HasFlag(ModifiedDimensionKind.WallThickness))
        {
            _hasModifiedWallThickness = true;
        }

        AppendLog($"[ModificationProfile] TrussRegion={region}");
        AppendLog($"[ModificationProfile] ModifiedDimensionKind={FormatModifiedDimensionKind(dimensionKind)}");
        AppendLog($"[ModificationProfile] HasModifiedUpperTruss={_hasModifiedUpperTruss}");
        AppendLog($"[ModificationProfile] HasModifiedLowerTruss={_hasModifiedLowerTruss}");
        AppendLog($"[ModificationProfile] HasModifiedSectionSize={_hasModifiedSectionSize}");
        AppendLog($"[ModificationProfile] HasModifiedWallThickness={_hasModifiedWallThickness}");
    }

    private static TrussRegion InferTrussRegion(LlmParseResult? parseResult, string summary)
    {
        var combinedText = BuildCombinedParameterText(parseResult) + summary;
        if ((combinedText.Contains("上桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("上部桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("上层桁架", StringComparison.OrdinalIgnoreCase)) &&
            (combinedText.Contains("下桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("下部桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("下层桁架", StringComparison.OrdinalIgnoreCase)))
        {
            return TrussRegion.Both;
        }

        if (combinedText.Contains("下桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("下部桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("下层桁架", StringComparison.OrdinalIgnoreCase))
        {
            return TrussRegion.LowerTruss;
        }

        if (combinedText.Contains("上桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("上部桁架", StringComparison.OrdinalIgnoreCase) || combinedText.Contains("上层桁架", StringComparison.OrdinalIgnoreCase) || summary.Contains("上弦杆", StringComparison.OrdinalIgnoreCase))
        {
            return TrussRegion.UpperTruss;
        }

        if (summary.Contains("下弦杆", StringComparison.OrdinalIgnoreCase))
        {
            return TrussRegion.LowerTruss;
        }

        return TrussRegion.Unknown;
    }

    private static ModifiedDimensionKind InferModifiedDimensionKind(LlmParseResult? parseResult, string summary)
    {
        var combinedText = BuildCombinedParameterText(parseResult) + summary;
        var kind = ModifiedDimensionKind.None;

        if (combinedText.Contains("截面", StringComparison.OrdinalIgnoreCase) ||
            combinedText.Contains("宽", StringComparison.OrdinalIgnoreCase) ||
            combinedText.Contains("高", StringComparison.OrdinalIgnoreCase) ||
            Regex.IsMatch(combinedText, @"\d+\s*[x×]\s*\d+", RegexOptions.IgnoreCase))
        {
            kind |= ModifiedDimensionKind.SectionSize;
        }

        if (combinedText.Contains("壁厚", StringComparison.OrdinalIgnoreCase) ||
            combinedText.Contains("厚度", StringComparison.OrdinalIgnoreCase) ||
            combinedText.Contains("wallthickness", StringComparison.OrdinalIgnoreCase) ||
            Regex.IsMatch(combinedText, @"\d+\s*[x×]\s*\d+\s*[x×]\s*\d+", RegexOptions.IgnoreCase))
        {
            kind |= ModifiedDimensionKind.WallThickness;
        }

        return kind;
    }

    private static string BuildCombinedParameterText(LlmParseResult? parseResult)
    {
        if (parseResult?.Parameters is null)
        {
            return string.Empty;
        }

        return string.Join(" ", parseResult.Parameters.Select(parameter => $"{parameter.Name} {parameter.DisplayName}"));
    }

    private static string FormatModifiedDimensionKind(ModifiedDimensionKind kind)
    {
        if (kind == ModifiedDimensionKind.None)
        {
            return "None";
        }

        var values = new List<string>();
        if (kind.HasFlag(ModifiedDimensionKind.SectionSize))
        {
            values.Add(nameof(ModifiedDimensionKind.SectionSize));
        }

        if (kind.HasFlag(ModifiedDimensionKind.WallThickness))
        {
            values.Add(nameof(ModifiedDimensionKind.WallThickness));
        }

        return string.Join(", ", values);
    }

    private string BuildNextStepSuggestionMessage()
    {
        if (!string.IsNullOrWhiteSpace(_lastModifiedParameterSummary))
        {
            var savedState = _workflowStage == AssistantWorkflowStage.Saved || !_hasUnsavedModelChanges;
            var nextStepMessage = BuildAfterModificationNextStepMessage(savedState);
            AppendLog($"[NextStep] WorkflowStage={_workflowStage}");
            AppendLog($"[NextStep] HasUnsavedModelChanges={_hasUnsavedModelChanges}");
            AppendLog("[NextStep] AddedApdlSuggestion=True");
            return nextStepMessage;
        }

        string message = _workflowStage switch
        {
            AssistantWorkflowStage.ModelOpenedIdle => """
当前模型已经在 SolidWorks 中打开。

接下来您可以：
1. 查看模型整体结构；
2. 修改某个杆件尺寸；
3. 指定目标截面或壁厚让我帮您调整。

例如您可以说：“把桁架上弦杆截面改成 60x60”或“把上弦杆壁厚改成 4”。
""".Trim(),
            AssistantWorkflowStage.ModificationSucceededUnsaved => BuildAfterModificationNextStepMessage(false),
            AssistantWorkflowStage.Saved => BuildAfterModificationNextStepMessage(true),
            AssistantWorkflowStage.ModelNotOpened or AssistantWorkflowStage.None => "当前还没有打开模型。\n\n您可以先说：“打开当前模型”。",
            AssistantWorkflowStage.ModificationFailed => "上一次模型修改没有成功。建议先检查日志和 SolidWorks 当前状态，再决定是否重新修改。",
            AssistantWorkflowStage.CleanupConfirmationPending => "当前模型可能仍被 SolidWorks 后台进程占用。\n\n您可以先确认是否清理后台占用，或者说“取消”暂不处理。",
            AssistantWorkflowStage.VisibleWindowCloseConfirmationPending => "我检测到 SolidWorks 窗口仍在打开。\n\n如果继续强制关闭，可能会丢失未保存修改。请您明确回复“确认关闭并继续”，或者说“取消”。",
            _ => "当前还没有打开模型。\n\n您可以先说：“打开当前模型”。"
        };

        AppendLog($"[NextStep] WorkflowStage={_workflowStage}");
        AppendLog($"[NextStep] HasUnsavedModelChanges={_hasUnsavedModelChanges}");
        AppendLog($"[NextStep] AddedApdlSuggestion=True");
        return message;
    }

    private string BuildAfterModificationNextStepMessage(bool isSaved)
    {
        var intro = isSaved
            ? $"刚才已经完成了：{_lastModifiedParameterSummary}，当前模型已保存。"
            : $"刚才已经完成了：{_lastModifiedParameterSummary}。";

        var suggestions = BuildContextAwareNextStepSuggestions(isSaved);
        var builder = new StringBuilder();
        builder.AppendLine(intro);
        builder.AppendLine();
        builder.AppendLine(isSaved ? "下一步可以继续：" : "下一步建议您按下面顺序继续：");

        for (var index = 0; index < suggestions.Count; index++)
        {
            builder.AppendLine($"{index + 1}. {suggestions[index]}");
        }

        var message = builder.ToString().Trim();
        AppendLog($"[NextStep] GeneratedSuggestions={string.Join(" | ", suggestions)}");
        return message;
    }

    private List<string> BuildContextAwareNextStepSuggestions(bool isSaved)
    {
        var suggestions = new List<string>();

        if (_lastModifiedRegion == TrussRegion.UpperTruss && !_hasModifiedLowerTruss)
        {
            suggestions.Add("如果需要上下结构匹配，可以继续检查或修改下桁架对应部分，保证上下结构参数一致。");
        }
        else if (_lastModifiedRegion == TrussRegion.LowerTruss && !_hasModifiedUpperTruss)
        {
            suggestions.Add("您刚才修改了下桁架部分，建议回头检查上桁架对应部分，确认上下结构参数是否需要保持一致。");
        }
        else if (isSaved && string.IsNullOrWhiteSpace(_lastModifiedParameterSummary))
        {
            suggestions.Add("检查上桁架和下桁架参数是否一致，确认截面尺寸、壁厚和关键结构参数是否满足设计要求。");
        }

        if (_lastModifiedDimensionKind == ModifiedDimensionKind.SectionSize)
        {
            suggestions.Add("本次主要修改了截面尺寸，壁厚暂未调整。建议您确认是否需要同步修改壁厚，例如补充指定 6mm、8mm 等壁厚。");
        }
        else if (_lastModifiedDimensionKind == ModifiedDimensionKind.WallThickness)
        {
            suggestions.Add("本次主要修改了壁厚，截面宽高暂未调整。建议您确认截面尺寸是否也需要同步优化，例如 80mm x 80mm。");
        }
        else if (_lastModifiedDimensionKind.HasFlag(ModifiedDimensionKind.SectionSize) && _lastModifiedDimensionKind.HasFlag(ModifiedDimensionKind.WallThickness))
        {
            suggestions.Add("本次已经同时修改了截面尺寸和壁厚，建议先检查 SolidWorks 中的重建结果和关联零件是否正常。");
        }

        if (!isSaved)
        {
            suggestions.Add("如果 SolidWorks 中的重建结果没有问题，建议保存当前模型，避免后续操作丢失修改。");
        }
        else if (string.IsNullOrWhiteSpace(_lastModifiedParameterSummary))
        {
            suggestions.Add("如果还需要优化结构，可以继续修改其他杆件参数。");
        }

        suggestions.Add(BuildApdlSimulationSuggestion());
        return suggestions;
    }

    private string BuildApdlSimulationSuggestion()
    {
        return _hasUnsavedModelChanges
            ? "建议先检查并保存当前模型。当前结构参数确认后，可以继续进行 ANSYS APDL 仿真分析，包括材料与边界条件设置、载荷施加、网格划分、求解以及结果查看。"
            : "当前结构参数确认后，可以继续进行 ANSYS APDL 仿真分析，包括材料与边界条件设置、载荷施加、网格划分、求解以及结果查看。";
    }

    private void AddUserMessage(string message, IReadOnlyList<ChatImageAttachment>? attachedImages = null)
    {
        _conversationTurn++;
        ChatMessages.Add(new ChatMessage
        {
            IsUser = true,
            RoleDisplay = "您",
            Text = message,
            AttachedImages = attachedImages is { Count: > 0 }
                ? attachedImages.Select(a => a.Clone()).ToList()
                : []
        });
    }

    private void AddAssistantMessage(
        string message,
        IReadOnlyList<ChatSuggestedAction>? suggestedActions = null,
        string? sourceBadgeText = null,
        string? sourceKind = null)
    {
        IReadOnlyList<ChatSuggestedAction> resolvedActions = suggestedActions ?? [];
        if (resolvedActions.Count == 0 &&
            _pendingTurnSuggestedActions.Count > 0 &&
            !string.IsNullOrWhiteSpace(message) &&
            !message.Contains("失败", StringComparison.Ordinal) &&
            !message.Contains("已取消", StringComparison.Ordinal))
        {
            resolvedActions = _pendingTurnSuggestedActions;
            _pendingTurnSuggestedActions = [];
        }

        var contextualFigures = Services.Rag.ContextualDiagramAdvisorService.SelectRelevantFigures(_lastSubmittedInput, message);

        ChatMessages.Add(new ChatMessage
        {
            IsUser = false,
            RoleDisplay = "AI",
            SourceBadgeText = sourceBadgeText ?? string.Empty,
            SourceKind = sourceKind ?? string.Empty,
            Text = message,
            SuggestedActions = resolvedActions,
            ContextualFigures = contextualFigures
        });
    }

    private static string MergeAssistantMessages(IReadOnlyList<string> assistantMessages)
    {
        if (assistantMessages.Count == 0)
        {
            return string.Empty;
        }

        return string.Join(
            Environment.NewLine + Environment.NewLine,
            assistantMessages
                .Where(message => !string.IsNullOrWhiteSpace(message))
                .Select(message => message.Trim())
                .Distinct(StringComparer.Ordinal));
    }

    private string BuildCurrentSessionStateLog(string currentInput)
    {
        var hasActiveDocument = _solidWorksService.TryGetActiveDocumentInfoWithoutStartingSolidWorks(out var activeDocumentPath);
        var activeDocumentName = string.IsNullOrWhiteSpace(activeDocumentPath)
            ? string.Empty
            : Path.GetFileName(activeDocumentPath);
        var isModelOpened = hasActiveDocument ||
                            (!string.IsNullOrWhiteSpace(_workspaceManager.CurrentAssemblyPath) &&
                             _workspaceManager.IsWorkspaceInitialized);

        var lastAction = _memoryStore.LastAction;
        var lastActionName = lastAction is null ? "n/a" : lastAction.ActionName;
        var lastActionSuccess = lastAction is null ? "n/a" : lastAction.Succeeded.ToString();

        return $"[Session] 当前状态：WorkspaceLoaded={_workspaceManager.IsWorkspaceInitialized}, IsModelOpened={isModelOpened}, ActiveDocumentName={FormatSessionLogValue(activeDocumentName)}, WorkingModelPath={FormatSessionLogValue(_workspaceManager.WorkingModelPath)}, CurrentAssemblyPath={FormatSessionLogValue(_workspaceManager.CurrentAssemblyPath)}, LastOpenedModelPath={FormatSessionLogValue(_workspaceManager.LastOpenedModelPath)}, LastOpenedDocument={FormatSessionLogValue(_workspaceManager.LastOpenedDocumentPath)}, CurrentInputLength={currentInput.Length}, LastAction={lastActionName}, LastActionSuccess={lastActionSuccess}";
    }

    private static string FormatSessionLogValue(string? value)
    {
        return string.IsNullOrWhiteSpace(value) ? "n/a" : value.Trim();
    }

    private void RefreshSummaryProperties()
    {
        OnPropertyChanged(nameof(OverallTargetSummary));
        OnPropertyChanged(nameof(MissingItemsSummary));
        OnPropertyChanged(nameof(GenerationHint));
        OnPropertyChanged(nameof(CurrentStatusText));
    }

    private void RefreshActionState()
    {
        OnPropertyChanged(nameof(PrimaryActionText));
        _primaryActionCommand.RaiseCanExecuteChanged();
        _clearConversationCommand.RaiseCanExecuteChanged();
        _reparseCommand.RaiseCanExecuteChanged();
        _generateApdlCommand.RaiseCanExecuteChanged();
        _openApdlOutputFileCommand.RaiseCanExecuteChanged();
        _saveParameterMappingsCommand.RaiseCanExecuteChanged();
        _clearLogsCommand.RaiseCanExecuteChanged();
        _exportLogsCommand.RaiseCanExecuteChanged();
        _copyCurrentLogsCommand.RaiseCanExecuteChanged();
        _openLogFileCommand.RaiseCanExecuteChanged();
        _showErrorsOnlyCommand.RaiseCanExecuteChanged();
        _confirmBusinessCommand?.RaiseCanExecuteChanged();
        _cancelChatCommand?.RaiseCanExecuteChanged();
        NotifyUiBusyAndConfirmationChanged();
    }

    private void RefreshScanState(SolidWorksDimensionScanResult? latestResult = null)
    {
        var result = latestResult ?? _dimensionScanCatalogService.LoadLatestResultOrEmpty();
        DimensionScanSummary = result.Items.Count == 0
            ? "当前可编辑参数将按固定配置执行，不向普通用户展示扫描结果。"
            : "当前可编辑参数已根据固定配置完成映射，可直接修改尺寸。";

        MappingGuideText = "当前可编辑参数已根据固定配置完成映射，可直接修改尺寸。";

        foreach (var item in EditableTrussMemberMappings)
        {
            item.ReloadOptions();
        }

        OnPropertyChanged(nameof(HasDimensionScanResult));
    }

    private void LoadMappingItems()
    {
        EditableTrussMemberMappings.Clear();
        foreach (var member in _editableTrussMemberCatalogService.GetEnabledMembers())
        {
            EditableTrussMemberMappings.Add(new EditableTrussMemberMappingItemViewModel(member, _dimensionScanCatalogService));
        }
    }

    private static ParameterItem MapToParameterItem(LlmParsedParameter parameter)
    {
        return new ParameterItem
        {
            Name = parameter.Name,
            DisplayName = parameter.DisplayName,
            Value = ConvertJsonValueToString(parameter.Value),
            Unit = parameter.Unit,
            Targets = parameter.Target,
            Confidence = parameter.Confidence,
            Description = string.Empty
        };
    }

    private static string ConvertJsonValueToString(JsonElement? value)
    {
        if (value is null || value.Value.ValueKind == JsonValueKind.Null || value.Value.ValueKind == JsonValueKind.Undefined)
        {
            return string.Empty;
        }

        var element = value.Value;
        return element.ValueKind switch
        {
            JsonValueKind.String => element.GetString() ?? string.Empty,
            JsonValueKind.Number => element.ToString(),
            JsonValueKind.True => bool.TrueString,
            JsonValueKind.False => bool.FalseString,
            _ => element.GetRawText()
        };
    }

    private string ResolveParameterDisplayName(ParameterItem parameter)
    {
        return string.IsNullOrWhiteSpace(parameter.DisplayName) ? parameter.Name : parameter.DisplayName;
    }

    private bool HasExecutableMappings()
    {
        return Parameters.Any(parameter =>
            string.Equals(parameter.MappingStatus, "OK", StringComparison.OrdinalIgnoreCase) &&
            (parameter.SolidWorksTargets.Count > 0 || parameter.ApdlReplacements.Count > 0));
    }

    private static bool IsExplicitSolidWorksOpenIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("打开solidworks", StringComparison.Ordinal) ||
               normalized.Contains("启动solidworks", StringComparison.Ordinal);
    }

    private static bool IsExplicitInitialModelOpenIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        if (!normalized.Contains("打开", StringComparison.Ordinal))
        {
            return false;
        }

        return normalized.Contains("初始模型", StringComparison.Ordinal) ||
               normalized.Contains("初始的模型", StringComparison.Ordinal) ||
               normalized.Contains("这个初始模型", StringComparison.Ordinal) ||
               normalized.Contains("初始检查车模型", StringComparison.Ordinal) ||
               normalized.Contains("初始solidworks模型", StringComparison.Ordinal) ||
               normalized.Contains("初始的总装配体", StringComparison.Ordinal) ||
               normalized.Contains("打开初始solidworks模型", StringComparison.Ordinal) ||
               normalized.Contains("打开不伸缩单层检查车初始模型", StringComparison.Ordinal);
    }

    private static bool IsExplicitWorkingModelOpenIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        if (!normalized.Contains("打开", StringComparison.Ordinal))
        {
            return false;
        }

        return normalized.Contains("新模型", StringComparison.Ordinal) ||
               normalized.Contains("工作模型", StringComparison.Ordinal) ||
               normalized.Contains("待修改的模型", StringComparison.Ordinal) ||
               normalized.Contains("要修改的模型", StringComparison.Ordinal) ||
               normalized.Contains("即将修改的模型", StringComparison.Ordinal) ||
               normalized.Contains("即将要修改的模型", StringComparison.Ordinal) ||
               normalized.Contains("修改前的模型", StringComparison.Ordinal) ||
               normalized.Contains("待修改模型", StringComparison.Ordinal) ||
               normalized.Contains("新总装配体", StringComparison.Ordinal);
    }

    private static string NormalizeIntentText(string input)
    {
        return input.Replace(" ", string.Empty, StringComparison.Ordinal)
            .ToLowerInvariant();
    }

    private static bool IsUpperChordGuideIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("修改尺寸", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("改尺寸", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("怎么改尺寸", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("我要改尺寸", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsUnsupportedTrussParameterIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("下弦杆", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("下弦", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("下桁架", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("上下弦杆", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("上、下弦杆", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("上下桁架", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("腹板", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("盖板", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("翼缘板", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsAskingNextStep(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("接下来干什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("接下来要干什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("接下来可以干什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("接下来做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("接下来要做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("接下来可以做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("我接下来要干什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("下一步", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("下一步呢", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("然后呢", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("后面干什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("后面做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("现在该干什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("现在该做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("继续干什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("继续做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("接下来可以干嘛", StringComparison.OrdinalIgnoreCase);
    }

    private UserIntentKind ClassifyUserIntent(string input)
    {
        if (IsGreetingIntent(input))
        {
            return UserIntentKind.Greeting;
        }

        if (IsCapabilityQuestionIntent(input))
        {
            return UserIntentKind.CapabilityQuestion;
        }

        if (IsNextStepQueryIntentForClassification(input))
        {
            return UserIntentKind.NextStepQuery;
        }

        if (IsOpenModelCommandIntentForClassification(input))
        {
            return UserIntentKind.OpenModelCommand;
        }

        if (IsClearModificationCommandIntent(input))
        {
            return UserIntentKind.ClearModificationCommand;
        }

        if (IsAmbiguousModificationCommandIntent(input))
        {
            return UserIntentKind.AmbiguousModificationCommand;
        }

        return UserIntentKind.Unknown;
    }

    private bool ShouldHandleIntentLocally(UserIntentKind intent)
    {
        return intent is UserIntentKind.Greeting or UserIntentKind.CapabilityQuestion or UserIntentKind.NextStepQuery or UserIntentKind.AmbiguousModificationCommand or UserIntentKind.Unknown;
    }

    private string BuildLocalIntentReply(UserIntentKind intent, string input)
    {
        var isModelOpened = IsModelOpenForLocalReply();
        var hasQueriedEditableParameters = _hasQueriedEditableParameters || HasDimensionScanResult;
        return intent switch
        {
            UserIntentKind.Greeting => BuildDynamicGreetingReply(),
            UserIntentKind.CapabilityQuestion => """
我是**桥梁检查车智能设计平台**，当前已为您载入**不可伸缩单层桥梁检查车（JC-GD-NG）**的三维模型与结构校核上下文，可以协助您完成以下工作：

- **多目标整车方案设计**：直接说出提载升级（如 1.6→2.4 吨）、提刚抗风、轻量化减重、严寒/沿海防腐蚀或分部位选材等需求，自动进行受力诊断、生成 **3 套梯度方案横向对比**，并拦截超限与干涉风险；
- **SolidWorks 参数化改模与材质同源**：在隔离工作副本中，经您确认后一次性安全联动修改主桁架、端部塔架与爬梯、上部固定/活动门架、走道板、安全护栏及对接法兰尺寸，并支持一键回写全车国标材质库、BOM 属性及总重质心实测；
- **ANSYS APDL 仿真协同**：直接调用本机 ANSYS 执行满载、偏载抗风、动静载、12 阶预应力模态与双国标疲劳全套实算，自动回传云图、受力与合规结论，也可随时启动本地 APDL 界面；
- **工程规范与附图查证**：随时检索桥梁检查车、起重机、钢结构与焊接相关国家及行业标准的核心条文、计算公式与节点构造图；
- **工程识图与定型交付**：支持上传工程图纸、仿真云图或报错截图辅助诊断，支持多方案项目派生、5 重定型闸门校验与一键生成企业送审级 Word 计算说明书。

您可以直接点击下方的快捷入口开始体验，或直接告诉我您想解决的工程问题；也可以点击上方「展开设计简报」查看当前模型规格与设计边界。
""".Trim(),
            UserIntentKind.NextStepQuery => isModelOpened
                ? hasQueriedEditableParameters
                    ? """
当前模型已打开，且可编辑项已经说明。

下一步请直接选择要修改的构件和参数类型，例如上弦杆或下弦杆，并说明要调整宽度、高度、壁厚或截面规格。
""".Trim()
                    : """
当前模型已打开。

下一步建议先输入“查询可编辑参数”，确认当前支持修改哪些构件和尺寸。

查完之后，再告诉我要修改哪个构件，以及目标尺寸或壁厚。
""".Trim()
                : """
当前还没有打开模型。

第一步请先打开模型或确认 SolidWorks 当前模型状态。

模型打开后，再输入“查询可编辑参数”，确认可修改内容，然后再进行尺寸修改。
""".Trim(),
            UserIntentKind.AmbiguousModificationCommand => BuildAmbiguousModificationReply(input),
            _ => isModelOpened
                ? """
我还没有理解您的意思。

请直接输入明确的修改命令，例如：
把桁架上弦杆截面改成 60x60，或把下弦杆改成 70x70x4
""".Trim()
                : """
我还没有理解您的意思。

当前还没有打开模型。
请先输入：
打开当前模型
""".Trim()
        };
    }

    private bool IsModelOpenForLocalReply()
    {
        return _solidWorksService.TryGetActiveDocumentInfoWithoutStartingSolidWorks(out _);
    }

    private static string BuildAmbiguousModificationReply(string input)
    {
        var normalized = NormalizeIntentText(input);
        var member = ResolveAmbiguousMemberLabel(normalized);
        var sectionSize = TryExtractSectionSize(normalized);
        var thickness = TryExtractThicknessValue(normalized);
        var hasSectionKeyword = ContainsIntentKeyword(normalized, "截面", "宽高", "尺寸");
        var hasThicknessKeyword = ContainsIntentKeyword(normalized, "壁厚", "厚度");
        var hasGenericTrussKeyword = normalized.Contains("桁架", StringComparison.OrdinalIgnoreCase) && member is null;
        var hasFuzzyAdjustment = ContainsIntentKeyword(normalized, "改一下", "调大一点", "改大一点", "加厚一点", "调一下");
        var singleNumericValue = ExtractSingleNumericValue(normalized);

        if (member is not null && !hasSectionKeyword && !hasThicknessKeyword && sectionSize is null && thickness is null)
        {
            return $"""
您想修改{member}，但还需要说明要修改截面、壁厚，还是同时修改截面和壁厚。

请直接输入类似：
把桁架{member}截面改成 60x60，壁厚改成 4
""".Trim();
        }

        if (hasSectionKeyword && hasFuzzyAdjustment && member is null && sectionSize is null)
        {
            return """
您想修改截面，但还需要说明构件和目标截面。

请直接输入类似：
把桁架上弦杆截面改成 60x60
""".Trim();
        }

        if (hasThicknessKeyword && hasFuzzyAdjustment && member is null && thickness is null)
        {
            return """
您想修改壁厚，但还需要说明构件和目标壁厚。

请直接输入类似：
把桁架上弦杆壁厚改成 4
""".Trim();
        }

        if (hasSectionKeyword && sectionSize is not null && member is null)
        {
            return $"""
您提供了目标截面 {sectionSize}，但还需要说明要修改哪个构件。

请直接输入类似：
把桁架上弦杆截面改成 60x60
""".Trim();
        }

        if (hasThicknessKeyword && thickness is not null && member is null)
        {
            return $"""
您提供了目标壁厚 {thickness}mm，但还需要说明要修改哪个构件。

请直接输入类似：
把桁架上弦杆壁厚改成 4
""".Trim();
        }

        if (member is not null &&
            !string.IsNullOrWhiteSpace(singleNumericValue) &&
            !hasSectionKeyword &&
            !hasThicknessKeyword &&
            sectionSize is null &&
            thickness is null)
        {
            return $"""
您提到了{member}和数值 {singleNumericValue}，但还需要说明参数类型。

如果要改截面，请输入：
把桁架{member}截面改成 60x60

如果要改壁厚，请输入：
把桁架{member}壁厚改成 4
""".Trim();
        }

        if (hasGenericTrussKeyword)
        {
            return """
您想修改桁架，但还需要说明具体构件、参数和目标值。

请直接输入类似：
把桁架上弦杆截面改成 60x60，壁厚改成 4
""".Trim();
        }

        if (hasSectionKeyword)
        {
            return """
您想修改截面，但还需要说明构件和目标截面。

请直接输入类似：
把桁架上弦杆截面改成 60x60
""".Trim();
        }

        if (hasThicknessKeyword)
        {
            return """
您想修改壁厚，但还需要说明构件和目标壁厚。

请直接输入类似：
把桁架上弦杆壁厚改成 4
""".Trim();
        }

        return """
您想修改模型，但信息还不完整。

请说明构件、参数和目标值，例如：
把桁架上弦杆截面改成 60x60，壁厚改成 4
""".Trim();
    }

    private bool IsClearModificationCommandIntent(string input)
    {
        return _trussMemberCommandParser.TryParse(input, out _);
    }

    private static string? ResolveAmbiguousMemberLabel(string normalized)
    {
        if (ContainsIntentKeyword(normalized, "桁架上弦杆", "上弦杆", "上弦"))
        {
            return "上弦杆";
        }

        if (ContainsIntentKeyword(normalized, "桁架下弦杆", "下弦杆", "下弦"))
        {
            return "下弦杆";
        }

        return null;
    }

    private static string? TryExtractSectionSize(string normalized)
    {
        var match = Regex.Match(normalized, @"(\d+(?:\.\d+)?[x×]\d+(?:\.\d+)?)", RegexOptions.CultureInvariant);
        return match.Success ? match.Groups[1].Value.Replace('×', 'x') : null;
    }

    private static string? TryExtractThicknessValue(string normalized)
    {
        var labeledMatch = Regex.Match(normalized, @"(?:壁厚|厚度)(\d+(?:\.\d+)?)", RegexOptions.CultureInvariant);
        if (labeledMatch.Success)
        {
            return labeledMatch.Groups[1].Value;
        }

        return null;
    }

    private static string ExtractSingleNumericValue(string normalized)
    {
        var match = Regex.Match(normalized, @"(\d+(?:\.\d+)?)", RegexOptions.CultureInvariant);
        return match.Success ? match.Groups[1].Value : string.Empty;
    }

    private static bool IsGreetingIntent(string input)
    {
        // Match the entire turn. A greeting followed by a design question or command must still be routed.
        return Regex.IsMatch(input.Trim(),
            @"^(?:(?:你|您)好好?|大家好|在吗|在不在|在么|哈[喽啰罗]|嗨|嘿|早安|早上好|上午好|中午好|下午好|晚上好|晚安|hi|hello|hey|good\s+(?:morning|afternoon|evening))[呀啊哇啦哦嘛呢~～]?[\s\p{P}~～]*$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
    }

    private static bool IsCapabilityQuestionIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        if (normalized.Contains("接下来", StringComparison.Ordinal) ||
            normalized.Contains("下一步", StringComparison.Ordinal) ||
            normalized.Contains("第一步", StringComparison.Ordinal))
        {
            return false;
        }

        return normalized.Contains("你只有这些功能吗", StringComparison.Ordinal) ||
               normalized.Contains("你还能做什么", StringComparison.Ordinal) ||
               normalized.Contains("你可以做什么", StringComparison.Ordinal) ||
               normalized.Contains("你会什么", StringComparison.Ordinal) ||
               normalized.Contains("你支持哪些功能", StringComparison.Ordinal) ||
               normalized.Contains("目前有哪些功能", StringComparison.Ordinal) ||
               normalized.Contains("除了这些还能干啥", StringComparison.Ordinal) ||
               normalized.Contains("这个软件能干什么", StringComparison.Ordinal) ||
               normalized.Contains("这个软件可以干什么", StringComparison.Ordinal) ||
               normalized.Contains("软件能干什么", StringComparison.Ordinal) ||
               normalized.Contains("你能做什么", StringComparison.Ordinal) ||
               normalized.Contains("解释当前能力", StringComparison.Ordinal) ||
               normalized.Contains("说明当前能力", StringComparison.Ordinal) ||
               normalized.Contains("介绍当前能力", StringComparison.Ordinal) ||
               normalized.Contains("介绍一下当前能力", StringComparison.Ordinal) ||
               normalized.Contains("当前能力", StringComparison.Ordinal) ||
               normalized.Contains("你的能力", StringComparison.Ordinal) ||
               normalized.Contains("有哪些功能", StringComparison.Ordinal) ||
               normalized.Contains("有什么功能", StringComparison.Ordinal) ||
               normalized.Contains("可以做什么", StringComparison.Ordinal) ||
               normalized.Contains("能做什么", StringComparison.Ordinal) ||
               normalized.Contains("能干什么", StringComparison.Ordinal) ||
               normalized.Contains("可以干什么", StringComparison.Ordinal) ||
               normalized.Contains("介绍一下你自己", StringComparison.Ordinal) ||
               normalized.Equals("你是谁", StringComparison.Ordinal);
    }

    private static bool IsNextStepQueryIntentForClassification(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("我接下来可以做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("怎么开始", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("如何开始", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("第一步做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("第一步要做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("下一步做什么", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("现在怎么办", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("接下来呢", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("然后呢", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("我该怎么操作", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("我要怎么操作", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("怎么操作", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("我现在该干什么", StringComparison.OrdinalIgnoreCase) ||
               IsAskingNextStep(input);
    }

    private void AppendResetIntentDiagnostics(string input)
    {
        var normalized = NormalizeIntentText(input);
        var containsQuestion = IsQuestionOnlyInput(input);
        var containsOpenKeyword = ContainsIntentKeyword(normalized, "打开", "加载", "开启", "打开当前模型");
        var containsResetKeyword = ContainsIntentKeyword(normalized, "重置", "恢复", "重新复制", "全新");
        var containsInitialModelKeyword = ContainsIntentKeyword(normalized, "初始模型", "未修改", "没有修改过", "最初", "原始");
        var intentHint = ResolveResetIntentHint(input);

        AppendLog($"[UserInput] Length={input.Length}");
        AppendLog($"[UserInput] ContainsQuestion={containsQuestion}");
        AppendLog($"[UserInput] ContainsOpenKeyword={containsOpenKeyword}");
        AppendLog($"[UserInput] ContainsResetKeyword={containsResetKeyword}");
        AppendLog($"[UserInput] ContainsInitialModelKeyword={containsInitialModelKeyword}");
        AppendLog($"[UserInput] IntentHint={intentHint}");
    }

    private static string ResolveResetIntentHint(string input)
    {
        if (IsResetCapabilityQuestion(input))
        {
            return "ResetCapabilityQuestion";
        }

        if (IsExplicitResetAndOpenRequest(input) || IsResetConfirmationCommand(input))
        {
            return "ExplicitResetAndOpenRequest";
        }

        if (IsPossibleResetWorkspaceRequest(input))
        {
            return "PossibleResetWorkspaceRequest";
        }

        if (IsExplicitWorkingModelOpenIntent(input))
        {
            return "ExplicitOpenCurrentModel";
        }

        return "OrdinaryInput";
    }

    private static bool IsResetCapabilityQuestion(string input)
    {
        var normalized = NormalizeIntentText(input);
        return IsQuestionOnlyInput(input) &&
               ContainsIntentKeyword(normalized, "重置模型", "恢复模型", "初始模型", "未修改", "没有修改过");
    }

    private static bool IsExplicitResetAndOpenRequest(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("重置模型并打开初始模型", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("恢复到未修改的初始模型并打开", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("确认重置并打开初始模型", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("重新复制初始模型并打开", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("打开一个全新的未修改模型", StringComparison.OrdinalIgnoreCase) ||
               normalized.Contains("打开未修改过的初始模型", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsResetConfirmationCommand(string input)
    {
        var normalized = NormalizeIntentText(input);
        return normalized.Contains("确认重置并打开初始模型", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsPossibleResetWorkspaceRequest(string input)
    {
        var normalized = NormalizeIntentText(input);
        return (normalized.Contains("没有修改过", StringComparison.OrdinalIgnoreCase) ||
                normalized.Contains("未修改过", StringComparison.OrdinalIgnoreCase) ||
                normalized.Contains("未修改", StringComparison.OrdinalIgnoreCase) ||
                normalized.Contains("初始模型", StringComparison.OrdinalIgnoreCase) ||
                normalized.Contains("最初", StringComparison.OrdinalIgnoreCase)) &&
               !IsQuestionOnlyInput(input) &&
               !IsExplicitResetAndOpenRequest(input);
    }

    private static bool IsOpenModelCommandIntentForClassification(string input)
    {
        var normalized = NormalizeIntentText(input);
        if (IsExplicitResetAndOpenRequest(input) || IsPossibleResetWorkspaceRequest(input))
        {
            return false;
        }

        return IsExplicitOpenModelCommand(input, normalized) ||
               IsPoliteOpenModelExecutionRequest(input, normalized) ||
               IsExplicitWorkingModelOpenIntent(input) ||
               IsExplicitInitialModelOpenIntent(input);
    }

    private static bool IsAmbiguousModificationCommandIntent(string input)
    {
        var normalized = NormalizeIntentText(input);
        if (!HasModificationSignal(normalized))
        {
            return false;
        }

        var hasMemberKeyword = ContainsIntentKeyword(normalized,
            "桁架上弦杆", "桁架下弦杆", "上弦杆", "下弦杆", "上弦", "下弦", "桁架");
        var hasParameterKeyword = ContainsIntentKeyword(normalized,
            "截面", "宽高", "尺寸", "壁厚", "厚度");
        var hasDoubleDimension = Regex.IsMatch(normalized, @"\d+(\.\d+)?[x×]\d+(\.\d+)?", RegexOptions.CultureInvariant);
        var hasTripleDimension = Regex.IsMatch(normalized, @"\d+(\.\d+)?[x×]\d+(\.\d+)?[x×]\d+(\.\d+)?", RegexOptions.CultureInvariant);
        var hasThicknessValue = Regex.IsMatch(normalized, @"(壁厚|厚度)\d+(\.\d+)?", RegexOptions.CultureInvariant);
        var hasSingleNumericValue = Regex.IsMatch(normalized, @"\d+(\.\d+)?", RegexOptions.CultureInvariant);
        var hasFuzzyAdjustment = ContainsIntentKeyword(normalized,
            "改一下", "调大一点", "改大一点", "加厚一点", "调一下");

        if (hasFuzzyAdjustment && (hasMemberKeyword || hasParameterKeyword))
        {
            return true;
        }

        if ((hasDoubleDimension || hasTripleDimension || hasThicknessValue) &&
            !(hasMemberKeyword && hasParameterKeyword))
        {
            return true;
        }

        if (hasMemberKeyword && !hasDoubleDimension && !hasTripleDimension && !hasThicknessValue)
        {
            return true;
        }

        if (hasParameterKeyword && !hasMemberKeyword)
        {
            return true;
        }

        return hasMemberKeyword && hasSingleNumericValue && !hasDoubleDimension && !hasThicknessValue;
    }

    private static bool HasModificationSignal(string normalized)
    {
        return ContainsIntentKeyword(normalized,
            "修改", "改成", "改为", "改一下", "调大", "调小", "调整", "加厚", "变成", "改");
    }

    private static bool HasExplicitModificationCommand(string input, string normalized)
    {
        if (IsParameterSupplementConsultationOnly(input, normalized))
        {
            return false;
        }

        var hasSectionValue = TryExtractSectionValues(input, out _, out _, out _);
        var hasThicknessValue = TryExtractThicknessValue(input, out _);
        if (!hasSectionValue && !hasThicknessValue)
        {
            return false;
        }

        if (hasSectionValue)
        {
            return ContainsIntentKeyword(normalized, "改成", "改为", "修改为", "调整为", "变成", "把") &&
                   (ContainsIntentKeyword(normalized, "截面", "尺寸", "宽高") ||
                    TryResolvePendingTargetMember(normalized, out _, out _));
        }

        return ContainsIntentKeyword(normalized, "壁厚", "厚度") &&
               ContainsIntentKeyword(normalized, "改成", "改为", "修改", "调整", "把", "加厚", "变成");
    }

    private static bool ContainsExecutableValue(string input)
    {
        return TryExtractSectionValues(input, out _, out _, out _) ||
               TryExtractThicknessValue(input, out _);
    }

    private static bool IsParameterSupplementConsultationOnly(string input, string normalized)
    {
        if (!ContainsIntentKeyword(normalized, "壁厚", "厚度"))
        {
            return false;
        }

        var hasSupplementIntent = ContainsIntentKeyword(normalized,
            "补充参数", "补充壁厚", "还能改", "还可以", "还能", "还想修改", "还想改", "我只修改了", "只修改了");
        if (!hasSupplementIntent)
        {
            return false;
        }

        return !HasExplicitModificationCommandLikeText(normalized) || !ContainsExecutableValue(input);
    }

    private static bool HasExplicitModificationCommandLikeText(string normalized)
    {
        return ContainsIntentKeyword(normalized, "改成", "改为", "修改为", "调整为", "把", "变成");
    }

    private static bool ShouldBypassPendingModificationForClarification(
        string input,
        string normalized,
        bool hasExplicitModificationCommand)
    {
        if (hasExplicitModificationCommand)
        {
            return false;
        }

        return IsQuestionOnlyInput(input) || IsParameterSupplementConsultationOnly(input, normalized);
    }

    private static bool TryBuildParameterSupplementConsultationReply(string input, string normalized, out string reply)
    {
        reply = string.Empty;
        if (!IsParameterSupplementConsultationOnly(input, normalized))
        {
            return false;
        }

        reply = "可以继续补充壁厚，例如：把上弦杆壁厚改成6，或者直接说壁厚改成6。";
        return true;
    }

    private static bool ShouldBlockDispatchBecauseQuestion(string userInput, LlmParseResult parseResult)
    {
        if (!HasDispatchCommands(parseResult))
        {
            return false;
        }

        if (IsNegativeActionIntent(userInput))
        {
            return true;
        }

        if (!IsQuestionOnlyInput(userInput))
        {
            return false;
        }

        var normalized = NormalizeIntentText(userInput);
        var actions = (parseResult.Actions ?? [])
            .Where(action => !string.IsNullOrWhiteSpace(action))
            .Select(action => action.Trim())
            .ToArray();

        // Read-only parameter/baseline queries are safe even when phrased politely with '?' or '吗'.
        if (actions.Length > 0 && actions.All(action =>
                string.Equals(action, "query_editable_parameters", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(action, "read_lightweight_baseline", StringComparison.OrdinalIgnoreCase)))
        {
            return false;
        }

        if (HasExplicitModificationCommand(userInput, normalized))
        {
            return false;
        }

        if (IsExplicitOpenModelCommand(userInput, normalized) ||
            IsPoliteOpenModelExecutionRequest(userInput, normalized))
        {
            return false;
        }

        return true;
    }

    private static bool IsExplicitOpenModelCommand(string input, string normalized)
    {
        if (!ContainsIntentKeyword(normalized, "打开模型", "打开当前模型", "帮我打开模型", "请打开当前模型", "请打开模型", "加载模型", "开启模型"))
        {
            return false;
        }

        if (IsOpenModelCapabilityQuestion(input, normalized) || IsModelStatusQuestion(input))
        {
            return false;
        }

        return !textEndsWithQuestionToken(input, normalized) || normalized.Contains("我看看是什么模型", StringComparison.Ordinal) || normalized.Contains("看看", StringComparison.Ordinal);
    }

    private static bool IsPoliteOpenModelExecutionRequest(string input, string normalized)
    {
        if (!ContainsIntentKeyword(normalized, "打开模型", "打开当前模型", "帮我打开模型", "加载模型", "开启模型"))
        {
            return false;
        }

        if (!ContainsIntentKeyword(normalized, "能帮我", "可以", "能不能", "帮我"))
        {
            return false;
        }

        return !IsOpenModelCapabilityQuestion(input, normalized) && !IsModelStatusQuestion(input);
    }

    private static bool IsOpenModelCapabilityQuestion(string input, string normalized)
    {
        if (!ContainsIntentKeyword(normalized, "打开模型", "打开当前模型", "加载模型", "开启模型"))
        {
            return false;
        }

        return textEndsWithQuestionToken(input, normalized) &&
               ContainsIntentKeyword(normalized, "你能", "你会", "你支持", "能不能", "可以吗");
    }

    private static bool textEndsWithQuestionToken(string input, string normalized)
    {
        return input.Contains('？', StringComparison.Ordinal) ||
               input.Contains('?', StringComparison.Ordinal) ||
               normalized.EndsWith("吗", StringComparison.Ordinal) ||
               normalized.EndsWith("么", StringComparison.Ordinal) ||
               normalized.EndsWith("吗？", StringComparison.Ordinal) ||
               normalized.EndsWith("么？", StringComparison.Ordinal);
    }

    private void AppendOpenModelIntentDiagnostics(string input, string normalized)
    {
        if (!ContainsIntentKeyword(normalized, "打开模型", "打开当前模型", "加载模型", "开启模型", "帮我打开模型"))
        {
            return;
        }

        if (IsOpenModelCapabilityQuestion(input, normalized))
        {
            AppendLog("[Intent] CapabilityQuestion");
            return;
        }

        if (IsModelStatusQuestion(input))
        {
            AppendLog("[Intent] QuestionOnly");
            return;
        }

        if (IsPoliteOpenModelExecutionRequest(input, normalized))
        {
            AppendLog("[Intent] PoliteExecutionRequest");
            return;
        }

        if (IsExplicitOpenModelCommand(input, normalized))
        {
            AppendLog("[Intent] ExplicitOpenCommand");
        }
    }

    private static bool ContainsIntentKeyword(string text, params string[] candidates)
    {
        return candidates.Any(candidate => text.Contains(candidate, StringComparison.OrdinalIgnoreCase));
    }

    private static bool IsQuestionOnlyInput(string text)
    {
        var normalized = NormalizeIntentText(text);
        return text.Contains('？', StringComparison.Ordinal) ||
               text.Contains('?', StringComparison.Ordinal) ||
               normalized.Contains("吗", StringComparison.Ordinal) ||
               normalized.EndsWith("么", StringComparison.Ordinal) ||
               (normalized.Contains("什么", StringComparison.Ordinal) && !IsExplicitOpenModelCommand(text, normalized)) ||
               normalized.Contains("是不是", StringComparison.Ordinal) ||
               normalized.Contains("是否", StringComparison.Ordinal) ||
               normalized.Contains("要不要", StringComparison.Ordinal) ||
               normalized.Contains("还是", StringComparison.Ordinal) ||
               normalized.Contains("可以吗", StringComparison.Ordinal) ||
               normalized.Contains("能不能", StringComparison.Ordinal) ||
               normalized.Contains("应该", StringComparison.Ordinal);
    }

    public void AppendSystemLog(string message)
    {
        AppendLog(message, source: "System");
    }

    private void AppendGlobalDiagnosticLogOnly(string message, Exception? exception = null, string source = "MainViewModel")
    {
        var cleanedMessage = SanitizeLogText(StripLogCategoryPrefix(message));
        var entry = new LogEntryItem
        {
            Timestamp = DateTime.Now,
            Level = ResolveLogLevel(cleanedMessage, exception),
            Category = ResolveLogCategory(message),
            Action = ResolveLogAction(cleanedMessage),
            Message = cleanedMessage,
            Exception = exception?.ToString() ?? string.Empty,
            Source = source
        };

        AppendLogToFile(entry);
    }

    private void LoadConversationLogEntries(IEnumerable<LogEntryItem> entries)
    {
        if (!CheckAccessToUiThread())
        {
            ExecuteOnUiThread(() => LoadConversationLogEntries(entries));
            return;
        }

        LogEntries.Clear();
        _logBuilder.Clear();
        LogCategories.Clear();
        LogCategories.Add(LogCategoryAll);
        LogActions.Clear();
        LogActions.Add(LogActionAll);
        SelectedLogLevel = LogLevelAll;
        SelectedLogCategory = LogCategoryAll;
        SelectedLogAction = LogActionAll;
        LogSearchKeyword = string.Empty;

        foreach (var entry in entries)
        {
            LogEntries.Add(entry);
            _logBuilder.AppendLine(entry.DisplayText);
            EnsureLogCategoryExists(entry.Category);
            EnsureLogActionExists(entry.Action);
        }

        UpdateFilteredLogs();
        RefreshActionState();
        OnPropertyChanged(nameof(CurrentLogScopeSummary));
    }

    private void AppendLog(string message, Exception? exception = null, string source = "MainViewModel")
    {
        if (!CheckAccessToUiThread())
        {
            ExecuteOnUiThread(() => AppendLog(message, exception, source));
            return;
        }

        var cleanedMessage = SanitizeLogText(StripLogCategoryPrefix(message));
        var entry = new LogEntryItem
        {
            Timestamp = DateTime.Now,
            Level = ResolveLogLevel(cleanedMessage, exception),
            Category = ResolveLogCategory(message),
            Action = ResolveLogAction(cleanedMessage),
            Message = cleanedMessage,
            Exception = exception?.ToString() ?? string.Empty,
            Source = source
        };

        _logBuilder.AppendLine(entry.DisplayText);
        LogEntries.Add(entry);
        EnsureLogCategoryExists(entry.Category);
        EnsureLogActionExists(entry.Action);
        AppendLogToFile(entry);
        UpdateFilteredLogs();
        RefreshActionState();
        OnPropertyChanged(nameof(CurrentLogScopeSummary));
    }

    private static readonly Regex LogWindowsPathRegex = new(
        @"[A-Za-z]:\\[^,\r\n，；;""”'（）\]]+",
        RegexOptions.Compiled);

    private static readonly Regex TrailingLogTagSuffixRegex = new(
        @"(?<suffix>\s+\((?:0x[0-9A-Fa-f]+|[A-Za-z0-9_.]+)\))+$",
        RegexOptions.Compiled);

    internal static string RedactWindowsPathPreservingTail(string? rawPath)
    {
        if (string.IsNullOrWhiteSpace(rawPath))
        {
            return "<redacted-path>";
        }

        var trimmed = rawPath.Trim();
        var trailingSuffix = string.Empty;
        var suffixMatch = TrailingLogTagSuffixRegex.Match(trimmed);
        if (suffixMatch.Success)
        {
            trailingSuffix = suffixMatch.Value;
            trimmed = trimmed[..suffixMatch.Index].TrimEnd();
        }

        var segments = trimmed
            .Split(['\\', '/'], StringSplitOptions.RemoveEmptyEntries)
            .Where(seg => !seg.EndsWith(':'))
            .ToArray();
        if (segments.Length == 0)
        {
            return "<redacted-path>" + trailingSuffix;
        }

        var keepCount = Math.Min(3, segments.Length);
        var tail = string.Join('\\', segments[^keepCount..]);
        return $"<redacted-path>\\{tail}{trailingSuffix}";
    }

    private string SanitizeLogText(string? text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return string.Empty;
        }

        var sanitized = text;
        sanitized = Regex.Replace(sanitized, @"ApiBaseUrl=.*", "ApiBaseUrl=<redacted>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(sanitized, @"FullRequestUrl=.*", "FullRequestUrl=<redacted>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(sanitized, @"Authorization=.*", "Authorization=<redacted>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(sanitized, @"ApiKey=.*", "ApiKey=<redacted>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(sanitized, @"CurrentInput=([^,\r\n]+)", "CurrentInput=<redacted>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(
            sanitized,
            @"\b(?<key>WorkingModelPath|CurrentAssemblyPath|LastOpenedModelPath|LastOpenedDocumentPath|LastOpenedDocument|SourceTemplatePath)=(?<val>[^,\r\n]+)",
            match =>
            {
                var key = match.Groups["key"].Value;
                var val = match.Groups["val"].Value.Trim();
                if (string.IsNullOrWhiteSpace(val) ||
                    string.Equals(val, "n/a", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(val, "<redacted>", StringComparison.OrdinalIgnoreCase))
                {
                    return $"{key}={val}";
                }

                return $"{key}={RedactWindowsPathPreservingTail(val)}";
            },
            RegexOptions.IgnoreCase);
        sanitized = LogWindowsPathRegex.Replace(sanitized, match => RedactWindowsPathPreservingTail(match.Value));
        sanitized = Regex.Replace(sanitized, @"https?://[^\s\)）\]】""'<>]+", "<redacted-url>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(sanitized, @"(RawAssistantContentPreview|RawResponsePreview|PreParseText|ErrorResponsePreview)=.*", "$1=<redacted>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(sanitized, @"输入内容：.*", "[System] UserInput=<redacted>", RegexOptions.IgnoreCase);
        sanitized = Regex.Replace(sanitized, @"UserInput=.*", "UserInput=<redacted>", RegexOptions.IgnoreCase);
        return sanitized;
    }

    private string BuildSanitizedLogTextForExportOrCopy()
    {
        if (LogEntries.Count > 0)
        {
            return string.Join(
                Environment.NewLine,
                LogEntries.Select(entry => SanitizeLogText(entry.DisplayText)));
        }

        return SanitizeLogText(Logs);
    }

    private bool TryBuildSafeCopyLogText(string sourceText, out string safeText)
    {
        safeText = SanitizeLogText(sourceText);
        if (ContainsSensitiveLogText(safeText))
        {
            safeText = SanitizeLogText(safeText);
        }

        return !ContainsSensitiveLogText(safeText);
    }

    private static bool ContainsSensitiveLogText(string? text)
    {
        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        return Regex.IsMatch(text, @"ApiBaseUrl=(?!<redacted>)", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"FullRequestUrl=(?!<redacted>)", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"Authorization\s*[:=]\s*(?!<redacted>|Configured)", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"Bearer\s+(?!\*\*\*)", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"\bapi[_-]?key\s*[:=]", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"\bsk-[A-Za-z0-9_-]+", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"[A-Za-z]:\\", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"Raw(ResponsePreview|AssistantContentPreview|PreParseText)\s*=\s*\{", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"CurrentInput=(?!<redacted>)", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"UserInput=(?!<redacted>)", RegexOptions.IgnoreCase) ||
               Regex.IsMatch(text, @"https?://", RegexOptions.IgnoreCase);
    }

    private bool TryValidateClipboardReadback(out bool clipboardContentRedacted)
    {
        clipboardContentRedacted = false;

        try
        {
            if (!System.Windows.Clipboard.ContainsText())
            {
                return false;
            }

            var text = System.Windows.Clipboard.GetText(System.Windows.TextDataFormat.UnicodeText);
            clipboardContentRedacted = !ContainsSensitiveLogText(text);
            return true;
        }
        catch
        {
            return false;
        }
    }

    private async Task<bool> TrySetClipboardTextAsync(string text, int maxRetries = 5)
    {
        text ??= string.Empty;

        if (ClipboardWriterOverride is not null)
        {
            try
            {
                return await ClipboardWriterOverride(text);
            }
            catch
            {
                return false;
            }
        }

        for (var i = 0; i < maxRetries; i++)
        {
            try
            {
                System.Windows.Clipboard.SetText(text, System.Windows.TextDataFormat.UnicodeText);
                return true;
            }
            catch (ThreadStateException)
            {
                return false;
            }
            catch (COMException ex) when ((uint)ex.HResult == 0x800401D0)
            {
                AppendLog($"[Clipboard] OpenClipboard failed, retry {i + 1}/{maxRetries}, HResult=0x{ex.HResult:X8}");
                await Task.Delay(80 * (i + 1));
            }
            catch (ExternalException ex)
            {
                AppendLog($"[Clipboard] Clipboard external exception, retry {i + 1}/{maxRetries}: {ex.Message}");
                await Task.Delay(80 * (i + 1));
            }
        }

        return false;
    }

    private static bool CheckAccessToUiThread()
    {
        var dispatcher = System.Windows.Application.Current?.Dispatcher;
        return dispatcher is null || dispatcher.CheckAccess();
    }

    private static void ExecuteOnUiThread(Action action)
    {
        var dispatcher = System.Windows.Application.Current?.Dispatcher;
        if (dispatcher is null || dispatcher.CheckAccess())
        {
            action();
            return;
        }

        dispatcher.Invoke(action, DispatcherPriority.Send);
    }

    private void EnsureLogCategoryExists(string category)
    {
        if (!LogCategories.Any(item => string.Equals(item, category, StringComparison.OrdinalIgnoreCase)))
        {
            LogCategories.Add(category);
        }
    }

    private void EnsureLogActionExists(string action)
    {
        if (string.IsNullOrWhiteSpace(action))
        {
            return;
        }

        if (!LogActions.Any(item => string.Equals(item, action, StringComparison.OrdinalIgnoreCase)))
        {
            LogActions.Add(action);
        }
    }

    private void UpdateFilteredLogs()
    {
        IEnumerable<LogEntryItem> entries = LogEntries;

        if (!string.Equals(SelectedLogLevel, LogLevelAll, StringComparison.OrdinalIgnoreCase))
        {
            if (SelectedLogLevel is "Info" or "Warning" or "Error")
            {
                entries = entries.Where(entry => string.Equals(entry.Level, SelectedLogLevel, StringComparison.OrdinalIgnoreCase));
            }
            else
            {
                entries = entries.Where(entry => string.Equals(entry.Category, SelectedLogLevel, StringComparison.OrdinalIgnoreCase));
            }
        }

        if (!string.Equals(SelectedLogCategory, LogCategoryAll, StringComparison.OrdinalIgnoreCase))
        {
            entries = entries.Where(entry => string.Equals(entry.Category, SelectedLogCategory, StringComparison.OrdinalIgnoreCase));
        }

        if (!string.Equals(SelectedLogAction, LogActionAll, StringComparison.OrdinalIgnoreCase))
        {
            entries = entries.Where(entry => string.Equals(entry.Action, SelectedLogAction, StringComparison.OrdinalIgnoreCase));
        }

        if (!string.IsNullOrWhiteSpace(LogSearchKeyword))
        {
            entries = entries.Where(entry =>
                entry.DisplayText.Contains(LogSearchKeyword, StringComparison.OrdinalIgnoreCase) ||
                entry.Message.Contains(LogSearchKeyword, StringComparison.OrdinalIgnoreCase) ||
                entry.Exception.Contains(LogSearchKeyword, StringComparison.OrdinalIgnoreCase) ||
                entry.Source.Contains(LogSearchKeyword, StringComparison.OrdinalIgnoreCase));
        }

        Logs = string.Join(Environment.NewLine, entries.Select(entry => entry.DisplayText));
    }

    private static string ResolveLogCategory(string message)
    {
        if (string.IsNullOrWhiteSpace(message))
        {
            return "System";
        }

        if (message.StartsWith("[") && message.Contains(']'))
        {
            var endIndex = message.IndexOf(']');
            if (endIndex > 1)
            {
                return message[1..endIndex];
            }
        }

        if (ContainsAny(message, "solidworks", "sldasm", "sldprt"))
        {
            return "SolidWorks";
        }

        if (ContainsAny(message, "workspace"))
        {
            return "Workspace";
        }

        if (ContainsAny(message, "json", "deserialize", "single json value"))
        {
            return "JSON";
        }

        if (ContainsAny(message, "mapping", "editable-truss-members", "dimensionname", "partfilepath"))
        {
            return "Mapping";
        }

        if (ContainsAny(message, "scan_", "query_", "recommend_", "confirm_", "update_", "reset_", "open_working_model", "action"))
        {
            return "Action";
        }

        if (ContainsAny(message, "llm", "gpt", "openai", "api", "model"))
        {
            return "AI";
        }

        return "System";
    }

    private static string StripLogCategoryPrefix(string message)
    {
        if (string.IsNullOrWhiteSpace(message))
        {
            return string.Empty;
        }

        if (message.StartsWith("[") && message.Contains(']'))
        {
            var endIndex = message.IndexOf(']');
            if (endIndex >= 0 && endIndex < message.Length - 1)
            {
                return message[(endIndex + 1)..].TrimStart();
            }
        }

        return message;
    }

    private static string ResolveLogLevel(string message, Exception? exception)
    {
        if (exception is not null)
        {
            return "Error";
        }

        if (message.Contains("COM 打开文档成功", StringComparison.OrdinalIgnoreCase) ||
            message.Contains("已激活文档：", StringComparison.OrdinalIgnoreCase) ||
            message.Contains("Warnings=0", StringComparison.OrdinalIgnoreCase) ||
            message.Contains("ActivateErrors=0", StringComparison.OrdinalIgnoreCase))
        {
            return "Info";
        }

        if (Regex.IsMatch(message, @"\bwarning\b", RegexOptions.IgnoreCase))
        {
            return "Warning";
        }

        if (Regex.IsMatch(message, @"\berror\b", RegexOptions.IgnoreCase) ||
            Regex.IsMatch(message, @"\bfailed\b", RegexOptions.IgnoreCase) ||
            Regex.IsMatch(message, @"\binvalid\b", RegexOptions.IgnoreCase))
        {
            return "Error";
        }

        return "Info";
    }

    private static string ResolveLogAction(string message)
    {
        var match = Regex.Match(message, @"[a-z]+(?:_[a-z0-9]+)+", RegexOptions.IgnoreCase);
        return match.Success ? match.Value : string.Empty;
    }

    private static bool ContainsAny(string value, params string[] keywords)
    {
        return keywords.Any(keyword => value.Contains(keyword, StringComparison.OrdinalIgnoreCase));
    }

    private void AppendLogToFile(LogEntryItem entry)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(_logFilePath)!);
            File.AppendAllText(_logFilePath, entry.DisplayText + Environment.NewLine, Encoding.UTF8);
        }
        catch
        {
        }
    }

    private static bool IsJsonFormatFailure(Exception exception)
    {
        if (exception is JsonException)
        {
            return true;
        }

        return ContainsAny(
            exception.Message,
            "single json value",
            "json",
            "deserialize",
            "invalid after",
            "unexpected character");
    }

    private static string BuildDebugJsonDisplay(
        string json,
        LlmChatRequestOptions? requestOptions,
        LlmParseResult? parseResult)
    {
        if (parseResult is null)
        {
            return FormatJson(json);
        }

        var mode = requestOptions?.AllowApdlLauncherAction == true
            ? "ApdlLauncherIntent（APDL启动意图判定）"
            : requestOptions?.ReplyOnlyMode == true
                ? "ReplyOnly（纯自然语言问答，不触发模型动作）"
                : "ActionContract（结构化动作与参数解析）";

        var intentLabel = !string.IsNullOrWhiteSpace(requestOptions?.IntentLabel)
            ? requestOptions.IntentLabel.Trim()
            : requestOptions?.ReplyOnlyMode == true
                ? "ReplyOnly"
                : "ActionRouting";

        var cleanReply = LlmService.SanitizeExternalWebCitations(parseResult.Reply);
        var debugPayload = new
        {
            mode,
            intentLabel,
            actions = parseResult.Actions ?? [],
            parameters = parseResult.Parameters ?? [],
            needConfirmation = parseResult.NeedConfirmation,
            questions = parseResult.Questions ?? [],
            replyLength = cleanReply.Length,
            reply = cleanReply
        };

        return JsonSerializer.Serialize(debugPayload, new JsonSerializerOptions
        {
            WriteIndented = true,
            Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
        });
    }

    private static string FormatJson(string json)
    {
        using var document = JsonDocument.Parse(json);
        return JsonSerializer.Serialize(document.RootElement, new JsonSerializerOptions
        {
            WriteIndented = true,
            Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
        });
    }

    private static string ResolveConfigValue(string? value, string fallback)
    {
        return string.IsNullOrWhiteSpace(value) ? fallback : value;
    }
}



