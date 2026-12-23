"""The few controls every Otter screen is made of."""

from gi.repository import Gtk, Pango


def label(text: str = "", *classes: str, **properties) -> Gtk.Label:
    """A wrapping line. It takes the width it is given instead of asking for its full length."""
    widget = Gtk.Label(
        label=text,
        xalign=0,
        wrap=True,
        wrap_mode=Pango.WrapMode.WORD_CHAR,
        max_width_chars=1,
        hexpand=True,
        **properties,
    )
    for name in classes:
        widget.add_css_class(name)
    return widget


def button(text: str, clicked, primary: bool = False) -> Gtk.Button:
    widget = Gtk.Button(label=text, valign=Gtk.Align.CENTER)
    widget.add_css_class("otter-button")
    if primary:
        widget.add_css_class("primary")
    widget.connect("clicked", lambda _widget: clicked())
    return widget


def name(widget: Gtk.Widget, text: str) -> Gtk.Widget:
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])
    return widget


def line() -> Gtk.Widget:
    widget = Gtk.Box()
    widget.add_css_class("otter-line")
    return widget


class SettingRow(Gtk.Box):
    """One setting: its name, an optional line that says a state or what to do, and its control if it has one."""

    def __init__(
        self, text: str, control: Gtk.Widget | None = None, note: str = "", problem: bool = False
    ):
        super().__init__(spacing=16, margin_top=12, margin_bottom=12)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        words.append(label(text))
        self.note = label("", "otter-problem" if problem else "otter-small")
        words.append(self.note)
        self.append(words)
        if control:
            control.set_valign(Gtk.Align.CENTER)
            self.append(control)
        self.set_note(note)

    def set_note(self, note: str) -> None:
        self.note.set_text(note)
        self.note.set_visible(bool(note))


class Choice(Gtk.Box):
    """Picks one of two or three options. For more, use a dropdown."""

    def __init__(self, text: str, options: list[tuple], picked):
        super().__init__(accessible_role=Gtk.AccessibleRole.GROUP)
        self.add_css_class("otter-choice")
        name(self, text)
        self.picked = picked
        self.updating = False
        self.buttons = {}
        first = None
        for value, title in options:
            widget = Gtk.ToggleButton(label=title, group=first)
            first = first or widget
            widget.connect("toggled", self._toggled, value)
            self.buttons[value] = widget
            self.append(widget)

    def select(self, value) -> None:
        """None leaves every option unpicked."""
        self.updating = True
        for option, widget in self.buttons.items():
            widget.set_active(option == value)
        self.updating = False

    def _toggled(self, widget: Gtk.ToggleButton, value) -> None:
        if widget.get_active() and not self.updating:
            self.picked(value)
