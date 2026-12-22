namespace Otter.Sidecar.Models;

public readonly record struct Spot(double X, double Y);

/// <summary>Where the PC and the tablet sit in the picture. Distance says how connected the tablet is, side
/// says how the displays are arranged, and overlap says mirroring. Units of a 600 x 290 stage.</summary>
public sealed record DeskLayout(Spot Computer, Spot Tablet, Spot RopeFrom, Spot RopeTo, bool Stand)
{
    public const double Width = 600, Height = 290;
    public const double ComputerWidth = 216, ComputerHeight = 136, TabletWidth = 132, TabletHeight = 84;
    private const double Gap = 6;

    public static bool IsOutline(Step step) => step is Step.Waiting or Step.Pairing or Step.Lost or Step.Failed;

    /// <summary>All spots are centers on the stage.</summary>
    public static DeskLayout Place(Step step, string mode, string side)
    {
        var mirror = mode == "mirror";
        var (dx, dy) = side switch { "left" => (-1, 0), "above" => (0, -1), "below" => (0, 1), _ => (1, 0) };
        Spot tablet, world;
        if (mirror && !IsOutline(step) && step != Step.Asking)
        {
            var away = step switch { Step.Connecting => 18, Step.Paused => 9, _ => 0 };
            tablet = new(104 + away, 44 + away * 0.3);
            world = new(-30, -10);
        }
        else
        {
            var drift = step switch { Step.Live => 0, Step.Paused => 18, Step.Connecting => 34, Step.Lost => 58, _ => 64 }
                * (dy == 0 ? 1 : 0.28);
            tablet = new(dx * (ComputerWidth / 2 + Gap + TabletWidth / 2 + drift),
                dy == 0 ? 22 : dy * (ComputerHeight / 2 + Gap + TabletHeight / 2 + drift));
            world = new(-dx * (TabletWidth + Gap + drift) / 2,
                dy == 0 ? -10 : -dy * (TabletHeight + Gap + drift) / 2 - (dy < 0 ? 12 : 10));
        }
        var computer = new Spot(Width / 2 + world.X, 146 + world.Y);
        var y = dy == 0 ? 22 : 0;
        Spot OnStage(double x, double z) => new(computer.X + x, computer.Y + z);
        return new(computer, OnStage(tablet.X, tablet.Y),
            OnStage(dx * (ComputerWidth / 2 + 8), dy * (ComputerHeight / 2 + 6) + y),
            OnStage(tablet.X - dx * (TabletWidth / 2 + 8), tablet.Y - dy * (TabletHeight / 2 + 6)),
            side != "below" || mirror);
    }

    /// <summary>What dropping the tablet with its center there means: a side, or null for mirroring.</summary>
    public string? Drop(Spot center)
    {
        double x = center.X - Computer.X, y = center.Y - Computer.Y;
        if (Math.Abs(x) < ComputerWidth * 0.42 && Math.Abs(y) < ComputerHeight * 0.42)
            return null;
        x /= ComputerWidth + TabletWidth;
        y /= ComputerHeight + TabletHeight;
        return Math.Abs(x) > Math.Abs(y) ? x > 0 ? "right" : "left" : y > 0 ? "below" : "above";
    }
}
