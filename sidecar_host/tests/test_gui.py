import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch


@unittest.skipUnless(
    sys.platform.startswith("linux") and os.environ.get("DISPLAY"), "GTK/Xvfb smoke test"
)
class GtkTests(unittest.TestCase):
    def test_desktop_entry_matches_application_id(self):
        from otter import app

        with patch.object(app.SidecarApplication, "run", autospec=True) as run:
            app.main()

        application = run.call_args.args[0]
        desktop_name = f"{application.get_application_id()}.desktop"
        linux = Path(app.__file__).resolve().parents[1]
        self.assertTrue((linux / "data" / desktop_name).is_file(), desktop_name)

    def test_default_window_shows_full_resolution_value(self):
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import GLib, Gtk
        from otter.app import SidecarApplication
        from otter_sidecar.i18n import detect_language, set_language

        def descendants(widget):
            yield widget
            child = widget.get_first_child()
            while child:
                yield from descendants(child)
                child = child.get_next_sibling()

        set_language("en")
        self.addCleanup(set_language, detect_language())
        with (
            tempfile.TemporaryDirectory() as scratch,
            patch.dict(os.environ, {"OTTER_CONFIG_DIR": scratch}),
        ):
            application = SidecarApplication(application_id="com.rokpolar.otter.ResolutionSmoke")
            application.register()
            application.activate()
            window = application.get_active_window()
            page = window.get_content().get_last_child()
            try:
                context = GLib.MainContext.default()
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    while context.pending():
                        context.iteration(False)
                    for widget in descendants(page.resolution):
                        if (
                            isinstance(widget, Gtk.Label)
                            and widget.get_text() == "1920 long side (device ratio)"
                            and widget.get_mapped()
                            and widget.get_width() > 0
                        ):
                            self.assertFalse(widget.get_layout().is_ellipsized())
                            return
                    time.sleep(0.01)
                self.fail("The selected resolution label was not laid out")
            finally:
                window.close()
                page.controller.thread.join(timeout=2)

    def test_native_sidecar_page_constructs_and_switches_mode(self):
        # Mode switches save settings at once; keep them out of the developer's real config.
        real = (
            Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "otter/sidecar.json"
        )
        before = real.read_bytes() if real.exists() else None
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        with patch.dict(os.environ, {"OTTER_CONFIG_DIR": scratch.name}):
            self._switch_modes()
        self.assertTrue((Path(scratch.name) / "sidecar.json").exists())
        self.assertEqual(real.read_bytes() if real.exists() else None, before)

    def _switch_modes(self):
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, GLib
        from otter.ui.sidecar_page import SidecarPage

        Adw.init()
        application = Adw.Application(application_id="com.rokpolar.otter.SidecarSmoke")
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
            self.assertEqual(len(page.resolution.values), 5)
            self.assertEqual(page._options().mode, "extend")
            self.assertTrue(page.diagnostics_text().startswith("Otter host diagnostics"))
        finally:
            page.close()
            page.controller.thread.join(timeout=2)
            window.destroy()
        self.assertFalse(page.controller.thread.is_alive())
