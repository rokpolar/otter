using System.IO;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Otter.Sidecar.Services;

/// Invoked by the owned Python host with redirected standard handles. No credentials in argv.
public static class WifiVault
{
    private static readonly string DirectoryPath = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Otter");
    private static readonly string Vault = Path.Combine(DirectoryPath, "wifi.dpapi");

    public static int Run(string action)
    {
        try
        {
            if (!Console.IsInputRedirected || !Console.IsOutputRedirected) return 1;
            object result;
            switch (action)
            {
                case "interfaces":
                    result = NetworkInterface.GetAllNetworkInterfaces()
                        .Where(n => n.OperationalStatus == OperationalStatus.Up)
                        .SelectMany(n => n.GetIPProperties().UnicastAddresses
                            .Where(a => a.Address.AddressFamily is AddressFamily.InterNetwork or AddressFamily.InterNetworkV6)
                            .Select(a => new { name = n.Name, address = a.Address.ToString().Split('%')[0],
                                scope = a.Address.IsIPv6LinkLocal ? a.Address.ScopeId : 0, prefix = a.PrefixLength, description = n.Description,
                                tunnel = n.NetworkInterfaceType is NetworkInterfaceType.Tunnel or NetworkInterfaceType.Ppp }))
                        .ToArray();
                    break;
                case "load":
                    var data = File.Exists(Vault) ? JsonNode.Parse(ProtectedData.Unprotect(
                        File.ReadAllBytes(Vault), null, DataProtectionScope.CurrentUser))!.AsObject() : new JsonObject();
                    if (data["identity"] is not JsonObject old ||
                        old["expires"]!.GetValue<long>() < DateTimeOffset.UtcNow.AddDays(365).ToUnixTimeSeconds())
                    {
                        data["identity"] = Issue(data["identity"]?.AsObject());
                        Save(data);
                    }
                    result = data;
                    break;
                case "save":
                    Save(JsonNode.Parse(Console.OpenStandardInput())!.AsObject());
                    result = true;
                    break;
                default: return 1;
            }
            JsonSerializer.Serialize(Console.OpenStandardOutput(), result);
            return 0;
        }
        catch (Exception) { return 1; }
    }

    private static JsonObject Issue(JsonObject? old)
    {
        using var key = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        if (old != null)
            key.ImportFromEncryptedPem(old["key"]!.GetValue<string>(), old["password"]!.GetValue<string>());
        var password = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        var request = new CertificateRequest("CN=Otter Host", key, HashAlgorithmName.SHA256);
        request.CertificateExtensions.Add(new X509BasicConstraintsExtension(false, false, 0, true));
        var now = DateTimeOffset.UtcNow;
        var serial = RandomNumberGenerator.GetBytes(16);
        serial[0] = (byte)((serial[0] & 127) | 1);
        using var certificate = request.Create(request.SubjectName, X509SignatureGenerator.CreateForECDsa(key),
            now.AddDays(-1), now.AddYears(10), serial);
        return new JsonObject
        {
            ["cert"] = certificate.ExportCertificatePem(),
            ["expires"] = now.AddYears(10).ToUnixTimeSeconds(),
            ["key"] = key.ExportEncryptedPkcs8PrivateKeyPem(password,
                new PbeParameters(PbeEncryptionAlgorithm.Aes256Cbc, HashAlgorithmName.SHA256, 100000)),
            ["password"] = password
        };
    }

    private static void Save(JsonObject record)
    {
        Directory.CreateDirectory(DirectoryPath);
        var temp = Path.Combine(DirectoryPath, Path.GetRandomFileName());
        try
        {
            var bytes = ProtectedData.Protect(JsonSerializer.SerializeToUtf8Bytes(record), null,
                DataProtectionScope.CurrentUser);
            using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write))
            {
                file.Write(bytes);
                file.Flush(true);
            }
            File.Move(temp, Vault, true);
        }
        finally { File.Delete(temp); }
    }
}
