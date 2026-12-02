"""Native GTK shell for the same USB host and settings used by Windows."""

import json
import os
import subprocess
import threading
from pathlib import Path

from gi.repository import Adw, GLib, Gtk
from otter_sidecar.i18n import _
from otter_sidecar.model import Options
from otter_sidecar.session import HostController


class SidecarPage(Gtk.ScrolledWindow):
    def __init__(self):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.ready, self.active, self.debounce, self.closed = False, False, 0, False
        config = Path(GLib.get_user_config_dir())
        # OTTER_CONFIG_DIR keeps tests away from the user's real settings.
        override = os.environ.get("OTTER_CONFIG_DIR")
        self.settings_path = (Path(override) if override else config / "otter") / "sidecar.json"
        # Settings saved before the app was renamed from MyApp; read once, then saved under otter.
        self.legacy_settings_path = (
            self.settings_path if override else config / "myapp" / "sidecar.json"
        )
        self.controller = HostController(lambda event: GLib.idle_add(self._apply, event))
        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=24,
            margin_top=24,
            margin_bottom=24,
            margin_start=24,
            margin_end=24,
        )
        title = Gtk.Label(label=_("Sidecar"), xalign=0)
        title.add_css_class("title-1")
        content.append(title)
        status = Adw.PreferencesGroup(title=_("Connection"))
        self.status_row = Adw.ActionRow(
            title=_("Paused"), subtitle=_("Resume to find your tablet automatically.")
        )
        self.status_row.set_subtitle_lines(0)
        self.spinner = Gtk.Spinner(valign=Gtk.Align.CENTER)
        self.status_row.add_prefix(self.spinner)
        self.toggle = Gtk.Button(label=_("Resume"), valign=Gtk.Align.CENTER)
        self.toggle.add_css_class("suggested-action")
        self.toggle.connect("clicked", self._toggle)
        self.status_row.add_suffix(self.toggle)
        status.add(self.status_row)
        self.stats = Adw.ActionRow(title=_("Video"), visible=False)
        status.add(self.stats)
        content.append(status)
        links = Gtk.Box(spacing=8)
        settings = Gtk.Button(label=_("Open display settings"))
        settings.connect("clicked", self._open_settings)
        links.append(settings)
        self.copy_diagnostics = Gtk.Button(label=_("Copy diagnostics"))
        self.copy_diagnostics.set_tooltip_text(
            _(
                "Copies the system version, settings and recent connection events to the clipboard. Nothing is sent."
            )
        )
        self.copy_diagnostics.connect("clicked", self._copy_diagnostics)
        links.append(self.copy_diagnostics)
        content.append(links)
        displays = Adw.PreferencesGroup(title=_("Display"))
        self.mode = self._combo(
            displays, _("Screen mode"), [_("Extend"), _("Mirror")], ["extend", "mirror"]
        )
        self.mode_hint = Gtk.Label(xalign=0, wrap=True)
        self.mode_hint.add_css_class("dim-label")
        displays.set_description(
            _("Use the tablet as a second screen or show the computer's main screen.")
        )
        self.position = self._combo(
            displays,
            _("Tablet position"),
            [
                _("Left of the computer"),
                _("Right of the computer"),
                _("Above the computer"),
                _("Below the computer"),
            ],
            ["left", "right", "above", "below"],
        )
        self.position.set_selected(1)
        content.append(displays)
        content.append(self.mode_hint)
        quality = Adw.PreferencesGroup(
            title=_("Quality"), description=_("Changes close the current connection and reconnect.")
        )
        self.resolution = self._combo(
            quality,
            _("Resolution"),
            [
                _("1920 long side (device ratio)"),
                _("Follow tablet"),
                "1920 × 1200",
                "1600 × 1000",
                "1280 × 800",
            ],
            ["fit1920", "followTablet", "1920x1200", "1600x1000", "1280x800"],
        )
        self.fps = self._combo(
            quality, _("Frame rate"), [_("Follow tablet"), "60 fps", "30 fps"], [0, 60, 30]
        )
        self.bitrate = self._combo(
            quality,
            _("Bitrate"),
            [_("Follow tablet"), "8 Mbps", "18 Mbps", "30 Mbps"],
            [0, 8, 18, 30],
        )
        content.append(quality)
        transport = Adw.PreferencesGroup(
            title=_("Connection method"),
            description=_(
                "The Ubuntu host uses ADB. Turn on USB debugging in the tablet's developer options."
            ),
        )
        transport.add(Adw.ActionRow(title=_("USB connection"), subtitle=_("ADB · USB debugging")))
        self.input_enabled = Adw.SwitchRow(
            title=_("Use touch and pen as a pointer"),
            subtitle=_("Pressure and tilt are supported on Mac."),
            active=True,
        )
        self.input_enabled.connect("notify::active", self._changed)
        transport.add(self.input_enabled)
        content.append(transport)
        help_group = Adw.PreferencesGroup()
        help_row = Adw.ExpanderRow(title=_("How to connect a tablet"))
        help_row.add_row(
            Adw.ActionRow(
                title=_("1. Install the required packages"),
                subtitle="adb, python3-gi, gir1.2-gstreamer-1.0, gstreamer1.0-pipewire, gstreamer1.0-plugins-base/good/bad/ugly, gstreamer1.0-x",
            )
        )
        help_row.add_row(
            Adw.ActionRow(
                title=_("2. Connect the Android tablet"),
                subtitle=_(
                    "Connect one tablet over USB, allow debugging, then open Otter's sidecar screen."
                ),
            )
        )
        help_row.add_row(
            Adw.ActionRow(
                title=_("3. Resume"),
                subtitle=_(
                    "GNOME Wayland creates the extended screen itself. X11 needs a preconfigured VIRTUAL/DUMMY output."
                ),
            )
        )
        help_row.add_row(
            Adw.ActionRow(
                title=_("Permissions and compatibility"),
                subtitle=_(
                    "The system's screen-sharing indicator stays on. Ended sharing, denied permissions and unsupported setups appear under Connection."
                ),
            )
        )
        help_group.add(help_row)
        content.append(help_group)
        clamp = Adw.Clamp(maximum_size=780, tightening_threshold=560)
        clamp.set_child(content)
        self.set_child(clamp)
        self._load()
        self.ready = True
        self._update_mode()

    def _combo(self, group, title, labels, values):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(labels))
        row.values = values
        row.connect("notify::selected", self._changed)
        group.add(row)
        return row

    def _options(self):
        return Options(
            mode=self.mode.values[self.mode.get_selected()],
            position=self.position.values[self.position.get_selected()],
            resolution=self.resolution.values[self.resolution.get_selected()],
            fps=self.fps.values[self.fps.get_selected()],
            bitrate=self.bitrate.values[self.bitrate.get_selected()],
            input_enabled=self.input_enabled.get_active(),
        )

    def _load(self):
        try:
            path = self.settings_path
            if not path.exists() and self.legacy_settings_path.exists():
                path = self.legacy_settings_path
            values = Options.parse(json.loads(path.read_text()))
            for key in ("mode", "position", "resolution", "fps", "bitrate"):
                row, value = getattr(self, key), getattr(values, key)
                row.set_selected(row.values.index(value))
            self.input_enabled.set_active(values.input_enabled)
        except (OSError, ValueError, TypeError):
            pass

    def _changed(self, *_args):
        if not self.ready or self.closed:
            return
        self._update_mode()
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.settings_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._options().__dict__, ensure_ascii=False))
            temporary.replace(self.settings_path)
        except OSError:
            self.status_row.set_subtitle(
                _("Couldn't save the settings. They apply to this connection.")
            )
        if self.active:
            self.status_row.set_title(_("Preparing screen sharing"))
            self.status_row.set_subtitle(_("Applying display settings…"))
            self.spinner.start()
            if self.debounce:
                GLib.source_remove(self.debounce)
            self.debounce = GLib.timeout_add(350, self._restart)

    def _update_mode(self):
        extend = self.mode.values[self.mode.get_selected()] == "extend"
        self.position.set_visible(extend)
        self.mode_hint.set_text(
            _(
                "On GNOME Wayland, a virtual monitor is created and removed when the connection ends."
            )
            if extend
            else _("Shows the computer's main screen on the tablet.")
        )

    def _restart(self):
        self.debounce = 0
        if self.active and not self.closed:
            self.controller.start(self._options())
        return GLib.SOURCE_REMOVE

    def _toggle(self, _button):
        if self.debounce:
            GLib.source_remove(self.debounce)
            self.debounce = 0
        self.active = not self.active
        if self.active:
            self.controller.start(self._options())
        else:
            self.controller.pause()

    def _apply(self, event):
        if self.closed:
            return GLib.SOURCE_REMOVE
        self.active = event.get("active", self.active)
        self.status_row.set_title(event["title"])
        self.status_row.set_subtitle(event["detail"])
        self.toggle.set_label(_("Pause") if self.active else _("Resume"))
        self.spinner.set_spinning(event["state"] == "preparing")
        self.stats.set_visible(event.get("width", 0) > 0)
        if event.get("width", 0) > 0:
            self.stats.set_subtitle(
                f"{event['width']} × {event['height']} · {event['measuredFps']} fps · {event['bitrate']} Mbps"
            )
        return GLib.SOURCE_REMOVE

    def diagnostics_text(self):
        return self.controller.diagnostics(self._options())

    def _copy_diagnostics(self, button):
        button.get_clipboard().set(self.diagnostics_text())
        button.set_label(_("Copied"))

    def _open_settings(self, _button):
        try:
            subprocess.Popen(
                ["gnome-control-center", "display"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self.status_row.set_subtitle(
                _("Couldn't open display settings. Open them from System Settings.")
            )

    def close(self, application=None):
        self.closed = True
        if self.debounce:
            GLib.source_remove(self.debounce)
        self.controller.close(wait=False)
        if application:
            # Keep GLib alive until the worker has restored the display layout.
            application.hold()

            def finish():
                self.controller.thread.join(timeout=15)

                def release():
                    application.release()
                    return GLib.SOURCE_REMOVE

                GLib.idle_add(release)

            threading.Thread(target=finish, daemon=True).start()
