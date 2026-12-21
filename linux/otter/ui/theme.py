"""Otter Studio GTK 4 / libadwaita theme anchored on the brand teal (#1A8299)."""

from gi.repository import Gdk, Gtk

STUDIO_CSS = """
@define-color accent_bg_color #0e748a;
@define-color accent_color #0e748a;
@define-color accent_fg_color #ffffff;

.otter-brand-mark {
  background: linear-gradient(135deg, #1a8299, #0e748a);
  color: #ffffff;
  border-radius: 10px;
  font-weight: 800;
  font-size: 18px;
  min-width: 36px;
  min-height: 36px;
}

.otter-brand-pill {
  background-color: alpha(#0e748a, 0.14);
  color: @accent_color;
  border: 1px solid alpha(#0e748a, 0.35);
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
  font-weight: 700;
}

.otter-hero-card {
  border-radius: 16px;
  border: 1px solid alpha(#0e748a, 0.35);
  padding: 6px;
}

.otter-address-pill {
  background-color: alpha(#0e748a, 0.12);
  color: @accent_color;
  border: 1px solid alpha(#0e748a, 0.32);
  border-radius: 10px;
  padding: 8px 12px;
  font-family: monospace;
  font-weight: 700;
}

.otter-pin-box {
  background-color: alpha(#0e748a, 0.10);
  border: 1px solid alpha(#0e748a, 0.35);
  border-radius: 12px;
  padding: 12px 16px;
  color: @accent_color;
  letter-spacing: 3px;
}

.otter-qr-frame {
  background-color: #ffffff;
  border: 1px solid alpha(currentColor, 0.14);
  border-radius: 12px;
  padding: 10px;
}

.otter-approval-card {
  background-color: alpha(#0e748a, 0.12);
  border: 1.5px solid @accent_color;
  border-radius: 12px;
  padding: 12px;
}
"""

_INSTALLED = False


def apply_studio_theme() -> None:
    """Attach the Otter Studio stylesheet once per display."""
    global _INSTALLED
    if _INSTALLED:
        return
    display = Gdk.Display.get_default()
    if display is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(STUDIO_CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_display(
        display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    _INSTALLED = True
