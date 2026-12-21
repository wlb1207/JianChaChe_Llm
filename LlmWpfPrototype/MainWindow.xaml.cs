using System.Collections.Specialized;
using System.ComponentModel;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Data;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using LlmWpfPrototype.Models;
using LlmWpfPrototype.Services;
using LlmWpfPrototype.Services.Chat;
using LlmWpfPrototype.Services.Project;
using LlmWpfPrototype.ViewModels;

namespace LlmWpfPrototype;

public partial class MainWindow : Window
{
    private readonly bool _offlinePreview;
    private INotifyCollectionChanged? _chatMessagesCollection;
    private MainViewModel? _viewModel;
    private readonly object _chatMessagesSyncRoot = new();
    private readonly object _logEntriesSyncRoot = new();
    private readonly object _mappingItemsSyncRoot = new();
    private bool _isChatNearBottom = true;
    private bool _isScrollRequestPending;
    private GridLength _savedSidebarWidth = new(288);
    private string _floatingSelectedText = string.Empty;

    private void OpenSectionLab(object sender, RoutedEventArgs e)
    {
        var lab = new SectionLabWindow(_viewModel?.SectionModel) { Owner = this };
        lab.Show();
    }

    internal async Task RenderVerification(string directory)
    {
        if (_viewModel is null || Content is not FrameworkElement content)
            throw new InvalidOperationException("主窗口尚未完成数据上下文初始化。");
        Directory.CreateDirectory(directory);
        Width = 1920;
        Height = 1200;
        ShowInTaskbar = false;
        WindowStartupLocation = WindowStartupLocation.Manual;

        async Task Capture(string name)
        {
            // Keep the real template disconnected from the desktop and allow bindings
            // and item generators to settle before rasterizing the content root.
            var size = new System.Windows.Size(Width, Height);
            content.Measure(size);
            content.Arrange(new Rect(size));
            content.UpdateLayout();
            await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
            content.UpdateLayout();
            var bitmap = new RenderTargetBitmap((int)Width, (int)Height, 96, 96, PixelFormats.Pbgra32);
            bitmap.Render(content);
            var encoder = new PngBitmapEncoder();
            encoder.Frames.Add(BitmapFrame.Create(bitmap));
            using var stream = File.Create(Path.Combine(directory, name));
            encoder.Save(stream);
        }
        _viewModel.IsCrossSectionPanelExpanded = false;
        await Capture("01_main_home.png");
        _viewModel.IsCrossSectionPanelExpanded = true;
        CrossSectionDrawerScrollViewer.ScrollToTop();
        await Capture("02_main_cross_section_drawer.png");
        if (CrossSectionDrawerScrollViewer.VerticalOffset != 0)
            throw new InvalidOperationException("断面抽屉未回到首屏。");
        CrossSectionDrawerScrollViewer.ScrollToBottom();
        await Dispatcher.Yield(DispatcherPriority.ApplicationIdle);
        await Capture("03_main_cross_section_3c_card.png");
        if (CrossSectionDrawerScrollViewer.ScrollableHeight - CrossSectionDrawerScrollViewer.VerticalOffset > 1)
            throw new InvalidOperationException("断面抽屉未滚动至底部。");
    }

    public MainWindow() : this((string?)null) { }

    public static MainWindow CreateOfflinePreview(string directory) =>
        new(Path.GetFullPath(directory ?? throw new ArgumentNullException(nameof(directory))));

