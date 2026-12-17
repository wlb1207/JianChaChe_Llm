using System.IO;
using System.Security.Cryptography;
using LlmWpfPrototype.Models;

namespace LlmWpfPrototype.Services.Simulation;

/// <summary>Exact PNG order emitted by the shared LC2_GALLERY_V2 block. Archive without image resampling.</summary>
internal static class Lc2ContourSet
{
    public const string Version = "LC2_GALLERY_V2";
    public static readonly string[] Names =
    [
        "ansys_01_lc2_disp.png", "ansys_02_lc2_stress.png", "ansys_lc2_truss_disp.png",
        "ansys_lc2_combined_stress.png", "ansys_lc2_deck_disp.png", "ansys_lc2_deck_top.png",
        "ansys_lc2_deck_bottom.png"
    ];

    public static bool IsCurrent(string? dir)
    {
        if (string.IsNullOrWhiteSpace(dir)) return false;
        var marker = Path.Combine(dir, "lc2_views.txt");
        return File.Exists(marker) && File.ReadAllText(marker).Trim() == Version;
    }

    public static string Original(string dir, int index) => Path.Combine(dir, $"truss_case{index:000}.png");

    public static bool Complete(string dir, int expectedCount) =>
        IsCurrent(dir) && Enumerable.Range(0, expectedCount).All(i => File.Exists(Original(dir, i))) &&
        !File.Exists(Original(dir, expectedCount));

    public static string[] Archive(string dir)
    {
        if (!IsCurrent(dir)) return [];
        try
        {
            var folder = Path.Combine(AppPaths.AttachmentsDirectory, "lc2_v2");
            Directory.CreateDirectory(folder);
            var hashes = new string[Names.Length];
            for (int i = 0; i < Names.Length; i++)
            {
                var data = File.ReadAllBytes(Original(dir, i));
                var hash = Convert.ToHexString(SHA256.HashData(data));
                var dest = Path.Combine(folder, hash + ".png");
                if (!File.Exists(dest))
                {
                    using var output = new FileStream(dest, FileMode.CreateNew, FileAccess.Write, FileShare.None);
                    output.Write(data);
                }
                hashes[i] = hash;
            }
            return hashes;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return []; }
    }

    public static string[]? Resolve(FiveDomainSimulationRecord? run)
    {
        if (run is not { Succeeded: true } || run.Lc2FigureHashes is not { Length: 7 } hashes) return null;
        try
        {
            var paths = new string[Names.Length];
            for (int i = 0; i < Names.Length; i++)
            {
                var hash = hashes[i];
                if (hash is not { Length: 64 } || !hash.All(Uri.IsHexDigit)) return null;
                var path = Path.Combine(AppPaths.AttachmentsDirectory, "lc2_v2", hash + ".png");
                if (!File.Exists(path)) path = Original(run.CaseDirectory, i);
                if (!Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(path))).Equals(hash, StringComparison.Ordinal)) return null;
                paths[i] = path;
            }
            return paths;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException) { return null; }
    }
}
