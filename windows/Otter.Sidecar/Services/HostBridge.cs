using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;

namespace Otter.Sidecar.Services;

/// <summary>Manages the NDJSON child Python host process and streams status events back to the UI.</summary>
internal sealed class HostBridge : IAsyncDisposable
{
    private readonly SemaphoreSlim _gate = new(1, 1);
    private Process? _process;
    private bool _disposed;

    internal event Action<HostEvent>? Changed;
    internal DiagnosticsLog Log { get; } = new();

    internal Task StartAsync(SidecarOptions options) => SendCommandAsync("start", options);

    internal Task PauseAsync() => SendCommandAsync("pause", null);

    private void PublishError(string detail) =>
        Publish(new HostEvent("error", Strings.Get("Str.CheckConnection"), detail, Active: false));

    private void Publish(HostEvent value)
    {
        Log.Add($"{value.State}: {value.Title} | {value.Detail}");
        Changed?.Invoke(value);
    }

    private async Task SendCommandAsync(string action, SidecarOptions? options)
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
                await LaunchProcessAsync();
            }
            await _process!.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new
            {
                action,
                options,
            }));
            await _process.StandardInput.FlushAsync();
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or Win32Exception or TimeoutException)
        {
            PublishError(Strings.Format("Str.RuntimeError", error.Message));
        }
        finally
        {
            _gate.Release();
        }
    }

    private async Task LaunchProcessAsync()
    {
        var startInfo = await PythonRuntimeLocator.CreateLauncherStartInfoAsync();
        var process = Process.Start(startInfo)!;
        _process?.Dispose();
        _process = process;
        _ = ReadEventsAsync(process);
        // Drain stderr independently so diagnostics cannot block video.
        _ = DrainDiagnosticsAsync(process);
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
                PublishError(Strings.Get("Str.HostExited"));
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException)
        {
            if (!_disposed)
                PublishError(Strings.Get("Str.HostClosed"));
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
