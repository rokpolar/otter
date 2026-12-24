using System.Diagnostics;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Globalization;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.Loader;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Windows.Automation;
using Clipboard = System.Windows.Clipboard;

internal static partial class Program
{
    private static string Root = "";
    private static string Output = "";
    private static string Language = "";
    private static string Python = "";
    private static readonly List<object> Results = new();
    private static Process? App;
    private static AutomationElement? Window;

    [DllImport("user32.dll")] private static extern bool PrintWindow(nint hwnd, nint dc, uint flags);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(nint hwnd, out RectangleEdges rect);
    [DllImport("user32.dll")] private static extern nint SendMessage(nint hwnd, uint message, nint w, nint l);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern nint FindWindow(string className, string? name);
    [StructLayout(LayoutKind.Sequential)] private struct RectangleEdges { public int Left, Top, Right, Bottom; }

    [STAThread]
    private static int Main(string[] args)
    {
        if (args[0] == "devices")
        {
            Console.WriteLine("List of devices attached");
            if (Environment.GetEnvironmentVariable("OTTER_QA_STUB_PORT") != null)
                Console.WriteLine("otter84QA device product:qa model:qa device:qa");
            return 0;
        }
        if (args[0] == "-s") return AdbFixture(args);
        if (args[0] == "--host-production-page") return HostProductionPage(args[1], args[2]);
        if (args[0] == "--wifi-vault") return ProductionVault(args[1]);
        // As OTTER_FFMPEG on a PC that does have a virtual display, this is asked to capture.
        if (args[0].StartsWith('-')) return 1;
        (Root, Output, Language, Python) = (args[0], Path.Combine(args[1], args[2]), args[2], args[3]);
        Directory.CreateDirectory(Output);
        var clipboard = Clipboard.ContainsText() ? Clipboard.GetText() : null;
        if (Language == "wifi") return WifiPairing(args[4], clipboard);
        // Exercise the real English executable on non-English desktops without changing Windows.
        var explicitEnglish = Language == "en" && CultureInfo.CurrentUICulture.TwoLetterISOLanguageName != "en";
        if (explicitEnglish && !File.Exists(SettingsFile))
        {
            Directory.CreateDirectory(SettingsDirectory);
            File.WriteAllText(SettingsFile, JsonSerializer.Serialize(new { language = "en" }));
        }
        try
        {
            Start();
            Test("packaged-window", () => Require(Window!.Current.Name == "Otter", "Window title differs"));
            Test("actual-clipboard-copy", () =>
            {
                var text = CopyReport();
                File.WriteAllText(Path.Combine(Output, "diagnostics-initial.txt"), text);
                Require(text.Contains("Language: " + Language), "Actual app UI language differs from requested language");
                Require(!text.Contains("otter-qa-private-sentinel"), "Unrelated clipboard or environment data leaked");
            });
            Test("screenshots", () =>
            {
                Screenshot("main");
                foreach (var percentage in new[] { 0.0, 50.0, 100.0 })
                {
                    Scroll(percentage);
                    Thread.Sleep(300);
                    ScreenshotHandle(SettingsHandle(), "settings-" + percentage);
                }
            });
            Test("settings-through-controls", () =>
            {
                Choose("ModeExtend");
                Place("left");
                Select("Resolution", 4);
                Select("Fps", 2);
                Select("Bitrate", 1);
                var input = Find("InputEnabled");
                if (((TogglePattern)input.GetCurrentPattern(TogglePattern.Pattern)).Current.ToggleState == ToggleState.On)
                    ((TogglePattern)input.GetCurrentPattern(TogglePattern.Pattern)).Toggle();
                Choose("ModeMirror");
                var saved = Wait(() => File.Exists(SettingsFile) ? File.ReadAllText(SettingsFile) : "", text =>
                    text.Contains("\"mode\":\"mirror\"") && text.Contains("\"resolution\":\"1600x1000\""));
                var options = JsonDocument.Parse(saved).RootElement;
                Require(options.GetProperty("position").GetString() == "left", "Position was not saved");
                Require(options.GetProperty("fps").GetInt32() == 30, "FPS was not saved");
                Require(options.GetProperty("bitrate").GetInt32() == 8, "Bitrate was not saved");
                Require(!options.GetProperty("input_enabled").GetBoolean(), "Input toggle was not saved");
                File.WriteAllText(Path.Combine(Output, "sidecar-settings.json"), saved);
            });
            Test("every-setting-option", () =>
            {
                foreach (var side in new[] { "right", "above", "below", "left" })
                {
                    Place(side);
                    var saved = JsonDocument.Parse(File.ReadAllText(SettingsFile)).RootElement;
                    Require(saved.GetProperty("position").GetString() == side && saved.GetProperty("mode").GetString() == "extend", "Position did not save: " + side);
                }
                var choices = new Dictionary<string, string[]>
                {
                    ["Resolution"] = new[] { "fit1920", "fit2560", "followTablet", "1920x1200", "1600x1000", "1280x800" },
                    ["Fps"] = new[] { "0", "60", "30" },
                    ["Bitrate"] = new[] { "0", "8", "18", "30" },
                };
                foreach (var (control, values) in choices)
                {
                    for (var index = 0; index < values.Length; index++)
                    {
                        Select(control, index);
                        var saved = JsonDocument.Parse(File.ReadAllText(SettingsFile)).RootElement;
                        Require(saved.GetProperty(control.ToLowerInvariant()).ToString() == values[index], "Option did not save: " + control + " " + values[index]);
                    }
                }
                Select("Resolution", 4); Select("Fps", 2); Select("Bitrate", 1); Choose("ModeMirror");
            });
            Test("language-switches-live", () =>
            {
                Select("LanguageComboBox", 7);
                Wait(() => Find("SettingsButton").Current.Name, name => name == "R\u00E9glages");
                Require(CopyReport().Contains("Language: fr"), "Language did not switch");
                Require(JsonDocument.Parse(File.ReadAllText(SettingsFile)).RootElement.GetProperty("language").GetString() == "fr", "Language was not saved");
                Select("LanguageComboBox", explicitEnglish ? 1 : 0);
                Wait(CopyReport, text => text.Contains("Language: " + Language));
            });
            Close();
            Start();
            Test("settings-restored-after-full-restart", () =>
            {
                var text = CopyReport();
                Require(text.Contains("\"mode\":\"mirror\"") && text.Contains("\"resolution\":\"1600x1000\""), "Settings did not survive process restart");
                File.WriteAllText(Path.Combine(Output, "diagnostics-restored.txt"), text);
            });
            if (Language == "en") Test("window-icon-handle", () =>
            {
                var icon = SendMessage(App!.MainWindowHandle, 0x007F, 1, 0);
                Require(icon != 0, "WM_GETICON did not return a window icon");
                using var bitmap = Icon.FromHandle(icon).ToBitmap();
                bitmap.Save(Path.Combine(Output, "window-icon.png"), ImageFormat.Png);
                var taskbar = FindWindow("Shell_TrayWnd", null);
                File.WriteAllText(Path.Combine(Output, "taskbar.json"), JsonSerializer.Serialize(new { available = taskbar != 0 }));
                if (taskbar != 0) ScreenshotHandle(taskbar, "taskbar");
            });
            if (Language == "en")
            {
                Invoke("OpenDisplaysButton");
                Thread.Sleep(2500);
                var settings = Process.GetProcessesByName("SystemSettings");
                File.WriteAllText(Path.Combine(Output, "display-settings-link.json"), JsonSerializer.Serialize(new { settingsProcesses = settings.Length }));
                foreach (var process in settings) { process.CloseMainWindow(); process.Dispose(); }
            }
            Close();
            if (Language == "en") Test("download-and-korean-space-paths", () =>
            {
                var source = Root;
                try
                {
                    foreach (var folder in new[] {
                        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads", "Otter QA 84"),
                        Path.Combine(Path.GetDirectoryName(Root)!, "한글 경로 Otter 84") })
                    {
                        foreach (var file in Directory.EnumerateFiles(source, "*", SearchOption.AllDirectories))
                        {
                            var destination = Path.Combine(folder, Path.GetRelativePath(source, file));
                            Directory.CreateDirectory(Path.GetDirectoryName(destination)!);
                            File.Copy(file, destination, true);
                        }
                        Root = folder;
                        Start();
                        Require(CopyReport().StartsWith("Otter host diagnostics"), "Path-specific app startup failed");
                        Close();
                    }
                }
                finally { Root = source; }
            });
            Start(missingPython: true);
            Test("python-absent-ui-message", () =>
            {
                var detail = Wait(() => Find("StatusDetail").Current.Name,
                    text => text.Contains("Python") && text.Contains("3.10"));
                File.WriteAllText(Path.Combine(Output, "python-absent.txt"), detail);
                Require(CopyReport().Contains("Python"), "Error missing from copied diagnostics");
            });
            Close();
            Start(missingAdb: true);
            Test("python-override-and-adb-absent-ui", () =>
            {
                var detail = Wait(() => Find("StatusDetail").Current.Name, text => text.Contains("adb"));
                File.WriteAllText(Path.Combine(Output, "adb-absent.txt"), detail);
                File.WriteAllText(Path.Combine(Output, "diagnostics-adb-absent.txt"), CopyReport());
            });
            Close();
            foreach (var missingDriver in new[] { false, true })
            {
            if (missingDriver && HasVirtualDisplay())
            {
                Results.Add(new { name = "virtual-driver-absent-ui-with-simulated-transport", skipped = "This PC has a virtual display" });
                continue;
            }
            var listener = new TcpListener(IPAddress.Loopback, 0);
            listener.Start();
            var port = ((IPEndPoint)listener.LocalEndpoint).Port;
            using var stop = new CancellationTokenSource();
            var receiver = Task.Run(async () =>
            {
                try
                {
                    using var client = await listener.AcceptTcpClientAsync(stop.Token);
                    using var payload = new MemoryStream();
                    using var writer = new BinaryWriter(payload);
                    writer.Write(19); writer.Write((byte)1); writer.Write((ushort)1);
                    writer.Write((uint)1920); writer.Write((uint)1200); writer.Write((uint)160);
                    writer.Write((ushort)60); writer.Write((ushort)18);
                    await client.GetStream().WriteAsync(payload.ToArray(), stop.Token);
                    var buffer = new byte[256];
                    while (await client.GetStream().ReadAsync(buffer, stop.Token) > 0) { }
                }
                catch (OperationCanceledException) { }
                catch (IOException) { }
            });
            try
            {
                // Otter looks for a tablet as soon as it opens, and only an extended display needs the driver.
                File.WriteAllText(SettingsFile, File.ReadAllText(SettingsFile).Replace("\"mode\":\"mirror\"", "\"mode\":\"extend\""));
                Start(missingFfmpegPort: port, missingDriver: missingDriver);
                var dependency = missingDriver ? "virtual-driver" : "ffmpeg";
                Test(dependency + "-absent-ui-with-simulated-transport", () =>
                {
                    var detail = Wait(() => Find("StatusDetail").Current.Name, text => missingDriver
                        ? text.Contains("virtual", StringComparison.OrdinalIgnoreCase) || text.Contains("가상")
                        : text.Contains("ffmpeg"));
                    File.WriteAllText(Path.Combine(Output, dependency + "-absent.txt"), detail);
                    File.WriteAllText(Path.Combine(Output, "diagnostics-" + dependency + "-absent.txt"), CopyReport());
                });
                Close();
            }
            finally { stop.Cancel(); listener.Stop(); receiver.GetAwaiter().GetResult(); }
            }
        }
        catch (Exception error)
        {
            Results.Add(new { name = "driver", passed = false, error = error.ToString() });
        }
        finally
        {
            try { Close(); }
            catch (Exception error) { Results.Add(new { name = "cleanup", passed = false, error = error.ToString() }); }
            File.WriteAllText(Path.Combine(Output, "results.json"), JsonSerializer.Serialize(Results, new JsonSerializerOptions { WriteIndented = true }));
            try { if (clipboard != null) Clipboard.SetText(clipboard); }
            catch (System.Runtime.InteropServices.ExternalException error) { Console.Error.WriteLine(error.Message); }
        }
        return Results.Any(item => JsonSerializer.Serialize(item).Contains("\"passed\":false")) ? 1 : 0;
    }

