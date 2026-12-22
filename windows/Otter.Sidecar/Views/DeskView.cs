using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Automation.Provider;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;
using Otter.Sidecar.Localization;
using Otter.Sidecar.Models;

namespace Otter.Sidecar.Views;

/// <summary>The picture that is the app: this PC and the tablet. Drag the tablet beside the PC to extend,
/// onto it to mirror. Arrow keys and M do the same.</summary>
public sealed class DeskView : Canvas
{
    private readonly Canvas _computer = new() { Width = DeskLayout.ComputerWidth, Height = DeskLayout.ComputerHeight };
    private readonly Path _stand = Shape("M91,134 h34 l5,24 h20 a4,4 0 0 1 0,8 h-84 a4,4 0 0 1 0,-8 h20 z", "FoamBrush");
    private readonly Line _rope = new() { StrokeDashCap = PenLineCap.Round, StrokeStartLineCap = PenLineCap.Round };
    private readonly Path _cut = new() { Data = Geometry.Parse("M-8,-8 L8,8 M8,-8 L-8,8"), StrokeThickness = 4 };
    private readonly TabletPiece _tablet;
    private DeskLayout _layout = DeskLayout.Place(Step.Waiting, "extend", "right");
    private Step _step = Step.Waiting;
    private string _mode = "extend";
    private Point? _grab;
    private bool _moved;

    public DeskView()
    {
        (Width, Height, ClipToBounds) = (DeskLayout.Width, DeskLayout.Height, true);
        SetResourceReference(BackgroundProperty, "WaterBrush");
        Children.Add(Shape("M-10,236 q38,-13 76,0 t76,0 76,0 76,0 76,0 76,0 76,0 76,0 76,0 V300 H-10 z", "WaterDeepBrush"));

        _computer.Children.Add(_stand);
        _computer.Children.Add(Shape("M6,0 h204 a6,6 0 0 1 6,6 v124 a6,6 0 0 1 -6,6 h-204 a6,6 0 0 1 -6,-6 v-124 a6,6 0 0 1 6,-6 z", "FoamBrush"));
        foreach (var data in new[] {
            "M0,13 v-7 a6,6 0 0 1 6,-6 h204 a6,6 0 0 1 6,6 v7 z",
            "M68,115 h80 a4,4 0 0 1 4,4 v5 a4,4 0 0 1 -4,4 h-80 a4,4 0 0 1 -4,-4 v-5 a4,4 0 0 1 4,-4 z" })
        {
            var detail = Shape(data, "OnFoamBrush");
            detail.Opacity = 0.2;
            _computer.Children.Add(detail);
        }
        var name = Label("Str.ThisPc");
        name.SetResourceReference(TextBlock.ForegroundProperty, "OnFoamBrush");
        (name.Width, name.TextAlignment) = (DeskLayout.ComputerWidth, TextAlignment.Center);
        SetTop(name, 58);
        _computer.Children.Add(name);
        Children.Add(_computer);

        _rope.SetResourceReference(Shape_StrokeProperty, "OnWaterBrush");
        Children.Add(_rope);
        _cut.SetResourceReference(Shape_StrokeProperty, "UrchinOnWaterBrush");
        _cut.StrokeStartLineCap = _cut.StrokeEndLineCap = PenLineCap.Round;
        Children.Add(_cut);

        _tablet = new TabletPiece(this);
        Children.Add(_tablet);
        MoveTo(_computer, Corner(_layout.Computer, _computer), false);
        MoveTo(_tablet, Corner(_layout.Tablet, _tablet), false);
    }

    /// <summary>The new mode and side after a drag, a key or a screen reader's change.</summary>
    public event Action<string, string>? Arranged;

    internal string Side { get; private set; } = "right";

    internal string Description => Strings.Get(_mode == "mirror" ? "Str.LiveMirror" : HostStatus.SideTitle(Side));

    private static DependencyProperty Shape_StrokeProperty => System.Windows.Shapes.Shape.StrokeProperty;

