import sys

import gi

gi.require_version("Adw", "1")
gi.require_version("Gtk", "4.0")
from gi.repository import Adw, Gtk

from .features.sidecar import SidecarPage


class SidecarApplication(Adw.Application):
    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            page = SidecarPage()
            window = Adw.ApplicationWindow(
                application=self, title="Otter", default_width=720, default_height=740
            )
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            content.append(Adw.HeaderBar())
            content.append(page)
            window.set_content(content)
            window.connect("close-request", lambda _window: page.close(self))
        window.present()


def main(args=None):
    app = SidecarApplication(application_id="com.rokpolar.myapp")
    return app.run([sys.argv[0], *(args or [])])
