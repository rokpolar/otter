using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;

namespace Otter.Sidecar.Services;

/// <summary>Bounded in-memory ring buffer of recent host events and Python stderr lines.</summary>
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
            .AppendLine($"Language: {Strings.CurrentLanguage}")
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
