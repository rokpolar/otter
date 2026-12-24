using System.IO;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Cryptography;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Otter.Sidecar.Models;
using Otter.Sidecar.Services;

namespace Otter.Sidecar.Tests;

[TestClass]
public sealed class StorageTests
{
    private readonly DirectoryInfo _folder = Directory.CreateTempSubdirectory();
    private string Settings => Path.Combine(_folder.FullName, "sidecar.json");
    private string Vault => Path.Combine(_folder.FullName, "wifi.dpapi");
    private SidecarSettingsStore Store => new(_folder.FullName);

    [TestCleanup]
    public void Cleanup() => _folder.Delete(true);

    [TestMethod]
    public void InvalidFieldsFallBackIndependently()
    {
        File.WriteAllText(Settings, """
            {"mode":"mirror","position":null,"resolution":"bad","fps":120,"bitrate":"30",
             "input_enabled":0,"transport":{"kind":"tcp"},"language":"bad"}
            """);
        Assert.AreEqual(new SidecarOptions(Mode: "mirror"), Store.Load());
        Assert.IsFalse(File.Exists(Settings + ".bad"));
    }

    [TestMethod]
    public void CorruptJsonBackedUpBeforeAtomicReplacement()
    {
        File.WriteAllText(Settings, "{");
        Assert.AreEqual(new SidecarOptions(), Store.Load());
        Assert.AreEqual("{", File.ReadAllText(Settings + ".bad"));
        Assert.IsTrue(Store.Save(new()));
        var options = new SidecarOptions("mirror", "below", "followTablet", 60, 4, false, new("wifi"), "zh-Hant");
        Assert.IsTrue(Store.Save(options));
        Assert.AreEqual(options, Store.Load());
        Assert.IsFalse(File.Exists(Settings + ".tmp"));
    }

    [DataTestMethod]
    [DataRow(true)]
    [DataRow(false)]
    public void CorruptVaultRetainsOriginalAndReissuesIdentity(bool encrypted)
    {
        byte[] bytes = "{"u8.ToArray();
        if (encrypted)
            bytes = ProtectedData.Protect(bytes, null, DataProtectionScope.CurrentUser);
        File.WriteAllBytes(Vault, bytes);
        var identity = WifiVault.Load(Vault)["identity"]!;
        CollectionAssert.AreEqual(bytes, File.ReadAllBytes(Vault + ".bad"));
        Assert.IsNotNull(identity["cert"]);
        Assert.AreEqual(identity.ToJsonString(), WifiVault.Load(Vault)["identity"]!.ToJsonString());
    }

    [TestMethod]
    public void SharingViolationPreservesVault()
    {
        File.WriteAllText(Vault, "locked");
        using (File.Open(Vault, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
            Assert.ThrowsException<IOException>(() => WifiVault.Load(Vault));
        Assert.AreEqual("locked", File.ReadAllText(Vault));
        Assert.IsFalse(File.Exists(Vault + ".bad"));
    }

    [TestMethod]
    public void OnlyPreferredIpAddressesAreAdvertised()
    {
        foreach (var state in Enum.GetValues<DuplicateAddressDetectionState>())
        {
            var expected = state == DuplicateAddressDetectionState.Preferred;
            Assert.AreEqual(expected, WifiVault.IsUsable(AddressFamily.InterNetwork, state));
            Assert.AreEqual(expected, WifiVault.IsUsable(AddressFamily.InterNetworkV6, state));
            Assert.IsFalse(WifiVault.IsUsable(AddressFamily.Unix, state));
        }
    }
}