    public void Show(Step step, string mode, string side, bool overWifi)
    {
        (_step, _mode, Side) = (step, mode, side);
        _layout = DeskLayout.Place(step, mode, side);
        MoveTo(_computer, Corner(_layout.Computer, _computer), IsLoaded);
        if (_grab == null)
            MoveTo(_tablet, Corner(_layout.Tablet, _tablet), IsLoaded);
        _stand.Visibility = Shown(_layout.Stand);

        var connecting = step == Step.Connecting && mode == "extend";
        _rope.Visibility = Shown(connecting || step == Step.Asking);
        (_rope.X1, _rope.Y1) = (_layout.RopeFrom.X, _layout.RopeFrom.Y);
        (_rope.X2, _rope.Y2) = (_layout.RopeTo.X, _layout.RopeTo.Y);
        // Dots over Wi-Fi, dashes over a cable, in units of the line's thickness.
        var dots = overWifi || step == Step.Asking;
        _rope.StrokeThickness = dots ? 5 : 3;
        _rope.StrokeDashArray = dots ? new DoubleCollection { 0.02, 1.8 } : new DoubleCollection { 7 / 3.0, 8 / 3.0 };
        _rope.BeginAnimation(System.Windows.Shapes.Shape.StrokeDashOffsetProperty,
            connecting && SystemParameters.ClientAreaAnimation
                ? new DoubleAnimation(0, dots ? -1.82 : -5, TimeSpan.FromSeconds(0.7)) { RepeatBehavior = RepeatBehavior.Forever }
                : null);

        _cut.Visibility = Shown(step == Step.Lost);
        SetLeft(_cut, (_layout.RopeFrom.X + _layout.RopeTo.X) / 2);
        SetTop(_cut, (_layout.RopeFrom.Y + _layout.RopeTo.Y) / 2);
        _tablet.Show(step, mode);
    }

    internal void Arrange(string mode, string side)
    {
        if (_step != Step.Connecting)
            Arranged?.Invoke(mode, side);
    }

    internal void ToggleMirror() => Arrange(_mode == "mirror" ? "extend" : "mirror", Side);

    protected override void OnMouseLeftButtonDown(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonDown(e);
        if (!_tablet.IsMouseOver || _step == Step.Connecting)
            return;
        var at = e.GetPosition(this);
        _grab = new Point(at.X - _layout.Tablet.X, at.Y - _layout.Tablet.Y);
        _moved = false;
        _tablet.Focus();
        CaptureMouse();
        e.Handled = true;
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (_grab is not { } grab)
            return;
        var center = Center(e, grab);
        _moved |= Math.Abs(center.X - _layout.Tablet.X) + Math.Abs(center.Y - _layout.Tablet.Y) > 3;
        if (_moved)
            MoveTo(_tablet, Corner(center, _tablet), false);
    }

    protected override void OnMouseLeftButtonUp(MouseButtonEventArgs e)
    {
        base.OnMouseLeftButtonUp(e);
        if (_grab is not { } grab)
            return;
        var center = Center(e, grab);
        _grab = null;
        ReleaseMouseCapture();
        if (_moved)
            Arrange(_layout.Drop(center) is null ? "mirror" : "extend", _layout.Drop(center) ?? Side);
        MoveTo(_tablet, Corner(_layout.Tablet, _tablet), true);
    }

    protected override void OnLostMouseCapture(MouseEventArgs e)
    {
        base.OnLostMouseCapture(e);
        if (_grab == null)
            return;
        _grab = null;
        MoveTo(_tablet, Corner(_layout.Tablet, _tablet), true);
    }

    internal static Path Shape(string data, string brush)
    {
        var path = new Path { Data = Geometry.Parse(data) };
        path.SetResourceReference(System.Windows.Shapes.Shape.FillProperty, brush);
        return path;
    }

    internal static TextBlock Label(string key)
    {
        var label = new TextBlock { FontSize = 13, FontWeight = FontWeights.SemiBold };
        label.SetResourceReference(TextBlock.TextProperty, key);
        return label;
    }

    private Spot Center(MouseEventArgs e, Point grab)
    {
        var at = e.GetPosition(this);
        return new Spot(at.X - grab.X, at.Y - grab.Y);
    }

    private static Visibility Shown(bool value) => value ? Visibility.Visible : Visibility.Hidden;

    private static Point Corner(Spot center, FrameworkElement piece) =>
        new(center.X - piece.Width / 2, center.Y - piece.Height / 2);

    private static void MoveTo(UIElement piece, Point corner, bool animate)
    {
        foreach (var (property, to) in new[] { (LeftProperty, corner.X), (TopProperty, corner.Y) })
        {
            if (animate && SystemParameters.ClientAreaAnimation)
            {
                piece.BeginAnimation(property, new DoubleAnimation(to, TimeSpan.FromSeconds(0.42))
                {
                    EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
                });
            }
            else
            {
                piece.BeginAnimation(property, null);
                piece.SetValue(property, to);
            }
        }
    }