    private MainWindow(string? previewRoot)
    {
        InitializeComponent();
        var appSettings = new AppSettings();
        if (previewRoot is null)
        {
            var validation = StartupValidator.Validate();
            if (!validation.IsValid)
                App.WriteStartupLog("启动自检失败", new InvalidOperationException(validation.Message));
            else if (!string.Equals(validation.Message, "启动自检通过。", StringComparison.Ordinal))
                App.WriteStartupLog("启动自检提示", new InvalidOperationException(validation.Message));
            appSettings = AppConfigLoader.LoadSettings();
        }
        else
        {
            _offlinePreview = true;
            appSettings.Llm.Mode = "Mock";
        }
        var trussChordSectionConfigService = new TrussChordSectionConfigService();
        var editableTrussMemberCatalogService = new EditableTrussMemberCatalogService();
        var dimensionScanCatalogService = new DimensionScanCatalogService();
        var trussParameterMappingRecommendationService = new TrussParameterMappingRecommendationService(dimensionScanCatalogService);
        var parameterDictionaryService = new ParameterDictionaryService(trussChordSectionConfigService);
        var apdlReplacementService = new ApdlReplacementService();
        var solidWorksService = new SolidWorksService(appSettings.SolidWorksWorkspace);
        var trussParameterSetupStateService = new TrussParameterSetupStateService(solidWorksService, dimensionScanCatalogService, editableTrussMemberCatalogService);
        var workspaceManager = new ModelWorkspaceManager(appSettings.SolidWorksWorkspace, solidWorksService);
        var trussMemberCommandParser = new TrussMemberCommandParser(editableTrussMemberCatalogService);
        var commandDispatcher = new CommandDispatcher(solidWorksService, workspaceManager, editableTrussMemberCatalogService, trussMemberCommandParser, dimensionScanCatalogService, trussParameterMappingRecommendationService, trussParameterSetupStateService);
        var llmService = new LlmService(appSettings.Llm, parameterDictionaryService);
        var projectStore = new DesignProjectStoreService(
            Path.Combine(previewRoot ?? AppPaths.DataDirectory, "projects"),
            appSettings.SolidWorksWorkspace);

        DataContext = new MainViewModel(
            llmService,
            parameterDictionaryService,
            apdlReplacementService,
            solidWorksService,
            commandDispatcher,
            workspaceManager,
            appSettings.Llm,
            trussChordSectionConfigService,
            editableTrussMemberCatalogService,
            dimensionScanCatalogService,
            trussParameterMappingRecommendationService,
            trussMemberCommandParser,
            appSettings.Simulation,
            projectStore: projectStore);

        _viewModel = DataContext as MainViewModel;
        if (_viewModel is not null)
        {
            _viewModel.PropertyChanged += ViewModel_PropertyChanged;
            _viewModel.FocusUserInputRequested += OnFocusUserInputRequested;
            _viewModel.FocusSideChatInputRequested += OnFocusSideChatInputRequested;
            _viewModel.SideChatScrollToBottomRequested += OnSideChatScrollToBottomRequested;
        }

        Loaded += MainWindow_Loaded;
        Closed += MainWindow_Closed;
        SizeChanged += MainWindow_SizeChanged;
        PreviewKeyDown += MainWindow_PreviewKeyDown;
        Deactivated += (_, _) => HideSelectionActionPopup();
        LocationChanged += (_, _) => HideSelectionActionPopup();
        PreviewMouseDown += Window_PreviewMouseDownForSelection;
        AddHandler(MouseLeftButtonUpEvent, new MouseButtonEventHandler(Window_MouseLeftButtonUpForSelection), handledEventsToo: true);
    }

    public MainWindow(MainViewModel customViewModel)
    {
        _offlinePreview = false;
        InitializeComponent();
        DataContext = customViewModel;
        _viewModel = customViewModel;
    }

    private void MainWindow_PreviewKeyDown(object sender, System.Windows.Input.KeyEventArgs e)
    {
        var hasCtrl = (Keyboard.Modifiers & ModifierKeys.Control) == ModifierKeys.Control;
        if (hasCtrl && e.Key == Key.L && _viewModel is not null)
        {
            var selected = TryGetCurrentChatSelectionText();
            if (!string.IsNullOrWhiteSpace(selected))
            {
                e.Handled = true;
                HideSelectionActionPopup();
                _viewModel.QuoteTextToMainInputCommand.Execute(selected);
                return;
            }
        }

        if (hasCtrl && e.Key == Key.E && _viewModel is not null)
        {
            var selected = TryGetCurrentChatSelectionText();
            e.Handled = true;
            HideSelectionActionPopup();
            if (!string.IsNullOrWhiteSpace(selected))
            {
                _viewModel.OpenSideChatWithQuoteCommand.Execute(selected);
            }
            else
            {
                _viewModel.ToggleSideChatPanelCommand.Execute(null);
            }
            return;
        }

        if (e.Key == Key.Escape)
        {
            if (SelectionActionPopup.IsOpen)
            {
                e.Handled = true;
                HideSelectionActionPopup();
                return;
            }

            if (_viewModel?.IsSideChatBusy == true &&
                SideChatInputTextBox.IsKeyboardFocusWithin &&
                _viewModel.CancelSideChatCommand.CanExecute(null))
            {
                e.Handled = true;
                _viewModel.CancelSideChatCommand.Execute(null);
                return;
            }

            if (_viewModel?.CanCancelActiveTask == true && _viewModel.CancelChatCommand.CanExecute(null))
            {
                e.Handled = true;
                _viewModel.CancelChatCommand.Execute(null);
            }
        }
    }

