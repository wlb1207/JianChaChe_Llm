using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;

namespace LlmWpfPrototype.Services;

/// <summary>
/// Stores and resolves local API keys securely using Windows DPAPI (CurrentUser scope, crypt32.dll)
/// with zero external NuGet dependencies and zero plaintext persistence in the workspace or git repo.
/// Resolution priority:
/// 1. Process environment variable
/// 2. User environment variable
/// 3. Machine environment variable
/// 4. Local DPAPI-encrypted user secret store in the per-user engineering workspace
/// </summary>
public static class LocalSecretStore
{
    private const int CryptProtectUiForbidden = 0x1;
    private static readonly byte[] EntropyBytes = Encoding.UTF8.GetBytes("SanliuBridgeCar.LlmApiKey.DPAPI.v1");

    public static string DefaultStoreDirectory => Path.Combine(AppPaths.UserWorkspace, "credentials");

    // Preserve existing DPAPI entropy and read-only migration support. Never write to the old location.
    private static string LegacyStoreDirectory =>
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SanliuBridgeCar");

    public static string ResolveApiKey(
        string? envName,
        out string source,
        string? storeDirectoryOverride = null)
    {
        var normalizedEnv = NormalizeEnvName(envName);

        var processValue = Environment.GetEnvironmentVariable(normalizedEnv, EnvironmentVariableTarget.Process)?.Trim();
        if (!string.IsNullOrWhiteSpace(processValue))
        {
            source = $"进程环境变量 ({ResearchScope.NeutralText(normalizedEnv)})";
            return processValue;
        }

        var userValue = TryReadEnvironmentVariable(normalizedEnv, EnvironmentVariableTarget.User);
        if (!string.IsNullOrWhiteSpace(userValue))
        {
            source = $"用户环境变量 ({ResearchScope.NeutralText(normalizedEnv)})";
            return userValue;
        }

        var machineValue = TryReadEnvironmentVariable(normalizedEnv, EnvironmentVariableTarget.Machine);
        if (!string.IsNullOrWhiteSpace(machineValue))
        {
            source = $"系统环境变量 ({ResearchScope.NeutralText(normalizedEnv)})";
            return machineValue;
        }

        var localProtected = LoadApiKey(normalizedEnv, storeDirectoryOverride);
        if (!string.IsNullOrWhiteSpace(localProtected))
        {
            source = "本机 DPAPI 加密存储";
            return localProtected;
        }

        source = "未配置";
        return string.Empty;
    }

    public static void SaveApiKey(
        string apiKey,
        string? envName = "OPENAI_API_KEY",
        bool alsoPersistToUserEnvironment = false,
        string? storeDirectoryOverride = null)
    {
        var normalizedEnv = NormalizeEnvName(envName);
        var trimmed = apiKey?.Trim() ?? string.Empty;
        if (string.IsNullOrWhiteSpace(trimmed))
        {
            DeleteApiKey(normalizedEnv, alsoClearUserEnvironment: alsoPersistToUserEnvironment, storeDirectoryOverride);
            return;
        }

        var storeDir = string.IsNullOrWhiteSpace(storeDirectoryOverride)
            ? DefaultStoreDirectory
            : storeDirectoryOverride;
        Directory.CreateDirectory(storeDir);

        var plainBytes = Encoding.UTF8.GetBytes(trimmed);
        var protectedBytes = ProtectBytes(plainBytes);
        var filePath = GetSecretFilePath(normalizedEnv, storeDir);
        var tempPath = filePath + ".tmp";
        File.WriteAllBytes(tempPath, protectedBytes);
        File.Move(tempPath, filePath, overwrite: true);

        if (string.IsNullOrWhiteSpace(storeDirectoryOverride))
        {
            Environment.SetEnvironmentVariable(normalizedEnv, trimmed, EnvironmentVariableTarget.Process);
            if (alsoPersistToUserEnvironment)
            {
                try
                {
                    Environment.SetEnvironmentVariable(normalizedEnv, trimmed, EnvironmentVariableTarget.User);
                }
                catch
                {
                }
            }
        }
    }

    public static string LoadApiKey(string? envName = "OPENAI_API_KEY", string? storeDirectoryOverride = null)
    {
        try
        {
            var normalizedEnv = NormalizeEnvName(envName);
            var storeDir = string.IsNullOrWhiteSpace(storeDirectoryOverride)
                ? DefaultStoreDirectory
                : storeDirectoryOverride;
            var filePath = GetSecretFilePath(normalizedEnv, storeDir);
            if (!File.Exists(filePath) && string.IsNullOrWhiteSpace(storeDirectoryOverride) &&
                !File.Exists(filePath + ".disabled"))
                filePath = GetSecretFilePath(normalizedEnv, LegacyStoreDirectory);
            if (!File.Exists(filePath)) return string.Empty;

            var encrypted = File.ReadAllBytes(filePath);
            if (encrypted.Length == 0)
            {
                return string.Empty;
            }

            var decrypted = UnprotectBytes(encrypted);
            return Encoding.UTF8.GetString(decrypted).Trim();
        }
        catch
        {
            return string.Empty;
        }
    }

