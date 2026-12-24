using Otter.Sidecar.Services;

namespace Otter;

internal static class Program
{
    [STAThread]
    public static int Main(string[] args)
    {
        if (args is ["--wifi-vault", ..])
            return args.Length == 2 ? WifiVault.Run(args[1]) : 1;

        var app = new App();
        app.InitializeComponent();
        return app.Run();
    }
}
