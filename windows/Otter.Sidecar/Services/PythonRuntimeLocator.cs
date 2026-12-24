using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text;
using Otter.Sidecar.Localization;

namespace Otter.Sidecar.Services;

/// <summary>Uses the tools the installer put in Runtime, or else a Python 3.10+ on this PC, and prepares a configured ProcessStartInfo for sidecar_launcher.py.</summary>
internal static class PythonRuntimeLocator
{
    private const string VersionProbe = "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)";

    internal static Task<ProcessStartInfo> CreateLauncherStartInfoAsync() =>
        CreateLauncherStartInfoAsync(AppContext.BaseDirectory);

    internal static async Task<ProcessStartInfo> CreateLauncherStartInfoAsync(string root)
    {
        var runtime = Path.Combine(root, "SidecarRuntime", "sidecar_launcher.py");
        if (!File.Exists(runtime))
            throw new IOException(Strings.Get("Str.RuntimeMissing"));

        var configured = Environment.GetEnvironmentVariable("OTTER_PYTHON");
        var bundled = BundledTool(root, "python");
        var candidates = !string.IsNullOrWhiteSpace(configured) ? new[] { configured }
            : bundled != null ? new[] { bundled }
            : new[] { "py", "python", "python3" };

        foreach (var executable in candidates)
        {
            var prefix = executable == "py" ? new[] { "-3" } : Array.Empty<string>();
            // The installed Python is a known version, and its first start can be slow while Windows scans it.
            if (executable != bundled && !await SupportsRequiredVersionAsync(executable, prefix).ConfigureAwait(false))
                continue;

            var info = CreateProcessInfo(executable, prefix.Concat(new[] { "-X", "utf8", "-u", runtime }));
            info.Environment["PYTHONUTF8"] = "1";
            info.Environment["PYTHONIOENCODING"] = "utf-8";
            info.Environment["OTTER_WIFI_HELPER"] = Environment.ProcessPath;
            info.Environment["OTTER_LANG"] = Strings.CurrentLanguage;
            foreach (var tool in new[] { "adb", "ffmpeg" })
            {
                var variable = "OTTER_" + tool.ToUpperInvariant();
                if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable(variable)) && BundledTool(root, tool) is { } path)
                    info.Environment[variable] = path;
            }
            return info;
        }

        throw new IOException(Strings.Get("Str.PythonRequired"));
    }

    /// <summary>Null in a build without the installer's tools, such as one made from source.</summary>
    private static string? BundledTool(string root, string name)
    {
        var path = Path.Combine(root, "Runtime", name, name + ".exe");
        return File.Exists(path) ? path : null;
    }

    private static async Task<bool> SupportsRequiredVersionAsync(string executable, string[] prefix)
    {
        var probeInfo = CreateProcessInfo(executable, prefix.Concat(new[] { "-c", VersionProbe }));
        try
        {
            using var probe = Process.Start(probeInfo)!;
            try
            {
                await probe.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5)).ConfigureAwait(false);
            }
            catch (TimeoutException)
            {
                HostBridge.Kill(probe);
                return false;
            }
            return probe.ExitCode == 0;
        }
        catch (Win32Exception)
        {
            return false;
        }
    }

    private static ProcessStartInfo CreateProcessInfo(string file, IEnumerable<string> arguments)
    {
        var info = new ProcessStartInfo(file)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            // Without this the pipe uses the console code page, cp949 on a Korean Windows. No BOM: it would spoil the first command.
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        foreach (var argument in arguments)
            info.ArgumentList.Add(argument);
        return info;
    }
}
