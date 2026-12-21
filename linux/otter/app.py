import sys

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from .ui.sidecar_page import SidecarPage
from .ui.theme import apply_studio_theme


class SidecarApplication(Adw.Application):
    def do_activate(self):
        apply_studio_theme()
        window = self.get_active_window()
        if window is None:
            page = SidecarPage()
            window = Adw.ApplicationWindow(
                application=self, title="Otter", default_width=820, default_height=760
            )
            header = Adw.HeaderBar()
            header.add_css_class("flat")
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            content.append(header)
            content.append(page)
            window.set_content(content)
            window.connect("close-request", lambda _window: page.close(self))
        window.present()


def main(args=None):
    app = SidecarApplication(application_id="com.rokpolar.otter")
    return app.run([sys.argv[0], *(args or [])])
