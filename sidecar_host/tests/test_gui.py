import os
import sys
import unittest


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.environ.get("DISPLAY"), "GTK/Xvfb smoke test"
)
class GtkTests(unittest.TestCase):
    def test_native_sidecar_page_constructs_and_switches_mode(self):
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, GLib
        from myapp.features.sidecar import SidecarPage

        Adw.init()
        application = Adw.Application(application_id="com.rokpolar.myapp.SidecarSmoke")
        application.register()
        page = SidecarPage()
        window = Adw.ApplicationWindow(
            application=application, default_width=900, default_height=700
        )
        try:
            window.set_content(page)
            window.present()
            context = GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            page.mode.set_selected(1)
            self.assertFalse(page.position.get_visible())
            page.mode.set_selected(0)
            self.assertTrue(page.position.get_visible())
            self.assertEqual(len(page.resolution.values), 4)
            self.assertEqual(page._options().mode, "extend")
        finally:
            page.close()
            page.controller.thread.join(timeout=2)
            window.destroy()
        self.assertFalse(page.controller.thread.is_alive())
