using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows.Automation;
using Clipboard = System.Windows.Clipboard;

/// <summary>Pairs, streams, pauses, reconnects and removes a tablet through the window's own controls.
/// scripts/bench/check_windows_host.py plays the tablet over real TLS on this PC's network address.
/// Otter.Packaged.Qa.exe BUILD OUTPUT wifi PYTHON SCRIPT</summary>
internal static partial class Program
{
    private static string Text(string id) => Find(id).Current.Name;

    private static bool Shown(string id)
    {
        try { return !Find(id).Current.IsOffscreen; }
        catch (InvalidOperationException) { return false; }
    }

    private static AutomationElement ByName(string name) => Windows()
        .Select(window => window.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.NameProperty, name)))
        .FirstOrDefault(element => element != null) ?? throw new InvalidOperationException("Nothing is named " + name);

    private static void Press(AutomationElement element) =>
        ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();

    private static int WifiPairing(string script, string? clipboard)
    {
        const string tabletName = "\uD55C\uAE00 \uD0DC\uBE14\uB9BF";
        var scratch = Directory.CreateTempSubdirectory("Otter-QA-");
        var pairing = Path.Combine(scratch.FullName, "tablet.bin");
        var address = "";
        Process? tablet = null;
        Task<string>? output = null;

        void StopTablet()
        {
            using var process = tablet;
            tablet = null;
            if (process is { HasExited: false })
            {
                process.Kill(true);
                process.WaitForExit(5000);
            }
        }

        Process Tablet(string code, double seconds)
        {
            var info = new ProcessStartInfo(Python)
            {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8,
            };
            foreach (var argument in new[] { script, "tablet", address, pairing, "--seconds", seconds.ToString() })
                info.ArgumentList.Add(argument);
            if (code.Length > 0)
            {
                info.ArgumentList.Add("--code");
                info.ArgumentList.Add(code);
            }
            StopTablet();
            tablet = Process.Start(info)!;
            output = tablet.StandardOutput.ReadToEndAsync();
            return tablet;
        }

        string Finished()
        {
            var reading = output ?? throw new InvalidOperationException("No tablet output");
            try
            {
                Task.WhenAll(reading, tablet!.WaitForExitAsync()).WaitAsync(TimeSpan.FromSeconds(20))
                    .GetAwaiter().GetResult();
            }
            catch (TimeoutException)
            {
                StopTablet();
                throw;
            }
            var said = reading.GetAwaiter().GetResult();
            Require(tablet.ExitCode == 0, "The stand-in tablet failed: " + said);
            return said;
        }

        try
        {
            Start();
            Test("code-and-qr", () =>
            {
                Choose("ModeMirror");
                // A physical USB tablet may already be streaming, hiding the pairing controls.
                Select("Method", 1);
                Wait(() => Shown("CreateCode"), shown => shown);
                Invoke("CreateCode");
                var code = Wait(() => Text("PairPin"), text => Regex.IsMatch(text, "^[0-9]{3} [0-9]{3}$"));
                address = Wait(() => Text("Addresses"), text => text.Contains('#')).Split('\n').First(line => line.Contains('#'))
                    .Split(": ")[1].Split("  ")[0];
                Require(Text("TimeLeft").Length > 0, "No time left");
                Screenshot("code");
                Invoke("CopyCode");
                var copied = Wait(Clipboard.GetText, text => text.StartsWith("otter-pair:"));
                File.WriteAllText(Path.Combine(scratch.FullName, "invitation.txt"), copied);
                Invoke("CancelCode");
                Wait(() => Shown("CreateCode"), shown => shown);
                Wait(Clipboard.ContainsText, any => !any);
            });
            Test("decline", () =>
            {
                Invoke("CreateCode");
                Tablet(Wait(() => Text("PairPin"), text => text.Length == 7), 1);
                Require(Wait(() => Text("StatusTitle"), text => text.Contains(tabletName)).Length > 0, "No question");
                Screenshot("question");
                Invoke("Decline");
                Require(Finished().Contains("rejected"), "The tablet wasn't told");
            });
            Test("allow-and-stream", () =>
            {
                Wait(() => Shown("CreateCode"), shown => shown);
                Invoke("CreateCode");
                Tablet(Wait(() => Text("PairPin"), text => text.Length == 7), 30);
                Wait(() => Text("StatusTitle"), text => text.Contains(tabletName));
                Invoke("Allow");
                Wait(() => Text("Facts"), text => text.StartsWith("Wi-Fi, ") && Regex.IsMatch(text, " (2[5-9]|3[0-5]) fps$"));
                Screenshot("live");
                Wait(() => ByName(tabletName + " \uC0AD\uC81C"), found => found.Current.IsEnabled);
                ScreenshotHandle(SettingsHandle(), "live-settings");
            });
            Test("pause-and-resume", () =>
            {
                Invoke("Pause");
                Require(Finished().Contains("dropped"), "Pausing kept the tablet");
                Wait(() => Shown("Resume"), shown => shown);
                Invoke("Resume");
                Wait(() => Shown("CreateCode"), shown => shown);
                Thread.Sleep(1500);
                Tablet("", 4);
                Wait(() => Text("Facts"), text => text.StartsWith("Wi-Fi, "));
                Require(Regex.IsMatch(Finished(), "session_ready\\s+frames [1-9][0-9]+ left"), "The saved tablet got no video");
            });
            Test("lost-tablet", () =>
            {
                Wait(() => Shown("CopyDiagnosticsButton"), shown => shown);
                Screenshot("lost");
                Require(!CopyReport().Contains("otter-pair:"), "A code is in the diagnostics");
            });
            Close();
            Start();
            Test("pairing-survives-a-restart-and-can-be-removed", () =>
            {
                // Wi-Fi is saved as the connection method. Its listener starts asynchronously.
                Wait(() => Text("Addresses"), text => text.Contains(address) && text.Contains('#'));
                var remove = Wait(() => ByName(tabletName + " \uC0AD\uC81C"), found => found.Current.IsEnabled);
                // Invoke waits for the dialog, so press it from another thread.
                var pressing = Task.Run(() => Press(remove));
                var ok = Wait(() => Windows().Select(window => window.FindFirst(TreeScope.Descendants, new AndCondition(
                    new PropertyCondition(AutomationElement.AutomationIdProperty, "1"),
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button)))).FirstOrDefault(found => found != null), found => found != null);
                Press(ok!);
                pressing.Wait(5000);
                Wait(() => { try { return ByName(tabletName + " \uC0AD\uC81C") == null; } catch (InvalidOperationException) { return true; } }, gone => gone);
                Tablet("", 1);
                Require(Finished().Contains("revoked"), "A removed tablet signed in");
            });
        }
        catch (Exception error)
        {
            Results.Add(new { name = "driver", passed = false, error = error.ToString() });
            Console.WriteLine(error);
        }
        finally
        {
            void Cleanup(string name, Action action)
            {
                try { action(); }
                catch (Exception error)
                {
                    Results.Add(new { name, passed = false, error = error.ToString() });
                    Console.Error.WriteLine($"{name}: {error.Message}");
                }
            }

            Cleanup("stop-tablet", StopTablet);
            Cleanup("delete-pairing-files", () => scratch.Delete(true));
            Cleanup("close-app", Close);
            if (clipboard != null)
                Cleanup("restore-clipboard", () => Clipboard.SetText(clipboard));
            Cleanup("save-results", () => File.WriteAllText(Path.Combine(Output, "results.json"),
                JsonSerializer.Serialize(Results, new JsonSerializerOptions { WriteIndented = true })));
        }
        return Results.Any(item => JsonSerializer.Serialize(item).Contains("\"passed\":false")) ? 1 : 0;
    }
}
