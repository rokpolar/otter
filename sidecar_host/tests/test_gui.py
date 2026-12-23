import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

WIFI = {
    "enabled": True,
    "interface": "",
    "interfaces": ["wlan0"],
    "addresses": ["192.168.0.7"],
    "port": 27184,
    "problem": "",
    "peers": [{"id": "a", "label": "Tab"}],
    "pending": "",
    "approval": "",
    "invitation": "",
    "pin_code": "",
    "expires": 0,
    "activePeer": "a",
    "temporary": False,
    "usbToken": "",
    "usb": "",
}
VIDEO = {"width": 1920, "height": 1200, "bitrate": 18, "measuredFps": 60}
EVENTS = (
    {"state": "waiting", "detail": "", "active": True},
    {"state": "preparing", "detail": "", "active": True},
    {"state": "streaming", "detail": "", "active": True, **VIDEO},
    {"state": "error", "detail": "", "active": True},
    {"state": "paused", "detail": "", "active": False},
    {"state": "error", "detail": "", "active": False},
)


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
            resolution = page.open_settings().resolution
            try:
                context = GLib.MainContext.default()
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    while context.pending():
                        context.iteration(False)
                    for widget in descendants(resolution):
                        if (
                            isinstance(widget, Gtk.Label)
                            and widget.get_text() == "1920 long side"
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
        from gi.repository import Adw, GLib, Gtk
        from otter.ui.sidecar_page import SidecarPage

        Adw.init()
        application = Adw.Application(application_id="com.rokpolar.otter.SidecarSmoke")
        application.register()
        page = SidecarPage()
        window = Adw.ApplicationWindow(
            application=application, default_width=900, default_height=700
        )
        try:
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            content.append(page)
            window.set_content(content)
            window.present()
            context = GLib.MainContext.default()
            while context.pending():
                context.iteration(False)
            page.mode.buttons["mirror"].set_active(True)
            self.assertEqual(page.session.options.mode, "mirror")
            self._priorities(page)
            page.desk.arrange("extend", "left")
            self.assertTrue(page.mode.buttons["extend"].get_active())
            self.assertEqual(page.session.options.position, "left")
            settings = page.open_settings()
            self.assertEqual(len(settings.resolution.values), 6)
            self._pick_language(settings)
            settings.close()
            self.assertIsNone(page.settings)
            for wifi in (WIFI, WIFI | {"invitation": "otter-pair:x", "pin_code": "482917"}):
                page.session._apply({"state": "wifi", "wifi": wifi})
            for status in (*EVENTS, EVENTS[0]):
                page.session._apply(status)
                while context.pending():
                    context.iteration(False)
            self._camera_states(page)
            self._mic_states(page)
            self.assertTrue(page.diagnostics_text().startswith("Otter host diagnostics"))
        finally:
            page.close()
            page.controller.thread.join(timeout=2)
            window.destroy()
        self.assertFalse(page.controller.thread.is_alive())

    def _pick_language(self, settings):
        from otter_sidecar.i18n import current_language, detect_language, set_language

        self.addCleanup(set_language, detect_language())
        self.assertEqual(len(settings.language.values), 11)
        self.assertFalse(settings.language_row.note.get_visible())
        other = "ja" if current_language() != "ja" else "ko"
        settings.language.set_selected(settings.language.values.index(other))
        self.assertEqual(settings.session.store.load_language(), other)
        self.assertTrue(settings.language_row.note.get_visible())
        settings.language.set_selected(0)
        self.assertEqual(settings.session.store.load_language(), "")
        self.assertFalse(settings.language_row.note.get_visible())

    def _priorities(self, page):
        buttons = page.priority.buttons
        for bitrate, widget in buttons.items():
            page.lower.emit("clicked")
            options = page.session.options
            self.assertEqual((options.bitrate, options.fps), (4, 30))
            self.assertFalse(any(button.get_active() for button in buttons.values()))
            widget.emit("clicked")
            options = page.session.options
            self.assertEqual((options.bitrate, options.fps), (bitrate, 0))
            self.assertTrue(widget.get_active())

    def _camera_states(self, page):
        from otter.camera import CameraSetup, Setup

        active = {"device": "Otter Camera", "width": 1280, "height": 720, "fps": 30}
        page.session._apply(EVENTS[2])
        page.session._apply({"state": "camera", "camera": active | {"state": "active"}})
        self.assertTrue(page.camera.get_visible())
        self.assertIn("1280×720", page.camera.get_text())
        page.session._apply({"state": "camera", "camera": {}})
        self.assertFalse(page.camera.get_visible())
        for state in Setup:
            with (
                patch("otter.camera.inspect", return_value=CameraSetup(state, "Otter Camera")),
                patch("otter.session.run_helper") as run,
            ):
                settings = page.open_settings()
                self.assertEqual(settings.prepare.get_visible(), state != Setup.READY)
                self.assertTrue(settings.prepare_row.note.get_text())
                settings.close()
                run.assert_not_called()  # Looking never asks for an administrator.

    def _mic_states(self, page):
        from otter.mic import Setup

        page.session._apply(EVENTS[2])
        mic = {"device": "Otter Microphone", "state": "active"}
        page.session._apply({"state": "mic", "mic": mic})
        self.assertIn("Otter Microphone", page.mic.get_text())
        self.assertTrue(page.mic.get_visible())
        page.session._apply(EVENTS[0])  # Not connected any more.
        self.assertFalse(page.mic.get_visible())
        page.session._apply({"state": "mic", "mic": {}})
        for state in Setup:
            with patch("otter.mic.inspect", return_value=state):
                settings = page.open_settings()
                self.assertTrue(settings.mic_row.note.get_text())
                settings.close()
