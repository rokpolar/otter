import os
import sys
import tempfile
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