    private void OnFocusUserInputRequested()
    {
        Dispatcher.BeginInvoke(() =>
        {
            UserInputTextBox.Focus();
            UserInputTextBox.CaretIndex = UserInputTextBox.Text?.Length ?? 0;
        }, DispatcherPriority.Input);
    }

    private void OnFocusSideChatInputRequested()
    {
        Dispatcher.BeginInvoke(() =>
        {
            if (SideChatInputTextBox.IsVisible)
            {
                SideChatInputTextBox.Focus();
                SideChatInputTextBox.CaretIndex = SideChatInputTextBox.Text?.Length ?? 0;
            }
        }, DispatcherPriority.Input);
    }

    private void OnSideChatScrollToBottomRequested()
    {
        Dispatcher.BeginInvoke(() =>
        {
            if (SideChatScrollViewer.IsLoaded && SideChatScrollViewer.IsVisible)
            {
                SideChatScrollViewer.ScrollToEnd();
            }
        }, DispatcherPriority.Background);
    }

    private void ViewModel_PropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (_viewModel is null)
        {
            return;
        }

        if (string.Equals(e.PropertyName, nameof(MainViewModel.ShowWelcomeDashboard), StringComparison.Ordinal) &&
            _viewModel.ShowWelcomeDashboard)
        {
            RequestScrollChatToTop();
            return;
        }

        if (!string.Equals(e.PropertyName, nameof(MainViewModel.IsProjectSidebarVisible), StringComparison.Ordinal))
        {
            return;
        }