    private static string SettingsDirectory => Path.Combine(Output, "config");
    private static string SettingsFile => Path.Combine(SettingsDirectory, "sidecar.json");

    private static int AdbFixture(string[] args)
    {
        if (args.Contains("shell"))
        {
            Console.WriteLine("package:com.rokpolar.otter uid:10001");
            Console.WriteLine("sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid");
            foreach (var state in new[] { "0A", "01" })
                Console.WriteLine("0: 0100007F:6A2F 00000000:0000 " + state + " 00000000:00000000 00:00000000 00000000 10001");
        }
        else if (args.Contains("tcp:0")) Console.WriteLine(Environment.GetEnvironmentVariable("OTTER_QA_STUB_PORT"));
        return 0;
    }

    private static int HostProductionPage(string root, string language)
    {
        CultureInfo.CurrentUICulture = CultureInfo.GetCultureInfo(language);
        CultureInfo.CurrentCulture = CultureInfo.GetCultureInfo(language);
        Environment.SetEnvironmentVariable("OTTER_QA_ROOT", root);
        AssemblyLoadContext.Default.Resolving += (context, name) =>
        {
            var path = Path.Combine(root, name.Name + ".dll");
            return File.Exists(path) ? context.LoadFromAssemblyPath(path) : null;
        };
        var assembly = AssemblyLoadContext.Default.LoadFromAssemblyPath(Path.Combine(root, "Otter.dll"));
        var app = (System.Windows.Application)Activator.CreateInstance(assembly.GetType("Otter.App")!)!;
        app.GetType().GetMethod("InitializeComponent")!.Invoke(app, null);
        return app.Run();
    }

