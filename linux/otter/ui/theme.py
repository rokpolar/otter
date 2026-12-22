"""Otter's colors and GTK styles. The colors say whose screen it is, not how the connection is
doing: foam is the computer, kelp is the tablet."""

from gi.repository import Adw, Gdk, Gtk

DAY = {
    "ground": "#ffffff",
    "surface": "#eff3f1",
    "ink": "#10201f",
    "ink_muted": "#4e605c",
    "line": "#d5ddda",
    "line_strong": "#748580",
    "water": "#0e4f55",
    "water_deep": "#0a4147",
    "on_water": "#f3faf8",
    "foam": "#cde6e2",
    "on_foam": "#0f3236",
    "kelp": "#ebcb45",
    "on_kelp": "#1e1b06",
    "river": "#0e6670",
    "on_river": "#ffffff",
    "urchin": "#ad3325",
    "urchin_on_water": "#ffa695",
    "focus": "#0e6670",
}
NIGHT = DAY | {
    "ground": "#0d1615",
    "surface": "#1a2726",
    "ink": "#eaf2f0",
    "ink_muted": "#9fb3af",
    "line": "#2b3b39",
    "line_strong": "#738985",
    "water": "#0f444a",
    "water_deep": "#0b373c",
    "foam": "#bcdad6",
    "kelp": "#e3c23c",
    "river": "#62c5cd",
    "on_river": "#05282b",
    "urchin": "#ff9683",
    "focus": "#ebcb45",
}

# Sizes are in pt so they follow the system's text scaling: 11.25pt is 15px at 100%.
CSS = """
.otter { background: @ot_ground; color: @ot_ink; font-size: 11.25pt; }
.otter headerbar { background: @ot_ground; color: @ot_ink; box-shadow: none; }
.otter-status { font-size: 19.5pt; font-weight: 600; }
.otter-heading { font-size: 12.75pt; font-weight: 600; }
.otter-muted { color: @ot_ink_muted; }
.otter-small { color: @ot_ink_muted; font-size: 9.75pt; font-feature-settings: "tnum"; }
.otter-problem { color: @ot_urchin; font-size: 9.75pt; }
.otter-line { background: @ot_line; min-height: 1px; }

.otter-water { background: @ot_water; color: @ot_on_water; }
.otter-code { font-size: 48pt; font-weight: 600; font-feature-settings: "tnum"; }
.otter-qr { background: #ffffff; border-radius: 9px; }

button.otter-button {
  background: none; box-shadow: none; color: @ot_ink;
  border: 1px solid @ot_line_strong; border-radius: 9px;
  min-height: 34px; padding: 0 16px; font-weight: 600;
}
button.otter-button:hover { background: @ot_surface; }
button.otter-button.primary { background: @ot_river; color: @ot_on_river; border-color: transparent; }
button.otter-button.primary:hover { background: mix(@ot_river, #000000, 0.14); }
button.otter-button:focus-visible, .otter-choice button:focus-visible {
  outline: 2px solid @ot_focus; outline-offset: 2px;
}
button.otter-on-water {
  background: none; box-shadow: none; color: @ot_on_water; border-radius: 9px;
  min-height: 36px; padding: 0 10px; font-size: 9.75pt; font-weight: 600;
}
button.otter-on-water:hover { background: @ot_water_deep; }
button.otter-on-water:focus-visible { outline: 2px solid @ot_on_water; outline-offset: -2px; }

.otter-choice { background: @ot_surface; border-radius: 9px; padding: 3px; }
.otter-choice button {
  background: none; box-shadow: none; color: @ot_ink_muted;
  border: 1px solid transparent; border-radius: 6px;
  min-height: 30px; padding: 0 16px; font-size: 10.5pt; font-weight: 600;
}
.otter-choice button:hover { color: @ot_ink; }
.otter-choice button:checked { background: @ot_ground; color: @ot_ink; border-color: @ot_line_strong; }

.otter switch:checked { background: @ot_river; }
.otter dropdown > button {
  background: @ot_ground; box-shadow: none; color: @ot_ink;
  border: 1px solid @ot_line_strong; border-radius: 9px;
}
"""

_provider: Gtk.CssProvider | None = None


def colors() -> dict[str, str]:
    return NIGHT if Adw.StyleManager.get_default().get_dark() else DAY


def rgb(name: str) -> tuple[float, float, float]:
    value = colors()[name]
    return tuple(int(value[start : start + 2], 16) / 255 for start in (1, 3, 5))


def stylesheet() -> str:
    names = "\n".join(f"@define-color ot_{name} {value};" for name, value in colors().items())
    return names + CSS


def apply_theme() -> None:
    """Attach the stylesheet once and keep it in step with the system's light or dark style."""
    global _provider
    display = Gdk.Display.get_default()
    if _provider or display is None:
        return
    provider = _provider = Gtk.CssProvider()

    def load(*_args) -> None:
        provider.load_from_data(stylesheet().encode())

    load()
    Adw.StyleManager.get_default().connect("notify::dark", load)
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
