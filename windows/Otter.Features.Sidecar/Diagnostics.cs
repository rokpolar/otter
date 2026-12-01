using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;

namespace Otter.Features.Sidecar;

/// The last host events and Python stderr lines, in memory only. The user copies them from the
/// Sidecar page; nothing is sent anywhere.
internal sealed class DiagnosticsLog
{
    private const int Capacity = 200;
    private readonly Queue<string> _lines = new();

    internal void Add(string line)
    {
        lock (_lines)
        {
            if (_lines.Count == Capacity)
                _lines.Dequeue();
            _lines.Enqueue($"{DateTime.Now:HH:mm:ss.fff} {line}");
        }
    }

    internal IReadOnlyList<string> Lines()
    {
        lock (_lines)
            return _lines.ToArray();
    }
}

internal static class DiagnosticsReport
{
    internal static string Build(SidecarOptions options, IReadOnlyList<string> events)
    {
        var app = Assembly.GetEntryAssembly()?.GetName().Version?.ToString() ?? "unknown";
        var text = new StringBuilder()
            .AppendLine("Otter host diagnostics")
            .AppendLine($"App: {app}")
            .AppendLine($"OS: {RuntimeInformation.OSDescription} ({RuntimeInformation.OSArchitecture})")
            .AppendLine($"Runtime: {RuntimeInformation.FrameworkDescription}")
            .AppendLine($"Language: {Strings.Language}")
            .AppendLine($"Settings: {JsonSerializer.Serialize(options)}")
            .AppendLine()
            .AppendLine($"Recent events ({events.Count}):");
        if (events.Count == 0)
            text.AppendLine("none");
        foreach (var line in events)
            text.AppendLine(line);
        return text.ToString();
    }
}
