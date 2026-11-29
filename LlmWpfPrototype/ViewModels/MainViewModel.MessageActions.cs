using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.ViewModels;

public sealed partial class MainViewModel
{
    public event Action? FocusUserInputRequested;

    public AsyncRelayCommand<ChatMessage> RetryMessageCommand { get; private set; } = null!;

    public RelayCommand<ChatMessage> WithdrawMessageCommand { get; private set; } = null!;

    private void InitializeMessageActionCommands()
    {
        RetryMessageCommand = new AsyncRelayCommand<ChatMessage>(
            RetryFromMessageAsync,
            CanManipulateChatMessage);
        WithdrawMessageCommand = new RelayCommand<ChatMessage>(
            WithdrawMessageToInput,
            CanManipulateChatMessage);
    }

    private bool CanManipulateChatMessage(ChatMessage? message)
    {
        if (message is null || message.IsSystemWelcomeAnchor)
        {
            return false;
        }

        // Only lock withdraw/retry during an exclusive SolidWorks 3D write/rebuild transaction so the assembly cannot be corrupted.
        // During ordinary LLM thinking, RAG search, image analysis, or ANSYS waiting, users can withdraw/edit or retry at any time!
        if (IsCadExclusiveOperationRunning)
        {
            return false;
        }

        return TryResolveTurnUserIndex(message, out _);
    }

    private bool TryResolveTurnUserIndex(ChatMessage? message, out int userIndex)
    {
        userIndex = -1;
        if (message is null)
        {
            return false;
        }

        var idx = ChatMessages.IndexOf(message);
        if (idx < 0)
        {
            return false;
        }

        if (message.IsUser)
        {
            userIndex = idx;
            return true;
        }

        // Walk backward to the user message that initiated this reply / failed turn.
        for (var i = idx - 1; i >= 0; i--)
        {
            if (ChatMessages[i].IsUser)
            {
                userIndex = i;
                return true;
            }
        }

        return false;
    }

    private bool TryRollbackConversationFromUserIndex(
        int userIndex,
        out string restoredText,
        out List<ChatImageAttachment> restoredImages)
    {
        restoredText = string.Empty;
        restoredImages = [];
        if (userIndex < 0 || userIndex >= ChatMessages.Count || !ChatMessages[userIndex].IsUser)
        {
            return false;
        }

        var userMessage = ChatMessages[userIndex];
        restoredText = userMessage.Text ?? string.Empty;
        if (userMessage.AttachedImages is { Count: > 0 } imgs)
        {
            restoredImages = imgs.ToList();
        }

        // Count how many user turns remain strictly before userIndex so _memoryStore stays aligned.
        var keptUserTurns = 0;
        for (var i = 0; i < userIndex; i++)
        {
            if (ChatMessages[i].IsUser)
            {
                keptUserTurns++;
            }
        }

        // Remove the target user bubble and every message below it (e.g., failed reply / stale subsequent turns).
        for (var i = ChatMessages.Count - 1; i >= userIndex; i--)
        {
            ChatMessages.RemoveAt(i);
        }

        _memoryStore.TruncateTurnsToCount(keptUserTurns);
        ClearPendingBusinessPlan();
        ClearPendingModificationIntent();
        _pendingResetWorkspaceConfirmation = false;

        // Restore any images originally attached to that user turn.
        ClearPendingImageAttachments();
        foreach (var img in restoredImages)
        {
            PendingImageAttachments.Add(img);
        }
        NotifyPendingImagesChanged();

        DesignStatus = StatusWaitingInput;
        PersistActiveConversationSnapshot();
        RefreshSummaryProperties();
        RefreshWelcomeDashboard();
        RefreshActionState();
        return true;
    }

    private void WithdrawMessageToInput(ChatMessage? message)
    {
        if (!CanManipulateChatMessage(message) || !TryResolveTurnUserIndex(message, out var userIndex))
        {
            return;
        }

        var interruptedActiveTask = IsCurrentConversationBusy && CancelAndDetachCurrentConversationTaskForWithdraw();

        if (!TryRollbackConversationFromUserIndex(userIndex, out var restoredText, out _))
        {
            return;
        }

        UserInput = restoredText;
        StatusMessage = interruptedActiveTask
            ? "已中止当前思考并将提问撤回至输入框，修改后可直接回车重发。"
            : "已撤回该轮对话并回填至输入框，可修改后重新发送。";
        AppendLog($"[Chat] Withdrew turn at messageIndex={userIndex} back to input box (chars={restoredText.Length}, interruptedActiveTask={interruptedActiveTask}).");
        FocusUserInputRequested?.Invoke();
    }

    private async Task RetryFromMessageAsync(ChatMessage? message)
    {
        if (!CanManipulateChatMessage(message) || !TryResolveTurnUserIndex(message, out var userIndex))
        {
            return;
        }

        var interruptedActiveTask = IsCurrentConversationBusy && CancelAndDetachCurrentConversationTaskForWithdraw();

        if (!TryRollbackConversationFromUserIndex(userIndex, out var restoredText, out var restoredImages))
        {
            return;
        }

        if (string.IsNullOrWhiteSpace(restoredText) && restoredImages.Count == 0)
        {
            return;
        }

        AppendLog($"[Chat] Retrying turn from messageIndex={userIndex} (chars={restoredText.Length}, images={restoredImages.Count}, interruptedActiveTask={interruptedActiveTask}).");
        UserInput = restoredText;
        StatusMessage = "正在重新发送该轮消息...";
        await SendUserMessageAsync();
    }
}
