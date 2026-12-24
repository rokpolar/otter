using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Text.Json;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;

namespace Otter.Sidecar.Services;

/// <summary>The Python host as HostSession sees it. The tests put a stand-in here.</summary>
internal interface IHostBridge : IAsyncDisposable
{
    event Action<HostEvent>? Changed;
    DiagnosticsLog Log { get; }
    Task<bool> StartAsync(SidecarOptions options);
    Task<bool> PauseAsync();
    Task StopAsync();
    /// <summary>False when the command didn't reach the host.</summary>
    Task<bool> WifiAsync(string action, object? value = null);
}

/// <summary>Manages the NDJSON child Python host process and streams status events back to the UI.</summary>
internal sealed class HostBridge(Func<Task<ProcessStartInfo>>? launcher = null) : IHostBridge
{
    private readonly Func<Task<ProcessStartInfo>> _launcher = launcher ?? PythonRuntimeLocator.CreateLauncherStartInfoAsync;
    private readonly SemaphoreSlim _gate = new(1, 1);
    private Process? _process;
    private bool _disposed;

    public event Action<HostEvent>? Changed;
    public DiagnosticsLog Log { get; } = new();

    /// <summary>Longer than the 15 seconds the Python host may take to put the display layout back.</summary>
    internal TimeSpan StopTimeout { get; init; } = TimeSpan.FromSeconds(20);

    public Task<bool> StartAsync(SidecarOptions options) => SendCommandAsync("start", options);

    public Task<bool> PauseAsync() => SendCommandAsync("pause", null);

    /// <summary>Ends the host process without reporting it as an error; the next command launches a new one.</summary>
    public async Task StopAsync()
    {
        await _gate.WaitAsync().ConfigureAwait(false);
        try
        {
            await StopProcessAsync().ConfigureAwait(false);
        }
        finally
        {
            _gate.Release();
        }
    }

    private void PublishError(string detail, bool ended = false) =>
        Publish(new HostEvent("error", Strings.Get("Str.CheckConnection"), detail, Active: false) { ProcessEnded = ended });

    private void Publish(HostEvent value)
    {
        if (value.Wifi is null)
            Log.Add($"{value.State}: {value.Title} | {value.Detail} {value.Rtt} {value.Report}");
        Changed?.Invoke(value);
    }

    public Task<bool> WifiAsync(string action, object? value = null) => SendCommandAsync(action, null, value);

    private static readonly JsonSerializerOptions Wire = new() { PropertyNameCaseInsensitive = true };

    private async Task<bool> SendCommandAsync(string action, SidecarOptions? options, object? value = null)
    {
        await _gate.WaitAsync().ConfigureAwait(false);
        try
        {
            if (_disposed)
                return false;
            if (_process == null || _process.HasExited)
            {
                if (action == "pause")
                    return true;
                await LaunchProcessAsync().ConfigureAwait(false);
            }
            await _process!.StandardInput.WriteLineAsync(JsonSerializer.Serialize(new
            {
                action,
                value,
                options,
            })).ConfigureAwait(false);
            await _process.StandardInput.FlushAsync().ConfigureAwait(false);
            return true;
        }
        catch (Exception error) when (error is IOException or InvalidOperationException or Win32Exception or TimeoutException)
        {
            // Without a process nothing it was told before still holds, such as Wi-Fi sharing.
            PublishError(Strings.Format("Str.RuntimeError", error.Message), _process is not { HasExited: false });
            return false;
        }
        finally
        {
            _gate.Release();
        }
    }

    private async Task LaunchProcessAsync()
    {
        var startInfo = await _launcher().ConfigureAwait(false);
        var process = Process.Start(startInfo)!;
        _process?.Dispose();
        _process = process;
        _ = ReadEventsAsync(process);
        // Drain stderr independently so diagnostics cannot block video.
        _ = DrainDiagnosticsAsync(process);
    }

    internal async Task ReadEventsAsync(Process process)
    {
        try
        {
            while (await process.StandardOutput.ReadLineAsync().ConfigureAwait(false) is { } line)
            {
                if (line.Length > 65536)
                    continue;
                try
                {
                    var value = JsonSerializer.Deserialize<HostEvent>(line, Wire);
                    if (!_disposed && ReferenceEquals(_process, process) && value != null)
                        Publish(value);
                }
                catch (JsonException) { }
            }
            if (!_disposed && ReferenceEquals(_process, process))
                PublishError(Strings.Get("Str.HostExited"), true);
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException)
        {
            if (!_disposed && ReferenceEquals(_process, process))
                PublishError(Strings.Get("Str.HostClosed"), true);
        }
    }

    private async Task DrainDiagnosticsAsync(Process process)
    {
        try
        {
            while (await process.StandardError.ReadLineAsync().ConfigureAwait(false) is { } line)
                if (!line.Contains("pin_code") && !line.Contains("otter-pair:") && !line.Contains("secret", StringComparison.OrdinalIgnoreCase)
                    && !line.Contains("token", StringComparison.OrdinalIgnoreCase))
                    Log.Add($"python: {line}");
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException) { }
    }

    public async ValueTask DisposeAsync()
    {
        await _gate.WaitAsync().ConfigureAwait(false);
        try
        {
            if (_disposed)
                return;
            _disposed = true;
            await StopProcessAsync().ConfigureAwait(false);
        }
        finally
        {
            _gate.Release();
        }
    }

    private async Task StopProcessAsync()
    {
        // Detached first, so the reader ignores the old process's last events and its end.
        var process = _process;
        _process = null;
        if (process == null)
            return;
        if (!process.HasExited)
        {
            try
            {
                await process.StandardInput.WriteLineAsync("{\"action\":\"quit\"}").ConfigureAwait(false);
                process.StandardInput.Close();
                await process.WaitForExitAsync().WaitAsync(StopTimeout).ConfigureAwait(false);
            }
            catch (Exception error) when (error is IOException or TimeoutException or InvalidOperationException)
            {
                Kill(process);
            }
        }
        process.Dispose();
    }

    /// <summary>Ends a process and what it started. One that is already ending, or that Windows won't let go of,
    /// must not keep the app from closing.</summary>
    internal static void Kill(Process process)
    {
        try
        {
            if (!process.HasExited)
                process.Kill(true);
        }
        catch (Exception error) when (error is Win32Exception or AggregateException or InvalidOperationException) { }
    }
}