    /// <summary>The tablet in the picture: the one thing in it that can be moved.</summary>
    private sealed class TabletPiece : Grid
    {
        private readonly DeskView _desk;
        private readonly Rectangle _screen = new() { RadiusX = 6, RadiusY = 6, StrokeThickness = 2 };
        private readonly TextBlock _name = Label("Str.Tablet");
        private readonly Path _pen = new()
        {
            Data = Geometry.Parse("M36,62 c8,-10 14,-8 13,-2 s7,6 11,-1 9,-6 9,0 7,5 12,0 8,-4 15,-1"),
            StrokeThickness = 2,
        };

        internal TabletPiece(DeskView desk)
        {
            _desk = desk;
            (Width, Height, Focusable, Cursor) = (DeskLayout.TabletWidth, DeskLayout.TabletHeight, true, Cursors.SizeAll);
            Background = Brushes.Transparent;
            SetResourceReference(FocusVisualStyleProperty, "DeskFocus");
            SetResourceReference(AutomationProperties.NameProperty, "Str.Tablet");
            SetResourceReference(AutomationProperties.HelpTextProperty, "Str.TabletKeys");
            AutomationProperties.SetAutomationId(this, "Tablet");
            _name.HorizontalAlignment = HorizontalAlignment.Center;
            _name.VerticalAlignment = VerticalAlignment.Center;
            _pen.StrokeStartLineCap = _pen.StrokeEndLineCap = PenLineCap.Round;
            Children.Add(_screen);
            Children.Add(_name);
            Children.Add(_pen);
        }

        internal void Show(Step step, string mode)
        {
            var outline = DeskLayout.IsOutline(step);
            var mirror = mode == "mirror" && !outline && step != Step.Asking;
            var ink = outline ? "KelpBrush" : mirror ? "OnFoamBrush" : "OnKelpBrush";
            _screen.SetResourceReference(System.Windows.Shapes.Shape.FillProperty,
                outline ? "WaterBrush" : mirror ? "FoamBrush" : "KelpBrush");
            _screen.SetResourceReference(Shape_StrokeProperty, mirror ? "WaterBrush" : "KelpBrush");
            _screen.StrokeDashArray = outline ? new DoubleCollection { 2.5, 2.5 } : null;
            _screen.Opacity = step == Step.Paused ? 0.5 : 1;
            _name.SetResourceReference(TextBlock.ForegroundProperty, ink);
            _pen.SetResourceReference(Shape_StrokeProperty, ink);
            _pen.Visibility = Shown(!outline && step != Step.Asking);
        }

        protected override void OnKeyDown(KeyEventArgs e)
        {
            base.OnKeyDown(e);
            // With a Korean IME on, letters arrive as ImeProcessed.
            var key = e.Key == Key.ImeProcessed ? e.ImeProcessedKey : e.Key;
            var side = key switch { Key.Left => "left", Key.Right => "right", Key.Up => "above", Key.Down => "below", _ => null };
            if (side != null)
                _desk.Arrange("extend", side);
            else if (key == Key.M && Keyboard.Modifiers == ModifierKeys.None)
                _desk.ToggleMirror();
            else
                return;
            e.Handled = true;
        }

        protected override AutomationPeer OnCreateAutomationPeer() => new Peer(this);

        /// <summary>Reads as "the tablet is to the right of the PC"; setting left, right, above, below or
        /// mirror moves it.</summary>
        private sealed class Peer : FrameworkElementAutomationPeer, IValueProvider
        {
            private readonly TabletPiece _piece;
            internal Peer(TabletPiece piece) : base(piece) => _piece = piece;

            public bool IsReadOnly => false;
            public string Value => _piece._desk.Description;

            public void SetValue(string value)
            {
                if (value == "mirror")
                    _piece._desk.Arrange("mirror", _piece._desk.Side);
                else if (value is "left" or "right" or "above" or "below")
                    _piece._desk.Arrange("extend", value);
                else
                    throw new ArgumentException(null, nameof(value));
            }

            public override object GetPattern(PatternInterface pattern) =>
                pattern == PatternInterface.Value ? this : base.GetPattern(pattern);
            protected override AutomationControlType GetAutomationControlTypeCore() => AutomationControlType.Custom;
            protected override string GetLocalizedControlTypeCore() => Strings.Get("Str.Tablet");
            protected override bool IsControlElementCore() => true;
            protected override bool IsContentElementCore() => true;
        }
    }
}