    /// <summary>The Python host asks the program that started it, which is this one, for networks and keys.</summary>
    private static int ProductionVault(string action)
    {
        var info = new ProcessStartInfo(Path.Combine(Environment.GetEnvironmentVariable("OTTER_QA_ROOT")!, "Otter.exe")) { UseShellExecute = false };
        info.ArgumentList.Add("--wifi-vault");
        info.ArgumentList.Add(action);
        using var process = Process.Start(info)!;
        process.WaitForExit();
        return process.ExitCode;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct DisplayDevice
    {
        public int Size;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string Name;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Description;
        public int Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Id;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Key;
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern bool EnumDisplayDevicesW(string? device, int index, ref DisplayDevice display, int flags);

    private static bool HasVirtualDisplay()
    {
        var display = new DisplayDevice { Size = Marshal.SizeOf<DisplayDevice>() };
        for (var index = 0; EnumDisplayDevicesW(null, index, ref display, 0); index++)
            if ((display.Flags & 1) != 0 && display.Description.Contains("virtual", StringComparison.OrdinalIgnoreCase))
                return true;
        return false;
    }

    private static void Test(string name, Action check)
    {
        try { check(); Results.Add(new { name, passed = true }); Console.WriteLine(name + " passed"); }
        catch (Exception error)
        {
            Results.Add(new { name, passed = false, error = error.ToString() });
            Console.WriteLine(name + " FAILED: " + error.Message);
            try
            {
                File.WriteAllText(Path.Combine(Output, name + "-diagnostics.txt"), CopyReport());
                File.WriteAllText(Path.Combine(Output, name + "-status.txt"), Find("StatusDetail").Current.Name);
            }
            catch (Exception captureError) { Console.WriteLine("Failure capture: " + captureError.Message); }
        }
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }

    private static T Wait<T>(Func<T> read, Func<T, bool> accepted, int seconds = 15)
    {
        var deadline = Stopwatch.StartNew();
        Exception? last = null;
        while (deadline.Elapsed.TotalSeconds < seconds)
        {
            try { var value = read(); if (accepted(value)) return value; }
            catch (Exception error) { last = error; }
            Thread.Sleep(150);
        }
        throw new TimeoutException("Test condition did not become true", last);
    }

    private static void Start(bool missingPython = false, bool missingAdb = false, int missingFfmpegPort = 0, bool missingDriver = false)
    {
        var info = new ProcessStartInfo(Path.Combine(Root, "Otter.exe")) { UseShellExecute = false, WorkingDirectory = Root };
        if (Language == "ko")
        {
            info.FileName = Environment.ProcessPath!;
            info.ArgumentList.Add("--host-production-page");
            info.ArgumentList.Add(Root);
            info.ArgumentList.Add("ko-KR");
        }
        info.Environment["OTTER_CONFIG_DIR"] = SettingsDirectory;
        // Keep an attached tablet from switching the desktop layout while a combo box is open.
        info.Environment["OTTER_ADB"] = Environment.ProcessPath!;
        info.Environment.Remove("OTTER_QA_STUB_PORT");
        info.Environment.Remove("OTTER_PYTHON");
        info.Environment["OTTER_QA_SECRET"] = "otter-qa-private-sentinel";
        if (Language == "en" && !missingPython && !missingAdb && missingFfmpegPort == 0)
        {
            info.Environment["DOTNET_ROOT"] = Path.Combine(Output, "missing-dotnet");
            info.Environment["DOTNET_ROOT_X64"] = Path.Combine(Output, "missing-dotnet");
            info.Environment["DOTNET_MULTILEVEL_LOOKUP"] = "0";
            info.Environment["COREHOST_TRACE"] = "1";
            info.Environment["COREHOST_TRACEFILE"] = Path.Combine(Output, "native-host-trace.txt");
        }
        if (missingPython || missingAdb || missingFfmpegPort > 0)
        {
            info.Environment["PATH"] = Environment.GetFolderPath(Environment.SpecialFolder.System);
            info.Environment.Remove("ANDROID_HOME");
            info.Environment.Remove("ANDROID_SDK_ROOT");
            info.Environment["USERPROFILE"] = Path.Combine(Output, "empty-home");
        }
        if (missingPython) info.Environment["OTTER_PYTHON"] = Path.Combine(Output, "missing-python.exe");
        if (missingAdb) (info.Environment["OTTER_PYTHON"], info.Environment["OTTER_ADB"]) = (Python, null);
        if (Language == "wifi") info.Environment["OTTER_LANG"] = "ko";
        if (missingFfmpegPort > 0)
        {
            info.Environment["OTTER_PYTHON"] = Python;
            info.Environment["OTTER_QA_STUB_PORT"] = missingFfmpegPort.ToString();
            info.Environment.Remove("OTTER_FFMPEG");
            if (missingDriver) info.Environment["OTTER_FFMPEG"] = Environment.ProcessPath!;
        }
        App = Process.Start(info)!;
        Wait(() => { App.Refresh(); return App.MainWindowHandle; }, handle => handle != 0);
        Window = AutomationElement.FromHandle(App.MainWindowHandle);
        Wait(() => Find("SettingsButton"), element => element.Current.IsEnabled);
        Invoke("SettingsButton");
        Wait(() => Find("CopyReportButton"), element => element.Current.IsEnabled);
    }

    private static void Close()
    {
        if (App is null) return;
        if (!App.HasExited)
        {
            App.CloseMainWindow();
            if (!App.WaitForExit(20000)) { App.Kill(true); throw new TimeoutException("Otter did not close normally"); }
            Require(App.ExitCode == 0, "Otter exited with code " + App.ExitCode);
        }
        App.Dispose();
        App = null;
        Window = null;
    }

    /// <summary>The main window and the settings window.</summary>
    private static IEnumerable<AutomationElement> Windows() => AutomationElement.RootElement
        .FindAll(TreeScope.Children, new PropertyCondition(AutomationElement.ProcessIdProperty, App!.Id))
        .Cast<AutomationElement>().Prepend(Window!);

    private static AutomationElement Find(string id) => Windows()
        .Select(window => window.FindFirst(TreeScope.Descendants, new PropertyCondition(AutomationElement.AutomationIdProperty, id)))
        .FirstOrDefault(element => element != null) ?? throw new InvalidOperationException("Control missing: " + id);

    private static void Scroll(double percentage)
    {
        var elements = Windows().SelectMany(window => window.FindAll(TreeScope.Descendants, Condition.TrueCondition).Cast<AutomationElement>());
        foreach (var element in elements)
        {
            if (element.TryGetCurrentPattern(ScrollPattern.Pattern, out var pattern) && ((ScrollPattern)pattern).Current.VerticallyScrollable)
            {
                ((ScrollPattern)pattern).SetScrollPercent(ScrollPattern.NoScroll, percentage);
                return;
            }
        }
    }

    private static void MakeVisible(AutomationElement element)
    {
        foreach (var percentage in new[] { 0.0, 25.0, 50.0, 75.0, 100.0 })
        {
            if (!element.Current.IsOffscreen) return;
            Scroll(percentage);
            Thread.Sleep(100);
        }
    }

    private static void Invoke(string id)
    {
        var element = Find(id);
        MakeVisible(element);
        ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke();
    }

    private static void Choose(string id)
    {
        ((SelectionItemPattern)Find(id).GetCurrentPattern(SelectionItemPattern.Pattern)).Select();
        Thread.Sleep(100);
    }

    private static void Place(string side)
    {
        ((ValuePattern)Find("Tablet").GetCurrentPattern(ValuePattern.Pattern)).SetValue(side);
        Thread.Sleep(100);
    }

    private static void Select(string id, int index)
    {
        var box = Find(id);
        MakeVisible(box);
        var expand = (ExpandCollapsePattern)box.GetCurrentPattern(ExpandCollapsePattern.Pattern);
        // A display change can dismiss the popup before UI Automation sees its children.
        var items = Wait(() =>
        {
            if (expand.Current.ExpandCollapseState == ExpandCollapseState.Collapsed)
                expand.Expand();
            return box.FindAll(TreeScope.Descendants, new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.ListItem));
        }, found => found.Count > index, 5);
        ((SelectionItemPattern)items[index].GetCurrentPattern(SelectionItemPattern.Pattern)).Select();
        expand.Collapse();
        Thread.Sleep(100);
    }

    private static string CopyReport()
    {
        Clipboard.SetText("otter-qa-private-sentinel");
        Invoke("CopyReportButton");
        return Wait(Clipboard.GetText, text => text.StartsWith("Otter host diagnostics"));
    }

    private static nint SettingsHandle()
    {
        var element = Find("CopyReportButton");
        while (element.Current.NativeWindowHandle == 0) element = TreeWalker.ControlViewWalker.GetParent(element);
        return element.Current.NativeWindowHandle;
    }

    private static void Screenshot(string name)
    {
        ScreenshotHandle(App!.MainWindowHandle, name);
    }

    private static void ScreenshotHandle(nint handle, string name)
    {
        GetWindowRect(handle, out var rect);
        using var bitmap = new Bitmap(rect.Right - rect.Left, rect.Bottom - rect.Top);
        using var graphics = Graphics.FromImage(bitmap);
        var dc = graphics.GetHdc();
        try { Require(PrintWindow(handle, dc, 2), "PrintWindow failed"); }
        finally { graphics.ReleaseHdc(dc); }
        bitmap.Save(Path.Combine(Output, name + ".png"), ImageFormat.Png);
    }
}
