"""Native GTK shell for the same USB host and settings used by Windows."""

import subprocess
import threading

from gi.repository import Adw, GLib, Gtk, Pango
from otter_sidecar.application.controller import HostController
from otter_sidecar.domain.model import Options, TransportConfig
from otter_sidecar.i18n import _

from ..packages import INSTALL_COMMAND
from ..settings import SidecarSettingsStore
from .theme import apply_studio_theme
from .wifi import WifiPanel


class SidecarPage(Gtk.ScrolledWindow):
    """Main Otter Studio page controlling the sidecar host session."""

    def __init__(self):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        apply_studio_theme()
        self.ready = False
        self.active = False
        self.debounce = 0
        self.closed = False
        self.store = SidecarSettingsStore()
        self.controller = HostController(lambda event: GLib.idle_add(self._apply, event))

        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=20,
            margin_top=12,
            margin_bottom=28,
            margin_start=24,
            margin_end=24,
        )
        content.append(self._build_brand_header())
        content.append(self._build_connection_group())
        content.append(self._build_action_buttons())
        content.append(self._build_display_group())
        content.append(self.mode_hint)
        content.append(self._build_quality_group())
        content.append(self._build_transport_group())
        self.wifi = WifiPanel(self.controller.wifi_command, self._lower)
        content.append(self.wifi)
        content.append(self._build_help_group())

        clamp = Adw.Clamp(maximum_size=800, tightening_threshold=580)
        clamp.set_child(content)
        self.set_child(clamp)

        self._load()
        self.ready = True
        self._update_mode()

    def _build_brand_header(self) -> Gtk.Box:
        header = Gtk.Box(spacing=12, valign=Gtk.Align.CENTER)
        mark = Gtk.Label(label="O", halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        mark.add_css_class("otter-brand-mark")
        header.append(mark)
        brand = Gtk.Label(label="Otter", xalign=0)
        brand.add_css_class("title-1")
        header.append(brand)
        pill = Gtk.Label(label=_("Sidecar"), valign=Gtk.Align.CENTER)
        pill.add_css_class("otter-brand-pill")
        header.append(pill)
        return header

    def _build_connection_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(title=_("Connection"))
        group.add_css_class("otter-hero-card")
        self.status_row = Adw.ActionRow(
            title=_("Paused"), subtitle=_("Resume to find your tablet automatically.")
        )
        self.status_row.set_subtitle_lines(0)
        self.spinner = Gtk.Spinner(valign=Gtk.Align.CENTER)
        self.status_row.add_prefix(self.spinner)
        self.toggle = Gtk.Button(label=_("Resume"), valign=Gtk.Align.CENTER)
        self.toggle.add_css_class("suggested-action")
        self.toggle.add_css_class("pill")
        self.toggle.connect("clicked", self._toggle)
        self.status_row.add_suffix(self.toggle)
        group.add(self.status_row)
        self.stats = Adw.ActionRow(title=_("Video"), visible=False)
        self.stats.add_css_class("monospace")
        group.add(self.stats)
        return group

    def _build_action_buttons(self) -> Gtk.Box:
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
        return links

    def _build_display_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title=_("Display"),
            description=_("Use the tablet as a second screen or show the computer's main screen."),
        )
        self.mode = self._combo(
            group, _("Screen mode"), [_("Extend"), _("Mirror")], ["extend", "mirror"]
        )
        self.mode_hint = Gtk.Label(xalign=0, wrap=True)
        self.mode_hint.add_css_class("dim-label")
        self.position = self._combo(
            group,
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
        return group

    def _build_quality_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title=_("Quality"), description=_("Changes close the current connection and reconnect.")
        )
        self.resolution = self._combo(
            group,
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
        # Keep the built-in dropdown rows when changing the selected value's layout.
        self.resolution.set_list_factory(self.resolution.get_factory())
        value_factory = Gtk.SignalListItemFactory()
        value_factory.connect(
            "setup",
            lambda _factory, item: item.set_child(Gtk.Label(ellipsize=Pango.EllipsizeMode.END)),
        )
        value_factory.connect(
            "bind", lambda _factory, item: item.get_child().set_text(item.get_item().get_string())
        )
        self.resolution.set_factory(value_factory)
        self.fps = self._combo(
            group, _("Frame rate"), [_("Follow tablet"), "60 fps", "30 fps"], [0, 60, 30]
        )
        self.bitrate = self._combo(
            group,
            _("Bitrate"),
            [_("Follow tablet"), "8 Mbps", "18 Mbps", "30 Mbps", "4 Mbps"],
            [0, 8, 18, 30, 4],
        )
        return group

    def _build_transport_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title=_("Connection method"),
            description=_(
                "USB connections use ADB. Turn on USB debugging in the tablet's developer options."
            ),
        )
        group.add(Adw.ActionRow(title=_("USB connection"), subtitle=_("ADB · USB debugging")))
        self.use_wifi = Adw.SwitchRow(title=_("Use Wi-Fi for video"))
        self.use_wifi.connect("notify::active", self._changed)
        group.add(self.use_wifi)
        self.input_enabled = Adw.SwitchRow(
            title=_("Use touch and pen as a pointer"),
            subtitle=_("Pressure and tilt are supported on Mac."),
            active=True,
        )
        self.input_enabled.connect("notify::active", self._changed)
        group.add(self.input_enabled)
        return group

    def _build_help_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup()
        expander = Adw.ExpanderRow(title=_("How to connect a tablet"))
        expander.add_row(
            Adw.ActionRow(
                title=_("1. Install the required packages"),
                subtitle=_("The .deb installs these for you. From source, run:")
                + "\n"
                + INSTALL_COMMAND,
                subtitle_selectable=True,
            )
        )
        expander.add_row(
            Adw.ActionRow(
                title=_("2. Connect the Android tablet"),
                subtitle=_(
                    "Connect one tablet over USB, allow debugging, then open Otter's sidecar screen."
                ),
            )
        )
        expander.add_row(
            Adw.ActionRow(
                title=_("3. Resume"),
                subtitle=_(
                    "GNOME Wayland creates the extended screen itself. X11 needs a preconfigured VIRTUAL/DUMMY output."
                ),
            )
        )
        expander.add_row(
            Adw.ActionRow(
                title=_("Permissions and compatibility"),
                subtitle=_(
                    "The system's screen-sharing indicator stays on. Ended sharing, denied permissions and unsupported setups appear under Connection."
                ),
            )
        )
        group.add(expander)
        return group

    def _combo(self, group: Adw.PreferencesGroup, title: str, labels: list[str], values: list):
        row = Adw.ComboRow(title=title, model=Gtk.StringList.new(labels))
        row.values = values
        row.connect("notify::selected", self._changed)
        group.add(row)
        return row

    def _options(self) -> Options:
        return Options(
            mode=self.mode.values[self.mode.get_selected()],
            position=self.position.values[self.position.get_selected()],
            resolution=self.resolution.values[self.resolution.get_selected()],
            fps=self.fps.values[self.fps.get_selected()],
            bitrate=self.bitrate.values[self.bitrate.get_selected()],
            input_enabled=self.input_enabled.get_active(),
            transport=TransportConfig("wifi" if self.use_wifi.get_active() else "usb"),
        )

    def _load(self) -> None:
        loaded = self.store.load()
        if not loaded:
            return
        for key in ("mode", "position", "resolution", "fps", "bitrate"):
            row, value = getattr(self, key), getattr(loaded, key)
            row.set_selected(row.values.index(value))
        self.input_enabled.set_active(loaded.input_enabled)
        self.use_wifi.set_active(loaded.transport.is_wifi)

    def _changed(self, *_args) -> None:
        if not self.ready or self.closed:
            return
        self._update_mode()
        try:
            self.store.save(self._options())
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

    def _update_mode(self) -> None:
        extend = self.mode.values[self.mode.get_selected()] == "extend"
        self.position.set_visible(extend)
        self.mode_hint.set_text(
            _(
                "On GNOME Wayland, a virtual monitor is created and removed when the connection ends."
            )
            if extend
            else _("Shows the computer's main screen on the tablet.")
        )

    def _restart(self) -> bool:
        self.debounce = 0
        if self.active and not self.closed:
            self.controller.start(self._options())
        return GLib.SOURCE_REMOVE

    def _toggle(self, _button) -> None:
        if self.debounce:
            GLib.source_remove(self.debounce)
            self.debounce = 0
        self.active = not self.active
        if self.active:
            self.controller.start(self._options())
        else:
            self.controller.pause()

    def _lower(self, button):
        self.fps.set_selected(self.fps.values.index(30))
        self.bitrate.set_selected(self.bitrate.values.index(4))

    def _apply(self, event: dict) -> bool:
        if self.closed:
            return GLib.SOURCE_REMOVE
        if event.get("wifi") is not None:
            self.wifi.apply(event["wifi"])
            return GLib.SOURCE_REMOVE
        self.wifi.lower.set_visible(bool(event.get("congested") and event.get("bitrate", 0) > 4))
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

    def diagnostics_text(self) -> str:
        return self.controller.diagnostics(self._options())

    def _copy_diagnostics(self, button: Gtk.Button) -> None:
        button.get_clipboard().set(self.diagnostics_text())
        button.set_label(_("Copied"))

    def _open_settings(self, _button) -> None:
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

    def close(self, application=None) -> None:
        self.closed = True
        if self.debounce:
            GLib.source_remove(self.debounce)
        self.controller.close(wait=False)
        if application:
            # Keep GLib alive until the worker has restored the display layout.
            application.hold()

            def finish() -> None:
                self.controller.thread.join(timeout=15)

                def release() -> bool:
                    application.release()
                    return GLib.SOURCE_REMOVE

                GLib.idle_add(release)

            threading.Thread(target=finish, daemon=True).start()
