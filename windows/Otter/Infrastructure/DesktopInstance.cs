using System.IO;
using System.IO.Pipes;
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

    internal void Listen(Action<string> command) => _listener = ListenAsync(command);

    private async Task ListenAsync(Action<string> command)
    {
        while (!_stop.IsCancellationRequested)
        {
            try
            {
                await using var pipe = new NamedPipeServerStream(PipeName, PipeDirection.In, 1,
                    PipeTransmissionMode.Byte, PipeOptions.Asynchronous | PipeOptions.CurrentUserOnly);
                await pipe.WaitForConnectionAsync(_stop.Token).ConfigureAwait(false);
                using var reader = new StreamReader(pipe, Encoding.UTF8, false, 256, leaveOpen: true);
                using var deadline = CancellationTokenSource.CreateLinkedTokenSource(_stop.Token);
                deadline.CancelAfter(TimeSpan.FromSeconds(5));
                var line = await reader.ReadLineAsync(deadline.Token).ConfigureAwait(false);
                if (line == "open") command(line);
            }
            catch (OperationCanceledException) { if (_stop.IsCancellationRequested) break; }
            catch (IOException) { }
            catch (ObjectDisposedException) { break; }
        }
    }

    internal static async Task SendAsync(string command)
    {
        await using var pipe = new NamedPipeClientStream(".", PipeName, PipeDirection.Out, PipeOptions.Asynchronous);
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        await pipe.ConnectAsync(deadline.Token);
        await using var writer = new StreamWriter(pipe, new UTF8Encoding(false), 256, leaveOpen: true);
        await writer.WriteLineAsync(command);
        await writer.FlushAsync(deadline.Token);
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
