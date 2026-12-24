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
    // OTTER_CONFIG_DIR keeps tests away from the user's real pairings, as in SidecarSettingsStore.
    private static readonly string DirectoryPath =
        Environment.GetEnvironmentVariable("OTTER_CONFIG_DIR") is { Length: > 0 } directory ? directory : Path.Combine(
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
                            .Where(a => IsUsable(a.Address.AddressFamily, a.DuplicateAddressDetectionState))
                            .Select(a => new { name = n.Name, address = a.Address.ToString().Split('%')[0],
                                scope = a.Address.IsIPv6LinkLocal ? a.Address.ScopeId : 0, prefix = a.PrefixLength, description = n.Description,
                                tunnel = n.NetworkInterfaceType is NetworkInterfaceType.Tunnel or NetworkInterfaceType.Ppp }))
                        .ToArray();
                    break;
                case "load":
                    result = Load(Vault);
                    break;
                case "save":
                    Save(Vault, JsonNode.Parse(Console.OpenStandardInput())!.AsObject());
                    result = true;
                    break;
                default: return 1;
            }
            JsonSerializer.Serialize(Console.OpenStandardOutput(), result);
            return 0;
        }
        catch (Exception) { return 1; }
    }

    internal static bool IsUsable(AddressFamily family, DuplicateAddressDetectionState state) =>
        state == DuplicateAddressDetectionState.Preferred &&
        family is AddressFamily.InterNetwork or AddressFamily.InterNetworkV6;

    internal static JsonObject Load(string path)
    {
        byte[] bytes;
        try
        {
            bytes = File.ReadAllBytes(path);
        }
        catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
        {
            return Create(path);
        }

        JsonObject data;
        try
        {
            data = JsonNode.Parse(ProtectedData.Unprotect(bytes, null, DataProtectionScope.CurrentUser))
                as JsonObject ?? throw new JsonException();
            if (data["identity"] is not JsonObject identity ||
                identity["expires"] is not JsonValue value || !value.TryGetValue<long>(out var expires) ||
                !new[] { "key", "password", "cert" }.All(key => identity[key]?.GetValueKind() == JsonValueKind.String))
                throw new JsonException();
            if (expires >= DateTimeOffset.UtcNow.AddDays(365).ToUnixTimeSeconds())
                return data;
            data["identity"] = Issue(identity);
        }
        catch (Exception error) when (error is CryptographicException or JsonException)
        {
            File.Move(path, path + ".bad", true);
            Console.Error.WriteLine($"Otter: saved unreadable Wi-Fi vault as wifi.dpapi.bad ({error.GetType().Name}).");
            return Create(path);
        }
        Save(path, data);
        return data;
    }

    private static JsonObject Create(string path)
    {
        var data = new JsonObject { ["identity"] = Issue(null) };
        Save(path, data);
        return data;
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

    private static void Save(string path, JsonObject record)
    {
        var directory = Path.GetDirectoryName(path)!;
        Directory.CreateDirectory(directory);
        var temp = Path.Combine(directory, Path.GetRandomFileName());
        try
        {
            var bytes = ProtectedData.Protect(JsonSerializer.SerializeToUtf8Bytes(record), null,
                DataProtectionScope.CurrentUser);
            using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write))
            {
                file.Write(bytes);
                file.Flush(true);
            }
            File.Move(temp, path, true);
        }
        finally { File.Delete(temp); }
    }
}