    public static void DeleteApiKey(
        string? envName = "OPENAI_API_KEY",
        bool alsoClearUserEnvironment = false,
        string? storeDirectoryOverride = null)
    {
        var normalizedEnv = NormalizeEnvName(envName);
        var storeDir = string.IsNullOrWhiteSpace(storeDirectoryOverride)
            ? DefaultStoreDirectory
            : storeDirectoryOverride;
        var filePath = GetSecretFilePath(normalizedEnv, storeDir);
        try
        {
            if (string.IsNullOrWhiteSpace(storeDirectoryOverride) &&
                File.Exists(GetSecretFilePath(normalizedEnv, LegacyStoreDirectory)))
            {
                Directory.CreateDirectory(storeDir);
                File.WriteAllBytes(filePath + ".disabled", []);
            }
            if (File.Exists(filePath)) File.Delete(filePath);
        }
        catch
        {
        }

        if (string.IsNullOrWhiteSpace(storeDirectoryOverride))
        {
            Environment.SetEnvironmentVariable(normalizedEnv, null, EnvironmentVariableTarget.Process);
            if (alsoClearUserEnvironment)
            {
                try
                {
                    Environment.SetEnvironmentVariable(normalizedEnv, null, EnvironmentVariableTarget.User);
                }
                catch
                {
                }
            }
        }
    }

    public static string GetMaskedPreview(string? apiKey)
    {
        if (string.IsNullOrWhiteSpace(apiKey))
        {
            return "未配置";
        }

        var trimmed = apiKey.Trim();
        if (trimmed.Length <= 8)
        {
            return "****" + trimmed[^Math.Min(2, trimmed.Length)..];
        }

        return $"{trimmed[..4]}****...{trimmed[^4..]}";
    }

    private static string NormalizeEnvName(string? envName) =>
        string.IsNullOrWhiteSpace(envName) ? "OPENAI_API_KEY" : envName.Trim();

    private static string GetSecretFilePath(string envName, string storeDir)
    {
        var safeEnv = string.Concat(envName.Select(ch => char.IsLetterOrDigit(ch) || ch == '_' ? ch : '_'));
        return Path.Combine(storeDir, $"llm_key_{safeEnv}.dpapi");
    }

    private static string? TryReadEnvironmentVariable(string envName, EnvironmentVariableTarget target)
    {
        try
        {
            return Environment.GetEnvironmentVariable(envName, target)?.Trim();
        }
        catch
        {
            return null;
        }
    }

    private static byte[] ProtectBytes(byte[] plainBytes)
    {
        var inputBlob = default(DataBlob);
        var entropyBlob = default(DataBlob);
        var outputBlob = default(DataBlob);
        try
        {
            inputBlob = CreateBlob(plainBytes);
            entropyBlob = CreateBlob(EntropyBytes);
            if (!CryptProtectData(
                    ref inputBlob,
                    "Bridge Design LLM API Key",
                    ref entropyBlob,
                    IntPtr.Zero,
                    IntPtr.Zero,
                    CryptProtectUiForbidden,
                    out outputBlob))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows DPAPI 加密 API Key 失败。");
            }

            var result = new byte[outputBlob.cbData];
            Marshal.Copy(outputBlob.pbData, result, 0, outputBlob.cbData);
            return result;
        }
        finally
        {
            FreeInputBlob(ref inputBlob);
            FreeInputBlob(ref entropyBlob);
            if (outputBlob.pbData != IntPtr.Zero)
            {
                LocalFree(outputBlob.pbData);
            }
        }
    }

    private static byte[] UnprotectBytes(byte[] encryptedBytes)
    {
        var inputBlob = default(DataBlob);
        var entropyBlob = default(DataBlob);
        var outputBlob = default(DataBlob);
        try
        {
            inputBlob = CreateBlob(encryptedBytes);
            entropyBlob = CreateBlob(EntropyBytes);
            if (!CryptUnprotectData(
                    ref inputBlob,
                    IntPtr.Zero,
                    ref entropyBlob,
                    IntPtr.Zero,
                    IntPtr.Zero,
                    CryptProtectUiForbidden,
                    out outputBlob))
            {
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Windows DPAPI 解密 API Key 失败。");
            }

            var result = new byte[outputBlob.cbData];
            Marshal.Copy(outputBlob.pbData, result, 0, outputBlob.cbData);
            return result;
        }
        finally
        {
            FreeInputBlob(ref inputBlob);
            FreeInputBlob(ref entropyBlob);
            if (outputBlob.pbData != IntPtr.Zero)
            {
                LocalFree(outputBlob.pbData);
            }
        }
    }

    private static DataBlob CreateBlob(byte[] data)
    {
        var ptr = Marshal.AllocHGlobal(data.Length);
        Marshal.Copy(data, 0, ptr, data.Length);
        return new DataBlob { cbData = data.Length, pbData = ptr };
    }

    private static void FreeInputBlob(ref DataBlob blob)
    {
        if (blob.pbData != IntPtr.Zero)
        {
            Marshal.FreeHGlobal(blob.pbData);
            blob.pbData = IntPtr.Zero;
            blob.cbData = 0;
        }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct DataBlob
    {
        public int cbData;
        public IntPtr pbData;
    }

    [DllImport("crypt32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CryptProtectData(
        ref DataBlob pDataIn,
        string? szDataDescr,
        ref DataBlob pOptionalEntropy,
        IntPtr pvReserved,
        IntPtr pPromptStruct,
        int dwFlags,
        out DataBlob pDataOut);

    [DllImport("crypt32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    private static extern bool CryptUnprotectData(
        ref DataBlob pDataIn,
        IntPtr ppszDataDescr,
        ref DataBlob pOptionalEntropy,
        IntPtr pvReserved,
        IntPtr pPromptStruct,
        int dwFlags,
        out DataBlob pDataOut);

    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern IntPtr LocalFree(IntPtr hMem);
}
