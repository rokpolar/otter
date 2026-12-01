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
    private void Error(string detail) => Changed?.Invoke(new HostEvent("error", "연결을 확인하세요", detail, Active: false));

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
            Error("사이드카 실행 환경을 확인하세요. " + error.Message);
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
            throw new IOException("SidecarRuntime 파일이 없습니다. 앱을 다시 설치하세요.");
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
        throw new IOException("Python 3.10 이상이 필요해요. 설치 후 앱을 다시 시작하세요. OTTER_PYTHON으로 실행 파일을 지정할 수도 있어요.");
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
                        Changed?.Invoke(value);
                }
                catch (JsonException) { }
            }
            if (!_disposed && ReferenceEquals(_process, process))
                Error("사이드카 호스트가 종료됐어요. 설치 안내를 확인하고 다시 시작하세요.");
        }
        catch (Exception error) when (error is IOException or ObjectDisposedException or InvalidOperationException)
        {
            if (!_disposed)
                Error("호스트 연결이 종료됐어요.");
        }
    }

    private static async Task DrainDiagnosticsAsync(Process process)
    {
        try
        {
            while (await process.StandardError.ReadLineAsync() != null)
            {
            }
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