        if (_viewModel.IsProjectSidebarVisible)
        {
            SidebarColumn.MinWidth = 236;
            SidebarColumn.MaxWidth = 400;
            SidebarColumn.Width = _savedSidebarWidth.Value >= 236 ? _savedSidebarWidth : new GridLength(288);
            SplitterColumn.Width = new GridLength(10);
        }
        else
        {
            if (SidebarColumn.ActualWidth >= 236)
            {
                _savedSidebarWidth = new GridLength(SidebarColumn.ActualWidth);
            }
            SidebarColumn.MinWidth = 0;
            SidebarColumn.MaxWidth = 0;
            SidebarColumn.Width = new GridLength(0);
            SplitterColumn.Width = new GridLength(0);
        }
    }

    private void UserInputTextBox_PreviewKeyDown(object sender, System.Windows.Input.KeyEventArgs e)
    {
        if ((Keyboard.Modifiers & ModifierKeys.Control) == ModifierKeys.Control && e.Key == Key.V)
        {
            if (TryPasteImageFromClipboard())
            {
                e.Handled = true;
                return;
            }
        }

        if (e.Key != Key.Enter)
        {
            return;
        }

        if ((Keyboard.Modifiers & ModifierKeys.Shift) == ModifierKeys.Shift)
        {
            return;
        }

        e.Handled = true;
        if (_viewModel?.PrimaryActionCommand.CanExecute(null) == true)
        {
            _viewModel.PrimaryActionCommand.Execute(null);
        }
    }

    private bool TryPasteImageFromClipboard()
    {
        if (_viewModel is null)
        {
            return false;
        }

        try
        {
            // Prefer native lossless PNG clipboard stream when modern snipping tools provide one.
            if (System.Windows.Clipboard.ContainsData("PNG") &&
                System.Windows.Clipboard.GetData("PNG") is Stream pngStream &&
                pngStream.Length > 0)
            {
                using (pngStream)
                {
                    if (_viewModel.TryAddClipboardImageStream(pngStream))
                    {
                        return true;
                    }
                }
            }

            if (System.Windows.Clipboard.ContainsImage())
            {
                var bitmap = System.Windows.Clipboard.GetImage();
                if (bitmap is not null)
                {
                    _viewModel.TryAddClipboardImage(bitmap);
                    return true;
                }
            }

            if (System.Windows.Clipboard.ContainsFileDropList())
            {
                var dropped = System.Windows.Clipboard.GetFileDropList();
                var imagePaths = dropped
                    .Cast<string?>()
                    .Where(ChatImageAttachmentService.IsSupportedImageFile)
                    .Cast<string>()
                    .ToArray();
                if (imagePaths.Length > 0)
                {
                    _viewModel.TryAddImageFiles(imagePaths);
                    return true;
                }
            }
        }
        catch
        {
        }

        return false;
    }

    private void Composer_PreviewDragOver(object sender, System.Windows.DragEventArgs e)
    {
        if (e.Data.GetDataPresent(System.Windows.DataFormats.FileDrop) &&
            e.Data.GetData(System.Windows.DataFormats.FileDrop) is string[] files &&
            files.Any(ChatImageAttachmentService.IsSupportedImageFile))
        {
            e.Effects = System.Windows.DragDropEffects.Copy;
            e.Handled = true;
        }
    }

    private void Composer_Drop(object sender, System.Windows.DragEventArgs e)
    {
        if (_viewModel is null ||
            !e.Data.GetDataPresent(System.Windows.DataFormats.FileDrop) ||
            e.Data.GetData(System.Windows.DataFormats.FileDrop) is not string[] files)
        {
            return;
        }

        var imageFiles = files.Where(ChatImageAttachmentService.IsSupportedImageFile).ToArray();
        if (imageFiles.Length == 0)
        {
            return;
        }

        e.Handled = true;
        _viewModel.TryAddImageFiles(imageFiles);
        UserInputTextBox.Focus();
    }

    private void ProjectMetaTextBox_KeyDown(object sender, System.Windows.Input.KeyEventArgs e)
    {
        if (e.Key == Key.Enter)
        {
            e.Handled = true;
            _viewModel?.SaveProjectMetaCommand.Execute(null);
        }
        else if (e.Key == Key.Escape)
        {
            e.Handled = true;
            _viewModel?.CancelEditProjectMetaCommand.Execute(null);
        }
    }

    private void ClearConversationButton_Click(object sender, RoutedEventArgs e)
    {
        if (_viewModel is null || !_viewModel.ClearConversationCommand.CanExecute(null))
        {
            return;
        }

        var result = System.Windows.MessageBox.Show(
            this,
            "确定要清空当前这一条对话中的消息吗？\n\n（不会影响当前项目三维模型及其他历史对话。）",
            "确认清空消息",
            MessageBoxButton.YesNo,
            MessageBoxImage.Question);

        if (result == MessageBoxResult.Yes)
        {
            _viewModel.ClearConversationCommand.Execute(null);
        }
    }

    private void DeleteProjectMenuItem_Click(object sender, RoutedEventArgs e)
    {
        if (_viewModel is null ||
            sender is not System.Windows.Controls.MenuItem { Tag: DesignProjectItemViewModel projectItem })
        {
            return;
        }

        var result = System.Windows.MessageBox.Show(
            this,
            $"确定要删除项目“{projectItem.RawName}”及其全部历史对话吗？\n\n此操作不可恢复。",
            "确认删除项目",
            MessageBoxButton.YesNo,
            MessageBoxImage.Warning);

        if (result == MessageBoxResult.Yes)
        {
            _viewModel.DeleteProjectCommand.Execute(projectItem);
        }
    }

    private void DeleteConversationMenuItem_Click(object sender, RoutedEventArgs e)
    {
        if (_viewModel is null ||
            sender is not System.Windows.Controls.MenuItem { Tag: DesignConversationItemViewModel convItem })
        {
            return;
        }

        var result = System.Windows.MessageBox.Show(
            this,
            $"确定要删除对话“{convItem.Title}”吗？",
            "确认删除对话",
            MessageBoxButton.YesNo,
            MessageBoxImage.Warning);

        if (result == MessageBoxResult.Yes)
        {
            _viewModel.DeleteConversationCommand.Execute(convItem);
        }
    }

    private async void CopyBubbleButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not System.Windows.Controls.Button button ||
            button.DataContext is not ChatMessage message ||
            string.IsNullOrWhiteSpace(message.Text))
        {
            return;
        }

        try
        {
            System.Windows.Clipboard.SetText(message.Text);
            button.Content = "已复制 ✓";
            await Task.Delay(1400);
            button.Content = "复制";
        }
        catch
        {
        }
    }

    private void ProjectMoreButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not System.Windows.Controls.Button button)
        {
            return;
        }

        DependencyObject? current = button;
        while (current is not null and not Border { ContextMenu: not null })
        {
            current = VisualTreeHelper.GetParent(current);
        }

        if (current is Border { ContextMenu: { } menu } cardBorder)
        {
            menu.PlacementTarget = cardBorder;
            menu.IsOpen = true;
            e.Handled = true;
        }
    }

    private void MainWindow_Loaded(object sender, RoutedEventArgs e)
    {
        EnableCollectionSynchronization();
        AttachChatCollection();
        UpdateAdvancedDebugTabHeight();
        RequestScrollChatToBottom(force: true);
        RequestScrollLogToBottom(force: true);
        if (!_offlinePreview) _ = _viewModel?.ProbeLlmConnectionAsync(isStartupProbe: true);
    }

    private void MainWindow_Closed(object? sender, EventArgs e)
    {
        _viewModel?.FlushActiveSessionOnExit();
        if (_viewModel is not null)
        {
            _viewModel.PropertyChanged -= ViewModel_PropertyChanged;
        }
        DetachChatCollection();
    }

    private void MainWindow_SizeChanged(object sender, SizeChangedEventArgs e)
    {
        UpdateAdvancedDebugTabHeight();
    }

    private void AttachChatCollection()
    {
        if (DataContext is not MainViewModel viewModel)
        {
            return;
        }

        if (ReferenceEquals(_chatMessagesCollection, viewModel.ChatMessages))
        {
            return;
        }

        DetachChatCollection();
        _chatMessagesCollection = viewModel.ChatMessages;
        _chatMessagesCollection.CollectionChanged += ChatMessages_CollectionChanged;
    }

    private void DetachChatCollection()
    {
        if (_chatMessagesCollection is null)
        {
            return;
        }

        _chatMessagesCollection.CollectionChanged -= ChatMessages_CollectionChanged;
        _chatMessagesCollection = null;
    }

    private void EnableCollectionSynchronization()
    {
        if (_viewModel is null)
        {
            return;
        }

        BindingOperations.EnableCollectionSynchronization(_viewModel.ChatMessages, _chatMessagesSyncRoot);
        BindingOperations.EnableCollectionSynchronization(_viewModel.LogEntries, _logEntriesSyncRoot);
        BindingOperations.EnableCollectionSynchronization(_viewModel.EditableTrussMemberMappings, _mappingItemsSyncRoot);
    }

    private void ChatMessages_CollectionChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        var force = e.Action == NotifyCollectionChangedAction.Reset;
        RequestScrollChatToBottom(force);
    }

    private void ChatScrollViewer_ScrollChanged(object sender, ScrollChangedEventArgs e)
    {
        if (Math.Abs(e.VerticalChange) > 0.5)
        {
            HideSelectionActionPopup();
        }

        _isChatNearBottom = ChatScrollViewer.ScrollableHeight <= 0 ||
                            ChatScrollViewer.VerticalOffset >= ChatScrollViewer.ScrollableHeight - 24;
    }

    private void RequestScrollChatToBottom(bool force)
    {
        if (_isScrollRequestPending && !force)
        {
            return;
        }

        _isScrollRequestPending = true;
        Dispatcher.InvokeAsync(() =>
        {
            _isScrollRequestPending = false;
            ScrollChatToBottom(force);
        }, DispatcherPriority.Render);
    }

    private void RequestScrollChatToTop()
    {
        Dispatcher.InvokeAsync(() =>
        {
            if (ChatScrollViewer.IsLoaded && _viewModel?.ShowWelcomeDashboard == true)
            {
                ChatScrollViewer.ScrollToTop();
            }
        }, DispatcherPriority.Render);
    }

    private void ScrollChatToBottom(bool force)
    {
        if (_viewModel?.ShowWelcomeDashboard == true)
        {
            if (ChatScrollViewer.IsLoaded)
            {
                ChatScrollViewer.ScrollToTop();
            }
            return;
        }

        if (!force && !_isChatNearBottom)
        {
            return;
        }

        if (!ChatScrollViewer.IsLoaded)
        {
            RequestScrollChatToBottom(force: true);
            return;
        }

        ChatScrollViewer.ScrollToVerticalOffset(ChatScrollViewer.ScrollableHeight);
        _isChatNearBottom = true;
    }

    private void LogTextBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        RequestScrollLogToBottom(force: false);
    }

    private void LogTextBox_IsVisibleChanged(object sender, DependencyPropertyChangedEventArgs e)
    {
        if (e.NewValue is true)
        {
            RequestScrollLogToBottom(force: false);
        }
    }

    private void AdvancedDebugPanel_IsVisibleChanged(object sender, DependencyPropertyChangedEventArgs e)
    {
        if (e.NewValue is true && ReferenceEquals(AdvancedDebugTabControl.SelectedItem, LogOutputTabItem))
        {
            RequestScrollLogToBottom(force: false);
        }
    }

    private async void CopyJsonButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not System.Windows.Controls.Button button ||
            _viewModel is null ||
            string.IsNullOrWhiteSpace(_viewModel.JsonOutput))
        {
            return;
        }

        try
        {
            System.Windows.Clipboard.SetText(_viewModel.JsonOutput);
            button.Content = "已复制 ✓";
            await Task.Delay(1400);
            button.Content = "复制 JSON";
        }
        catch
        {
        }
    }

    private void AdvancedDebugTabControl_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (e.OriginalSource == AdvancedDebugTabControl &&
            ReferenceEquals(AdvancedDebugTabControl.SelectedItem, LogOutputTabItem))
        {
            RequestScrollLogToBottom(force: false);
        }
    }

    private void ScrollLogToBottomButton_Click(object sender, RoutedEventArgs e)
    {
        RequestScrollLogToBottom(force: true);
        LogTextBox.Focus();
    }

    private void LogAutoScrollCheckBox_Checked(object sender, RoutedEventArgs e)
    {
        RequestScrollLogToBottom(force: true);
    }

    private void RequestScrollLogToBottom(bool force)
    {
        Dispatcher.InvokeAsync(() =>
        {
            if (!force && (_viewModel?.IsLogAutoScrollEnabled != true))
            {
                return;
            }

            if (!LogTextBox.IsVisible)
            {
                return;
            }

            LogTextBox.CaretIndex = LogTextBox.Text.Length;
            LogTextBox.ScrollToEnd();
        }, DispatcherPriority.Loaded);
    }

    private void UpdateAdvancedDebugTabHeight()
    {
        if (!IsLoaded)
        {
            return;
        }

        var targetHeight = Math.Max(220d, ActualHeight * 0.30d);
        AdvancedDebugTabControl.Height = targetHeight;
    }

    private void ConfigureApiKeyButton_Click(object sender, RoutedEventArgs e)
    {
        if (_viewModel is null)
        {
            return;
        }

        var envName = _viewModel.ConfiguredApiKeyEnvName;
        var currentKey = LocalSecretStore.ResolveApiKey(envName, out var currentSource);
        var masked = LocalSecretStore.GetMaskedPreview(currentKey);

        var dialog = new Window
        {
            Title = "配置云端大模型 API Key",
            Owner = this,
            Width = 500,
            SizeToContent = SizeToContent.Height,
            ResizeMode = ResizeMode.NoResize,
            WindowStartupLocation = WindowStartupLocation.CenterOwner,
            Background = System.Windows.Media.Brushes.White,
            FontFamily = FontFamily
        };

        var root = new StackPanel { Margin = new Thickness(20) };
        root.Children.Add(new TextBlock
        {
            Text = "配置 ChatGPT / OpenAI 兼容接口 API Key",
            FontSize = 15,
            FontWeight = FontWeights.SemiBold,
            Foreground = new SolidColorBrush(System.Windows.Media.Color.FromRgb(15, 23, 42))
        });

        root.Children.Add(new TextBlock
        {
            Margin = new Thickness(0, 6, 0, 12),
            Text = $"当前模型：{_viewModel.ConfiguredModelName} · 环境变量名：{envName}\n当前状态：{currentSource}（{masked}）\n密钥仅通过 Windows DPAPI 在本机当前用户账户下加密存储，绝不写入项目代码或配置文件。",
            FontSize = 12,
            Foreground = new SolidColorBrush(System.Windows.Media.Color.FromRgb(71, 85, 105)),
            TextWrapping = TextWrapping.Wrap,
            LineHeight = 19
        });

        root.Children.Add(new TextBlock
        {
            Text = "请输入新的 API Key（例如 sk-...）：",
            FontSize = 12.5,
            FontWeight = FontWeights.Medium,
            Foreground = new SolidColorBrush(System.Windows.Media.Color.FromRgb(51, 65, 85)),
            Margin = new Thickness(0, 0, 0, 6)
        });

        var keyBox = new PasswordBox
        {
            Height = 34,
            Padding = new Thickness(8, 5, 8, 5),
            FontSize = 13,
            VerticalContentAlignment = VerticalAlignment.Center
        };
        root.Children.Add(keyBox);

        var syncUserEnvCheck = new System.Windows.Controls.CheckBox
        {
            Content = $"同时写入当前 Windows 用户环境变量 {envName}（推荐：直接双击启动程序也永久有效）",
            IsChecked = true,
            Margin = new Thickness(0, 10, 0, 16),
            FontSize = 12,
            Foreground = new SolidColorBrush(System.Windows.Media.Color.FromRgb(51, 65, 85))
        };
        root.Children.Add(syncUserEnvCheck);

        var buttonsPanel = new DockPanel { LastChildFill = false };
        var clearBtn = new System.Windows.Controls.Button
        {
            Content = "清除本机 Key",
            Padding = new Thickness(12, 6, 12, 6),
            FontSize = 12.5,
            Foreground = new SolidColorBrush(System.Windows.Media.Color.FromRgb(185, 28, 28)),
            Background = new SolidColorBrush(System.Windows.Media.Color.FromRgb(254, 242, 242)),
            BorderBrush = new SolidColorBrush(System.Windows.Media.Color.FromRgb(254, 202, 202)),
            BorderThickness = new Thickness(1),
            Cursor = System.Windows.Input.Cursors.Hand
        };
        DockPanel.SetDock(clearBtn, Dock.Left);
        clearBtn.Click += (_, _) =>
        {
            LocalSecretStore.DeleteApiKey(envName, alsoClearUserEnvironment: syncUserEnvCheck.IsChecked == true);
            dialog.DialogResult = true;
            dialog.Close();
        };

        var cancelBtn = new System.Windows.Controls.Button
        {
            Content = "取消",
            Padding = new Thickness(14, 6, 14, 6),
            Margin = new Thickness(8, 0, 0, 0),
            FontSize = 12.5,
            IsCancel = true,
            Cursor = System.Windows.Input.Cursors.Hand
        };
        DockPanel.SetDock(cancelBtn, Dock.Right);

        var saveBtn = new System.Windows.Controls.Button
        {
            Content = "保存并测试连通",
            Padding = new Thickness(16, 6, 16, 6),
            FontSize = 12.5,
            FontWeight = FontWeights.SemiBold,
            IsDefault = true,
            Foreground = System.Windows.Media.Brushes.White,
            Background = new SolidColorBrush(System.Windows.Media.Color.FromRgb(2, 132, 199)),
            BorderThickness = new Thickness(0),
            Cursor = System.Windows.Input.Cursors.Hand
        };
        DockPanel.SetDock(saveBtn, Dock.Right);
        saveBtn.Click += (_, _) =>
        {
            var entered = keyBox.Password?.Trim() ?? string.Empty;
            if (string.IsNullOrWhiteSpace(entered))
            {
                System.Windows.MessageBox.Show(dialog, "请输入有效的 API Key，或点击左下角「清除本机 Key」。", "提示", MessageBoxButton.OK, MessageBoxImage.Information);
                return;
            }

            LocalSecretStore.SaveApiKey(entered, envName, alsoPersistToUserEnvironment: syncUserEnvCheck.IsChecked == true);
            dialog.DialogResult = true;
            dialog.Close();
        };

        buttonsPanel.Children.Add(clearBtn);
        buttonsPanel.Children.Add(cancelBtn);
        buttonsPanel.Children.Add(saveBtn);
        root.Children.Add(buttonsPanel);

        dialog.Content = root;
        dialog.Loaded += (_, _) => keyBox.Focus();

        if (dialog.ShowDialog() == true)
        {
            _ = _viewModel.ProbeLlmConnectionAsync(isStartupProbe: false);
        }
    }

    private void ContextualFigureCardButton_Click(object sender, RoutedEventArgs e)
    {
        if (sender is System.Windows.Controls.Button { Tag: Services.Rag.LocalKnowledgeFigureItem fig })
        {
            Presentation.RagFormattedText.OpenLocalKnowledgeFigurePreview(fig.Title, fig.RelativeAssetPath);
        }
    }

    private void SideChatInputTextBox_PreviewKeyDown(object sender, System.Windows.Input.KeyEventArgs e)
    {
        if (e.Key != Key.Enter)
        {
            return;
        }

        if ((Keyboard.Modifiers & ModifierKeys.Shift) == ModifierKeys.Shift)
        {
            return;
        }

        e.Handled = true;
        if (_viewModel?.SendSideChatCommand.CanExecute(null) == true)
        {
            _viewModel.SendSideChatCommand.Execute(null);
        }
    }

    private void FloatingQuoteButton_Click(object sender, RoutedEventArgs e)
    {
        var text = _floatingSelectedText;
        HideSelectionActionPopup();
        if (!string.IsNullOrWhiteSpace(text))
        {
            _viewModel?.QuoteTextToMainInputCommand.Execute(text);
        }
    }

    private void FloatingSideChatButton_Click(object sender, RoutedEventArgs e)
    {
        var text = _floatingSelectedText;
        HideSelectionActionPopup();
        if (!string.IsNullOrWhiteSpace(text))
        {
            _viewModel?.OpenSideChatWithQuoteCommand.Execute(text);
        }
    }

    private void HideSelectionActionPopup()
    {
        if (SelectionActionPopup.IsOpen)
        {
            SelectionActionPopup.IsOpen = false;
        }

        _floatingSelectedText = string.Empty;
    }

    private void Window_PreviewMouseDownForSelection(object sender, MouseButtonEventArgs e)
    {
        if (!SelectionActionPopup.IsOpen)
        {
            return;
        }

        // If user clicks inside the floating popup itself, let its button click handler fire
        if (SelectionActionPopup.Child is DependencyObject popupRoot &&
            e.OriginalSource is DependencyObject src &&
            IsDescendantOf(src, popupRoot))
        {
            return;
        }

        HideSelectionActionPopup();
    }

    private void Window_MouseLeftButtonUpForSelection(object sender, MouseButtonEventArgs e)
    {
        if (e.OriginalSource is not DependencyObject source)
        {
            return;
        }

        if (SelectionActionPopup.Child is DependencyObject popupRoot && IsDescendantOf(source, popupRoot))
        {
            return;
        }

        // Ignore selections inside editable input boxes or the side-chat itself
        var rtb = FindVisualOrLogicalAncestor<Presentation.RagFormattedText>(source);
        var readOnlyTb = rtb is null ? FindVisualOrLogicalAncestor<System.Windows.Controls.TextBox>(source) : null;
        if (rtb is null && (readOnlyTb is null || !readOnlyTb.IsReadOnly))
        {
            return;
        }

        if (SideChatScrollViewer is not null && IsDescendantOf(source, SideChatScrollViewer))
        {
            return;
        }

        var releasePos = e.GetPosition(this);
        Dispatcher.BeginInvoke(() =>
        {
            var selected = ExtractSelectionFromControl(rtb, readOnlyTb);
            if (string.IsNullOrWhiteSpace(selected) || selected.Length < 2)
            {
                HideSelectionActionPopup();
                return;
            }

            _floatingSelectedText = selected;
            SelectionActionPopup.PlacementTarget = this;
            var targetX = Math.Clamp(releasePos.X - 115, 16, Math.Max(16, ActualWidth - 265));
            var targetY = Math.Clamp(releasePos.Y - 48, 14, Math.Max(14, ActualHeight - 60));
            SelectionActionPopup.HorizontalOffset = targetX;
            SelectionActionPopup.VerticalOffset = targetY;
            SelectionActionPopup.IsOpen = true;
        }, DispatcherPriority.Input);
    }

    private string TryGetCurrentChatSelectionText()
    {
        if (Keyboard.FocusedElement is DependencyObject focused)
        {
            var rtb = FindVisualOrLogicalAncestor<Presentation.RagFormattedText>(focused);
            if (rtb is not null)
            {
                var txt = ExtractSelectionFromControl(rtb, null);
                if (!string.IsNullOrWhiteSpace(txt))
                {
                    return txt;
                }
            }

            if (focused is System.Windows.Controls.TextBox { IsReadOnly: true } tb &&
                !string.IsNullOrWhiteSpace(tb.SelectedText))
            {
                return tb.SelectedText.Trim();
            }
        }

        return _floatingSelectedText;
    }

    private static string ExtractSelectionFromControl(
        Presentation.RagFormattedText? rtb,
        System.Windows.Controls.TextBox? readOnlyTb)
    {
        try
        {
            if (rtb is not null)
            {
                return (rtb.Selection?.Text ?? string.Empty).Trim();
            }

            if (readOnlyTb is { IsReadOnly: true })
            {
                return (readOnlyTb.SelectedText ?? string.Empty).Trim();
            }
        }
        catch
        {
        }

        return string.Empty;
    }

    private static T? FindVisualOrLogicalAncestor<T>(DependencyObject? current) where T : DependencyObject
    {
        while (current is not null)
        {
            if (current is T match)
            {
                return match;
            }

            current = current is Visual or System.Windows.Media.Media3D.Visual3D
                ? VisualTreeHelper.GetParent(current) ?? LogicalTreeHelper.GetParent(current)
                : LogicalTreeHelper.GetParent(current);
        }

        return null;
    }

    private static bool IsDescendantOf(DependencyObject? child, DependencyObject ancestor)
    {
        var cur = child;
        while (cur is not null)
        {
            if (ReferenceEquals(cur, ancestor))
            {
                return true;
            }

            cur = cur is Visual or System.Windows.Media.Media3D.Visual3D
                ? VisualTreeHelper.GetParent(cur) ?? LogicalTreeHelper.GetParent(cur)
                : LogicalTreeHelper.GetParent(cur);
        }

        return false;
    }
}
