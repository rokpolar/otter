"""Everything that isn't changed every day, on one page. Tablet names are plain labels, never Pango
markup."""

import subprocess

from gi.repository import Adw, Gtk
from otter_sidecar.i18n import LANGUAGE_NAMES, _

from .. import camera, mic
from ..packages import INSTALL_COMMAND
from .widgets import SettingRow, button, label, line, name


class Dropdown(Gtk.DropDown):
    def __init__(self, text: str, options: list[tuple], picked):
        super().__init__(model=Gtk.StringList.new([title for _value, title in options]))
        name(self, text)
        self.values = [value for value, _title in options]
        self.updating = False
        self.picked = picked
        self.connect("notify::selected", self._selected)

    def select(self, value) -> None:
        self.updating = True
        self.set_selected(self.values.index(value))
        self.updating = False

    def offer(self, options: list[tuple], value) -> None:
        values = [option for option, _title in options]
        if values != self.values:
            self.updating = True
            self.values = values
            self.set_model(Gtk.StringList.new([title for _value, title in options]))
        self.select(value)

    def _selected(self, *_args) -> None:
        if not self.updating and self.get_selected() < len(self.values):
            self.picked(self.values[self.get_selected()])


class Switch(Gtk.Switch):
    def __init__(self, text: str, switched):
        super().__init__()
        name(self, text)
        self.updating = False
        self.switched = switched
        self.connect("notify::active", self._active)

    def select(self, on: bool) -> None:
        self.updating = True
        self.set_active(on)
        self.updating = False

    def _active(self, *_args) -> None:
        if not self.updating:
            self.switched(self.get_active())


