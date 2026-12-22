using System.Windows;
using System.Windows.Controls;

namespace Otter.Sidecar.Views;

/// <summary>One setting: its name, an optional line that says a state or what to do, and its control.</summary>
public sealed class SettingRow : ContentControl
{
    public static readonly DependencyProperty LabelProperty =
        DependencyProperty.Register(nameof(Label), typeof(string), typeof(SettingRow), new PropertyMetadata(""));
    public static readonly DependencyProperty NoteProperty =
        DependencyProperty.Register(nameof(Note), typeof(string), typeof(SettingRow), new PropertyMetadata(""));
    public static readonly DependencyProperty IsProblemProperty =
        DependencyProperty.Register(nameof(IsProblem), typeof(bool), typeof(SettingRow), new PropertyMetadata(false));
    public static readonly DependencyProperty HasLineProperty =
        DependencyProperty.Register(nameof(HasLine), typeof(bool), typeof(SettingRow), new PropertyMetadata(true));

    public SettingRow() => Focusable = false;

    public string Label { get => (string)GetValue(LabelProperty); set => SetValue(LabelProperty, value); }
    public string Note { get => (string)GetValue(NoteProperty); set => SetValue(NoteProperty, value); }
    public bool IsProblem { get => (bool)GetValue(IsProblemProperty); set => SetValue(IsProblemProperty, value); }
    /// <summary>A line above, between this row and the one before it.</summary>
    public bool HasLine { get => (bool)GetValue(HasLineProperty); set => SetValue(HasLineProperty, value); }
}
