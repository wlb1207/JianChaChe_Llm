using System.IO;

namespace LlmWpfPrototype.Services;

public static class AppPaths
{
    public static string BaseDirectory => AppContext.BaseDirectory;

    public static string ProjectRoot => _projectRoot.Value;

    // Resolve by repository markers. Checkout names (including Unicode) are not a contract.
    public static string? RepositoryRoot
    {
        get
        {
            foreach (var start in new[] { BaseDirectory, Directory.GetCurrentDirectory() })
                for (var dir = new DirectoryInfo(start); dir is not null; dir = dir.Parent)
                    if (File.Exists(Path.Combine(dir.FullName, "LlmWpfPrototype", "LlmWpfPrototype.csproj")) &&
                        Directory.Exists(Path.Combine(dir.FullName, "IntelligentDesignEngine")))
                        return dir.FullName;
            return null;
        }
    }

    public static string UserDataRoot => Environment.GetEnvironmentVariable("JC_USER_DATA_ROOT") is { Length: > 0 } root
        ? RequireWorkPath(root)
        : IsWorkPath(ProjectRoot) ? ProjectRoot : WorkspaceRoot;

    public static string WorkspaceRoot => Directory.Exists(@"E:\")
        ? @"E:\SolidWorks_CAD_Workspace"
        : RequireWorkPath(Path.Combine(RepositoryRoot ?? BaseDirectory, "Workspace"));

    public static string UserWorkspace => Environment.GetEnvironmentVariable("JC_USER_DATA_ROOT") is { Length: > 0 } root
        ? RequireWorkPath(root)
        : Path.Combine(WorkspaceRoot, "users", Environment.UserName);

    public static string TempDirectory => EnsureDirectory(Path.Combine(UserWorkspace, "temp"));

    /// <summary>Set only this process and its children. Leave the system/user environment alone.</summary>
    public static void InitializeProcessStorage(bool testHost = false)
    {
        if (testHost && string.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("JC_USER_DATA_ROOT")))
            Environment.SetEnvironmentVariable("JC_USER_DATA_ROOT", RequireWorkPath(
                Path.Combine(BaseDirectory, "verification", Guid.NewGuid().ToString("N"))));
        var temp = TempDirectory;
        foreach (var key in new[] { "TEMP", "TMP", "TMPDIR" })
            Environment.SetEnvironmentVariable(key, temp);
    }

    public static bool IsWorkPath(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path) ||
            path.Length < 4 || path[1] != ':' || path.AsSpan(2).Contains(':') ||
            path.IndexOfAny(Path.GetInvalidPathChars()) >= 0) return false;
        // Reject ADS, device paths and trailing-dot/space aliases before normalisation.
        foreach (var part in path[3..].Split(['\\', '/'], StringSplitOptions.RemoveEmptyEntries))
            if (part.EndsWith(' ') || part.EndsWith('.') || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0)
                return false;
        var full = Path.GetFullPath(path);
        if (Path.GetPathRoot(full) == full) return false;
        if (!full.StartsWith(@"E:\", StringComparison.OrdinalIgnoreCase) &&
            (Directory.Exists(@"E:\") || full.StartsWith(Path.GetPathRoot(Environment.SystemDirectory)!, StringComparison.OrdinalIgnoreCase) ||
             !full.StartsWith(Path.TrimEndingDirectorySeparator(RepositoryRoot ?? BaseDirectory) + Path.DirectorySeparatorChar,
                 StringComparison.OrdinalIgnoreCase))) return false;
        // A junction on E: may point to the system disk, a disconnected archive or the master model.
        for (var dir = new DirectoryInfo(full); dir is not null; dir = dir.Parent)
            if (dir.Name.Equals("初始模型", StringComparison.OrdinalIgnoreCase) ||
                dir.Name.Equals(".git", StringComparison.OrdinalIgnoreCase) ||
                dir.LinkTarget is not null) return false;
        return true;
    }

    public static string RequireWorkPath(string path) => IsWorkPath(path)
        ? Path.GetFullPath(path)
        : throw new InvalidOperationException("工作目录须位于 E 盘，且不能指向初始模型或目录链接。");

    public static string LogsDirectory => EnsureDirectory(Path.Combine(UserDataRoot, "logs"));

    public static string ReportsDirectory => EnsureDirectory(Path.Combine(UserDataRoot, "reports"));

    public static string DataDirectory => EnsureDirectory(Path.Combine(UserDataRoot, "data"));

    public static string AttachmentsDirectory => EnsureDirectory(Path.Combine(DataDirectory, "attachments"));

    public static string UserConfigDirectory => EnsureDirectory(Path.Combine(UserDataRoot, "Config"));

    public static string BundledConfigDirectory => Path.Combine(BaseDirectory, "Config");

    private static readonly Lazy<string> _projectRoot = new(ResolveProjectRoot);

    public static string GetBundledConfigPath(string fileName)
    {
        return Path.Combine(BundledConfigDirectory, fileName);
    }

    public static string GetUserConfigPath(string fileName)
    {
        return Path.Combine(UserConfigDirectory, fileName);
    }

    public static string EnsureSeededUserConfig(string fileName)
    {
        var userConfigPath = GetUserConfigPath(fileName);
        if (File.Exists(userConfigPath))
        {
            return userConfigPath;
        }

        var bundledConfigPath = GetBundledConfigPath(fileName);
        if (File.Exists(bundledConfigPath))
        {
            Directory.CreateDirectory(Path.GetDirectoryName(userConfigPath)!);
            File.Copy(bundledConfigPath, userConfigPath, overwrite: false);
            return userConfigPath;
        }

        return userConfigPath;
    }

    private static string EnsureDirectory(string directoryPath)
    {
        var path = RequireWorkPath(directoryPath);
        Directory.CreateDirectory(path);
        return path;
    }

    private static string ResolveProjectRoot()
    {
        var current = new DirectoryInfo(BaseDirectory);
        while (current is not null)
        {
            var projectFilePath = Path.Combine(current.FullName, "LlmWpfPrototype.csproj");
            if (File.Exists(projectFilePath))
            {
                return current.FullName;
            }

            current = current.Parent;
        }

        return BaseDirectory;
    }
}
