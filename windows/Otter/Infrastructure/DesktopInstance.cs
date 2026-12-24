using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;

namespace Otter.Infrastructure;

/// <summary>Ensures single-instance desktop app execution and forwards open requests via named pipe.</summary>
internal sealed class DesktopInstance : IDisposable
{
    private static readonly string PipeName = "Otter.Desktop." + Convert.ToHexString(
        SHA256.HashData(Encoding.UTF8.GetBytes(Environment.UserDomainName + "\\" + Environment.UserName)))[..16];
    private readonly Mutex _mutex = new(false, "Local\\" + PipeName);
    private readonly CancellationTokenSource _stop = new();
    private bool _owns;
    private Task? _listener;

    internal bool Acquire()
    {
        try { _owns = _mutex.WaitOne(0); }
        catch (AbandonedMutexException) { _owns = true; }
        return _owns;
    }

    internal void Listen(Func<Task<bool>> open) => _listener = ListenAsync(open);

    private async Task ListenAsync(Func<Task<bool>> open)
    {
        while (!_stop.IsCancellationRequested)
        {
            try
            {
                await using var pipe = new NamedPipeServerStream(PipeName, PipeDirection.InOut, 1,
                    PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await pipe.WaitForConnectionAsync(_stop.Token).ConfigureAwait(false);
                using var reader = new StreamReader(pipe, Encoding.UTF8, false, 256, leaveOpen: true);
                using var deadline = CancellationTokenSource.CreateLinkedTokenSource(_stop.Token);
                deadline.CancelAfter(TimeSpan.FromSeconds(5));
                var line = await reader.ReadLineAsync(deadline.Token).ConfigureAwait(false);
                if (line == "open" && await open().ConfigureAwait(false))
                    await pipe.WriteAsync(new byte[] { 1 }, deadline.Token).ConfigureAwait(false);
            }
            catch (OperationCanceledException) { if (_stop.IsCancellationRequested) break; }
            catch (IOException) { await Task.Delay(200, _stop.Token).ConfigureAwait(false); }
            catch (ObjectDisposedException) { break; }
        }
    }

    [DllImport("kernel32.dll")]
    private static extern bool GetNamedPipeServerProcessId(Microsoft.Win32.SafeHandles.SafePipeHandle pipe, out uint processId);

    [DllImport("user32.dll")]
    private static extern bool AllowSetForegroundWindow(uint processId);

    internal static async Task<bool> RequestOpenAsync()
    {
        await using var pipe = new NamedPipeClientStream(".", PipeName, PipeDirection.InOut,
            PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        await pipe.ConnectAsync(deadline.Token);
        if (GetNamedPipeServerProcessId(pipe.SafePipeHandle, out var pid))
            AllowSetForegroundWindow(pid);
        await using var writer = new StreamWriter(pipe, new UTF8Encoding(false), 256, leaveOpen: true);
        await writer.WriteLineAsync("open");
        await writer.FlushAsync(deadline.Token);
        var reply = new byte[1];
        return await pipe.ReadAsync(reply, deadline.Token) == 1 && reply[0] == 1;
    }

    public void Dispose()
    {
        _stop.Cancel();
        if (_owns) { _mutex.ReleaseMutex(); _owns = false; }
        _mutex.Dispose();
        if (_listener == null) _stop.Dispose();
        else _ = _listener.ContinueWith(_ => _stop.Dispose(), TaskScheduler.Default);
    }
}
