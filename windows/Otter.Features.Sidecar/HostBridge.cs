using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;

namespace Otter.Features.Sidecar;

internal sealed class HostBridge : IAsyncDisposable
{
    private readonly SemaphoreSlim _gate = new(1, 1);
    private Process? _process;
    private bool _disposed;
    internal event Action<HostEvent>? Changed;
    internal DiagnosticsLog Log { get; } = new();
    private void Error(string detail) => Publish(new HostEvent("error", Strings.Get("Str.CheckConnection"), detail, Active: false));

    private void Publish(HostEvent value)
    {
        Log.Add($"{value.State}: {value.Title} | {value.Detail}");
        Changed?.Invoke(value);
    }

    internal async Task SendAsync(string action, SidecarOptions? options = null)
    {
        await _gate.WaitAsync();
        try
        {
            if (_disposed)
                return;
            if (_process == null || _process.HasExited)
            {
                if (action == "pause")
                    return;
                await LaunchAsync();
            }
            await _process!.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new
            {
                action,
                options
            }));
            await _process.StandardInput.FlushAsync();
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or Win32Exception or TimeoutException)
        {
            Error(Strings.Format("Str.RuntimeError", error.Message));
        }
        finally
        {
            _gate.Release();
        }
    }

    private async Task LaunchAsync()
    {
        var runtime = Path.Combine(AppContext.BaseDirectory, "SidecarRuntime", "sidecar_launcher.py");
        if (!File.Exists(runtime))
            throw new IOException(Strings.Get("Str.RuntimeMissing"));
        var configured = Environment.GetEnvironmentVariable("OTTER_PYTHON");
        var candidates = string.IsNullOrWhiteSpace(configured) ? new[] { "py", "python", "python3" } : new[] { configured };
        foreach (var executable in candidates)
        {
            var prefix = executable == "py" ? new[] { "-3" } : Array.Empty<string>();
            var probeInfo = Info(executable, prefix.Concat(new[] { "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" }));
            try
            {
                using var probe = Process.Start(probeInfo)!;
                try
                {
                    await probe.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5));
                }
                catch (TimeoutException)
                {
                    probe.Kill(true);
                    continue;
                }
                if (probe.ExitCode != 0)
                    continue;
                var info = Info(executable, prefix.Concat(new[] { "-u", runtime }));
                info.Environment["PYTHONUTF8"] = "1";
                info.Environment["PYTHONIOENCODING"] = "utf-8";
                // The Python host picks its message catalog from this (otter_sidecar/i18n.py).
                info.Environment["OTTER_LANG"] = Strings.Language;
                var process = Process.Start(info)!;
                _process?.Dispose();
                _process = process;
                _ = ReadEventsAsync(process);
                // Drain stderr independently so diagnostics cannot block video.
                _ = DrainDiagnosticsAsync(process);
                return;
            }
            catch (Win32Exception) { }
        }
        throw new IOException(Strings.Get("Str.PythonRequired"));
    }

    private static ProcessStartInfo Info(string file, IEnumerable<string> arguments)
    {
        var info = new ProcessStartInfo(file)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var argument in arguments)
            info.ArgumentList.Add(argument);
        return info;
    }

    private async Task ReadEventsAsync(Process process)
    {
        try
        {
            while (await process.StandardOutput.ReadLineAsync() is { } line)
            {
                if (line.Length > 16384)
                    continue;
                try
                {
                    var value = JsonSerializer.Deserialize<HostEvent>(line);
                    if (!_disposed && ReferenceEquals(_process, process) && value != null)
                        Publish(value);
                }
                catch (JsonException) { }
            }
            if (!_disposed && ReferenceEquals(_process, process))
                Error(Strings.Get("Str.HostExited"));
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException)
        {
            if (!_disposed)
                Error(Strings.Get("Str.HostClosed"));
        }
    }

    private async Task DrainDiagnosticsAsync(Process process)
    {
        try
        {
            while (await process.StandardError.ReadLineAsync() is { } line)
                Log.Add($"python: {line}");
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException) { }
    }

    public async ValueTask DisposeAsync()
    {
        await _gate.WaitAsync();
        try
        {
            if (_disposed)
                return;
            _disposed = true;
            if (_process is { HasExited: false } process)
            {
                try
                {
                    await process.StandardInput.WriteLineAsync("{\"action\":\"quit\"}");
                    process.StandardInput.Close();
                    await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(10));
                }
                catch (Exception error) when (error is IOException or TimeoutException or InvalidOperationException)
                {
                    if (!process.HasExited)
                        process.Kill(true);
                }
            }
            _process?.Dispose();
            _process = null;
        }
        finally
        {
            _gate.Release();
        }
    }
}
