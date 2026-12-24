using System.IO;
using System.Windows;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Otter.Sidecar.Services;

namespace Otter.Sidecar.Tests;

[TestClass]
[DoNotParallelize]
public sealed class RuntimeLocatorTests
{
    private static readonly string[] Variables = ["OTTER_PYTHON", "OTTER_ADB", "OTTER_FFMPEG"];
    private readonly DirectoryInfo _root = Directory.CreateTempSubdirectory();
    private readonly string?[] _saved = Variables.Select(Environment.GetEnvironmentVariable).ToArray();

    [TestInitialize]
    public void Setup()
    {
        // The app's text is loaded into the application's resources.
        _ = Application.Current ?? new Application();
        foreach (var name in Variables)
            Environment.SetEnvironmentVariable(name, null);
        AddFile("SidecarRuntime", "sidecar_launcher.py");
    }

    [TestCleanup]
    public void Cleanup()
    {
        for (var i = 0; i < Variables.Length; i++)
            Environment.SetEnvironmentVariable(Variables[i], _saved[i]);
        _root.Delete(true);
    }

    [TestMethod]
    public async Task InstalledToolsComeBeforeThoseOnThePc()
    {
        var python = AddFile("Runtime", "python", "python.exe");
        var adb = AddFile("Runtime", "adb", "adb.exe");
        var ffmpeg = AddFile("Runtime", "ffmpeg", "ffmpeg.exe");

        var info = await PythonRuntimeLocator.CreateLauncherStartInfoAsync(_root.FullName);

        Assert.AreEqual(python, info.FileName);
        Assert.AreEqual(adb, info.Environment["OTTER_ADB"]);
        Assert.AreEqual(ffmpeg, info.Environment["OTTER_FFMPEG"]);
    }

    [TestMethod]
    public async Task ChosenToolsComeBeforeInstalledOnes()
    {
        AddFile("Runtime", "python", "python.exe");
        AddFile("Runtime", "adb", "adb.exe");
        Environment.SetEnvironmentVariable("OTTER_ADB", "chosen-adb.exe");

        var info = await PythonRuntimeLocator.CreateLauncherStartInfoAsync(_root.FullName);
        Assert.AreEqual("chosen-adb.exe", info.Environment["OTTER_ADB"]);
        Assert.IsFalse(info.Environment.ContainsKey("OTTER_FFMPEG"));

        Environment.SetEnvironmentVariable("OTTER_PYTHON", Path.Combine(_root.FullName, "missing.exe"));
        await Assert.ThrowsExceptionAsync<IOException>(
            () => PythonRuntimeLocator.CreateLauncherStartInfoAsync(_root.FullName));
    }

    private string AddFile(params string[] parts)
    {
        var path = Path.Combine([_root.FullName, .. parts]);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, "");
        return path;
    }
}