class SettingsWindow(Adw.Window):
    def __init__(self, session, parent):
        super().__init__(
            title=_("Settings"), transient_for=parent, default_width=600, default_height=720
        )
        self.add_css_class("otter")
        self.session = session
        self.listed: dict | None = None
        content = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=32,
            margin_top=12,
            margin_bottom=24,
            margin_start=24,
            margin_end=24,
        )
        content.append(self._build_language())
        content.append(self._build_connection())
        self.tablets = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        content.append(self.tablets)
        content.append(self._build_display())
        content.append(self._build_camera())
        content.append(self._build_mic())
        content.append(self._build_help())
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(Adw.HeaderBar())
        box.append(
            Gtk.ScrolledWindow(child=content, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        )
        self.set_content(box)
        session.listeners.append(self.refresh)
        self.connect("close-request", self._closed)
        # The network list is empty until sharing is on or someone asks.
        session.send("status")
        self.refresh()

    def _closed(self, _window) -> bool:
        self.session.listeners.remove(self.refresh)
        return False

    @staticmethod
    def _group(title: str, *rows: SettingRow) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(label(title, "otter-heading"))
        for index, row in enumerate(rows):
            if index:
                row.line = line()
                box.append(row.line)
            box.append(row)
        return box

    def _build_language(self) -> SettingRow:
        """First and without a heading, so it can be found in a language one can't read."""
        self.language = Dropdown(
            _("Language"),
            [("", _("System default")), *LANGUAGE_NAMES.items()],
            self.session.set_language,
        )
        self.language_row = SettingRow(_("Language"), self.language)
        return self.language_row

    def _build_connection(self) -> Gtk.Box:
        self.method = Dropdown(
            _("Connection method"),
            [("usb", _("USB cable (debugging)")), ("wifi", _("Wi-Fi"))],
            self.session.set_transport,
        )
        self.method_row = SettingRow(_("Connection method"), self.method)
        self.sharing = Switch(_("Accept Wi-Fi connections"), self.session.set_sharing)
        self.sharing_row = SettingRow(_("Accept Wi-Fi connections"), self.sharing, problem=True)
        self.addresses = Gtk.Label(xalign=1, selectable=True)
        self.address_row = SettingRow(_("This PC's address"), self.addresses)
        self.network = Dropdown(
            _("Network"),
            [("", _("Automatic"))],
            lambda network: self.session.send("interface", network),
        )
        self.network_row = SettingRow(_("Network"), self.network)
        return self._group(
            _("Connection"), self.method_row, self.sharing_row, self.address_row, self.network_row
        )

    def _build_display(self) -> Gtk.Box:
        def picture(text: str, key: str, options: list[tuple]) -> Dropdown:
            return Dropdown(text, options, lambda value: self.session.update(**{key: value}))

        self.resolution = picture(
            _("Resolution"),
            "resolution",
            [
                ("fit1920", _("1920 long side")),
                ("fit2560", _("2560 long side")),
                ("followTablet", _("Match the tablet")),
                ("1920x1200", "1920×1200"),
                ("1600x1000", "1600×1000"),
                ("1280x800", "1280×800"),
            ],
        )
        self.resolution_row = SettingRow(_("Resolution"), self.resolution)
        self.fps = picture(
            _("Frame rate"), "fps", [(0, _("Match the tablet")), (60, "60"), (30, "30")]
        )
        self.bitrate = picture(
            _("Bitrate"),
            "bitrate",
            [
                (0, _("Match the tablet")),
                (8, "8 Mbps"),
                (18, "18 Mbps"),
                (30, "30 Mbps"),
                (4, "4 Mbps"),
            ],
        )
        displays = button(_("Open"), self._open_displays)
        self.displays_row = SettingRow(
            _("Ubuntu display settings"), name(displays, _("Ubuntu display settings")), problem=True
        )
        return self._group(
            _("Display"),
            self.resolution_row,
            SettingRow(_("Frame rate"), self.fps),
            SettingRow(_("Bitrate"), self.bitrate),
            self.displays_row,
        )

    def _build_camera(self) -> Gtk.Box:
        self.prepare = button(_("Prepare tablet camera"), self._prepare_camera)
        self.prepare_row = SettingRow(_("Virtual camera"), self.prepare)
        self.keep_camera = Switch(
            _("Keep it ready after a restart"),
            lambda on: self.session.prepare_camera("--persist" if on else "--forget"),
        )
        self.keep_row = SettingRow(_("Keep it ready after a restart"), self.keep_camera)
        self.camera_setup: camera.CameraSetup | None = None
        self.camera_seen: tuple | None = None
        return self._group(_("Tablet camera"), self.prepare_row, self.keep_row)

    def _prepare_camera(self) -> None:
        if self.camera_setup.state == camera.Setup.NEEDED:
            self.session.prepare_camera()
            return
        # Nothing to ask an administrator for: look again at what the user changed.
        self.camera_seen = None
        self.session.camera_changed()

    def _refresh_camera(self) -> None:
        session = self.session
        seen = (session.preparing_camera, session.camera_problem, session.camera.get("state"))
        if seen == self.camera_seen:
            return  # Looking at the devices on every video report would be wasteful.
        self.camera_seen = seen
        busy, problem, state = seen
        setup = self.camera_setup = camera.inspect()
        live = state in ("starting", "active")
        ready = setup.state == camera.Setup.READY or live
        note = camera.camera_note(session.camera) if live else camera.setup_note(setup)
        self.prepare_row.set_note(problem or note)
        needed = setup.state == camera.Setup.NEEDED
        self.prepare.set_label(_("Prepare tablet camera") if needed else _("Try again"))
        self.prepare.set_visible(not ready)
        self.prepare.set_sensitive(not busy)
        self.keep_camera.select(setup.persisted)
        self.keep_camera.set_sensitive(not busy)
        for widget in (self.keep_row, self.keep_row.line):
            widget.set_visible(ready or setup.persisted)

    def _build_mic(self) -> Gtk.Box:
        self.mic_row = SettingRow(_("Virtual microphone"))
        self.mic_seen: str | None = None
        return self._group(_("Tablet microphone"), self.mic_row)

    def _refresh_mic(self) -> None:
        state = self.session.mic.get("state", "")
        if state == self.mic_seen:
            return
        self.mic_seen = state
        live = state in ("starting", "active")
        self.mic_row.set_note(
            mic.mic_note(self.session.mic) if live else mic.setup_note(mic.inspect())
        )

    def _build_help(self) -> Gtk.Box:
        self.input = Switch(
            _("Control the PC with touch and pen"),
            lambda on: self.session.update(input_enabled=on),
        )
        self.input.set_tooltip_text(
            _("The pen works as a mouse pointer. Pressure and tilt work on a Mac.")
        )
        install = self._copy_button(_("Command to install packages"), lambda: INSTALL_COMMAND)
        install.set_tooltip_text(_("The .deb installs these for you."))
        self.diagnostics = self._copy_button(
            _("Copy diagnostics"), lambda: self.session.diagnostics_text()
        )
        self.diagnostics.set_tooltip_text(
            _(
                "Copies the system version, settings and recent connection events to the clipboard. Nothing is sent."
            )
        )
        return self._group(
            _("Input and help"),
            SettingRow(_("Control the PC with touch and pen"), self.input),
            SettingRow(_("Command to install packages"), install),
            SettingRow(_("Diagnostics"), self.diagnostics),
        )

    def _copy_button(self, description: str, text) -> Gtk.Button:
        def copy() -> None:
            self.get_clipboard().set(text())
            widget.set_label(_("Copied"))

        widget = button(_("Copy"), copy)
        return name(widget, description)

    def refresh(self) -> None:
        options, wifi = self.session.options, self.session.wifi
        over_wifi = options.transport.is_wifi
        self.method.select(options.transport.kind)
        self.method_row.set_note("" if over_wifi else _("Turn on USB debugging on the tablet."))
        self.resolution.select(options.resolution)
        self.resolution_row.set_note(self.session.resolution_note)
        self.fps.select(options.fps)
        self.bitrate.select(options.bitrate)
        self.input.select(options.input_enabled)
        self.language.select(self.session.language)
        self.language_row.set_note(
            _("Restart Otter to apply the new language.")
            if self.session.restart_for_language
            else ""
        )
        self._refresh_camera()
        self._refresh_mic()
        # Rebuilding on every video report would take the keyboard focus away.
        if self.listed is wifi:
            return
        self.listed = wifi
        sharing = bool(wifi.get("enabled"))
        self.sharing.select(sharing)
        problems = [wifi.get("problem", "")]
        if sharing and wifi["temporary"]:
            problems.append(_("Keyring unavailable. Pairings last only until Otter exits."))
        self.sharing_row.set_note("\n".join(filter(None, problems)))
        for row, visible in (
            (self.address_row, sharing and bool(wifi["port"])),
            (self.network_row, sharing),
        ):
            row.set_visible(visible)
            row.line.set_visible(visible)
        self.addresses.set_text("\n".join(wifi.get("addresses", [])))
        self.address_row.set_tooltip_text(f"TCP {wifi.get('port', 0)}")
        self.network.offer(
            [("", _("Automatic")), *((nic, nic) for nic in wifi.get("interfaces", []))],
            wifi.get("interface", ""),
        )
        self._list_tablets(wifi)

    def _list_tablets(self, wifi: dict) -> None:
        while child := self.tablets.get_first_child():
            self.tablets.remove(child)
        rows = []
        if wifi.get("usb"):
            token = wifi["usbToken"]
            save = button(_("Save for Wi-Fi"), lambda: self.session.send("provision", token))
            rows.append(SettingRow(wifi["usb"], save, _("Connected by cable")))
        for peer in wifi.get("peers", []):
            remove = button(_("Remove…"), lambda peer=peer: self._ask_to_remove(peer))
            name(remove, _("Remove {name}").format(name=peer["label"]))
            now = _("Connected now") if peer["id"] == wifi["activePeer"] else ""
            rows.append(SettingRow(peer["label"], remove, now))
        self.tablets.set_visible(bool(rows))
        if rows:
            self.tablets.append(self._group(_("Saved tablets"), *rows))

    def _ask_to_remove(self, peer: dict) -> None:
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading=_("Remove this tablet?"),
            body=_("To connect “{name}” again, you need a new code.").format(name=peer["label"]),
            close_response="cancel",
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("remove", _("Remove"))
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect(
            "response",
            lambda _dialog, answer: answer == "remove" and self.session.send("revoke", peer["id"]),
        )
        dialog.present()

    def _open_displays(self) -> None:
        try:
            subprocess.Popen(
                ["gnome-control-center", "display"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            self.displays_row.set_note(
                _("Couldn't open display settings. Open them from System Settings.")
            )
