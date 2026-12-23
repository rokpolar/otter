"""The main window: the desk, one sentence, one button, and the two choices people change often."""

import threading
import time

import cairo
from gi.repository import GLib, Gtk
from otter_sidecar.i18n import _

from ..camera import camera_note
from ..mic import mic_note
from ..session import HostSession
from ..status import Step
from .desk import Desk
from .settings_window import SettingsWindow
from .theme import apply_theme
from .widgets import Choice, SettingRow, button, label, line, name

QR_SIDE, QR_MARGIN = 200, 8


class PairingCode(Gtk.Box):
    """The six digits, how long they last, and the same code as a QR picture."""

    def __init__(self):
        super().__init__(spacing=40, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
        self.digits = Gtk.Label(xalign=0)
        self.digits.add_css_class("otter-code")
        self.left = Gtk.Label(xalign=0)
        words.append(self.digits)
        words.append(self.left)
        self.append(words)
        self.qr = Gtk.DrawingArea(
            content_width=QR_SIDE, content_height=QR_SIDE, valign=Gtk.Align.CENTER
        )
        self.qr.add_css_class("otter-qr")
        self.qr.set_draw_func(self._draw)
        name(self.qr, _("Pairing QR code"))
        self.append(self.qr)
        self.code = ""
        self.expires = 0
        self.matrix: list = []
        self.timer = 0

    def show_code(self, wifi: dict | None) -> None:
        code = wifi["invitation"] if wifi else ""
        if code == self.code:
            return
        self.code, self.matrix = code, []
        self.stop()
        if not wifi:
            return
        digits = wifi["pin_code"]
        self.digits.set_text(f"{digits[:3]} {digits[3:]}")
        self.expires = wifi["expires"]
        self._tick()
        self.timer = GLib.timeout_add_seconds(1, self._tick)
        try:
            import qrcode

            qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, border=0)
            qr.add_data(code)
            self.matrix = qr.get_matrix()
        except ImportError:
            pass
        # A PC with many addresses makes a dense code: leave at least two pixels for each module.
        side = max(QR_SIDE, 2 * len(self.matrix) + 2 * QR_MARGIN)
        self.qr.set_content_width(side)
        self.qr.set_content_height(side)
        self.qr.set_visible(bool(self.matrix))
        self.qr.queue_draw()

    def stop(self) -> None:
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def _tick(self) -> bool:
        minutes, seconds = divmod(max(0, int(self.expires - time.time())), 60)
        self.left.set_text(
            _("{minutes} min {seconds} sec left").format(minutes=minutes, seconds=seconds)
            if minutes
            else _("{seconds} sec left").format(seconds=seconds)
        )
        return GLib.SOURCE_CONTINUE

    def _draw(self, _area, ctx, width: int, height: int) -> None:
        if not self.matrix:
            return
        size = len(self.matrix)
        space = min(width, height) - 2 * QR_MARGIN
        scale = space // size
        if scale < 2:  # Uneven modules still scan better than a tiny picture.
            scale = space / size
        ctx.set_antialias(cairo.ANTIALIAS_NONE)
        ctx.translate((width - scale * size) // 2, (height - scale * size) // 2)
        ctx.set_source_rgb(0, 0, 0)
        for y, row in enumerate(self.matrix):
            for x, bit in enumerate(row):
                if bit:
                    ctx.rectangle(scale * x, scale * y, scale, scale)
        ctx.fill()


class SidecarPage(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        apply_theme()
        self.add_css_class("otter")
        self.closed = False
        self.settings: SettingsWindow | None = None
        self.step: Step | None = None
        self.session = HostSession()
        self.append(self._build_picture())
        self.append(self._build_words())
        self.append(self._build_choices())
        self.session.listeners.append(self.refresh)
        self.refresh()
        self.connect("map", self._start_once)

    @property
    def controller(self):
        return self.session.controller

    def diagnostics_text(self) -> str:
        return self.session.diagnostics_text()

    def _start_once(self, _widget) -> None:
        self.disconnect_by_func(self._start_once)
        self.session.start()

    def _build_picture(self) -> Gtk.Widget:
        self.desk = Desk(lambda mode, side: self.session.update(mode=mode, position=side))
        self.pairing = PairingCode()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_css_class("otter-water")
        self.stack.add_named(self.desk, "desk")
        self.stack.add_named(self.pairing, "pairing")
        content = Gtk.Box(spacing=6)
        content.append(Gtk.Image(icon_name="emblem-system-symbolic"))
        content.append(Gtk.Label(label=_("Settings")))
        self.settings_button = Gtk.Button(
            child=content,
            halign=Gtk.Align.END,
            valign=Gtk.Align.START,
            margin_top=8,
            margin_end=8,
        )
        self.settings_button.add_css_class("otter-on-water")
        self.settings_button.connect("clicked", lambda _widget: self.open_settings())
        overlay = Gtk.Overlay(child=self.stack)
        overlay.add_overlay(self.settings_button)
        return overlay

    def _build_words(self) -> Gtk.Widget:
        box = Gtk.Box(spacing=24, margin_top=20, margin_bottom=20, margin_start=24, margin_end=24)
        box.set_size_request(-1, 64)
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.title = label("", "otter-status", accessible_role=Gtk.AccessibleRole.STATUS)
        self.hint = label("", "otter-muted", selectable=True)
        self.facts = label("", "otter-small")
        self.camera = label("", "otter-small", accessible_role=Gtk.AccessibleRole.STATUS)
        self.mic = label("", "otter-small", accessible_role=Gtk.AccessibleRole.STATUS)
        for widget in (self.title, self.hint, self.facts, self.camera, self.mic):
            words.append(widget)
        box.append(words)
        session = self.session
        self.create = button(_("Create code"), session.create_code, primary=True)
        self.copy_code = button(_("Copy"), self._copy_code)
        self.lower = button(_("Lower quality"), session.lower_quality, primary=True)
        self.diagnostics = button(_("Copy diagnostics"), self._copy_diagnostics)
        self.diagnostics.set_tooltip_text(
            _(
                "Copies the system version, settings and recent connection events to the clipboard. Nothing is sent."
            )
        )
        self.actions = [
            (self.create, (Step.WAITING,)),
            (self.copy_code, (Step.PAIRING,)),
            (button(_("Cancel"), session.cancel_code), (Step.PAIRING,)),
            (button(_("Decline"), lambda: session.decide(False)), (Step.ASKING,)),
            (button(_("Allow"), lambda: session.decide(True), primary=True), (Step.ASKING,)),
            (button(_("Cancel"), session.pause), (Step.CONNECTING,)),
            (self.lower, ()),
            (button(_("Pause"), session.pause), (Step.LIVE,)),
            (button(_("Resume"), session.start, primary=True), (Step.PAUSED,)),
            (self.diagnostics, (Step.LOST, Step.FAILED)),
            (button(_("Try again"), session.start, primary=True), (Step.FAILED,)),
        ]
        buttons = Gtk.Box(spacing=8, valign=Gtk.Align.START)
        for widget, _steps in self.actions:
            buttons.append(widget)
        box.append(buttons)
        return box

    def _build_choices(self) -> Gtk.Widget:
        box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, margin_start=24, margin_end=24, margin_bottom=12
        )
        self.mode = Choice(
            _("Display"),
            [("extend", _("Extend")), ("mirror", _("Mirror"))],
            lambda mode: self.session.update(mode=mode),
        )
        self.priority = Choice(
            _("Priority"),
            [(8, _("Fast writing")), (18, _("Balanced")), (30, _("Sharp picture"))],
            self.session.prioritize,
        )
        for text, control in ((_("Display"), self.mode), (_("Priority"), self.priority)):
            box.append(line())
            box.append(SettingRow(text, control))
        return box

    def refresh(self) -> None:
        session, status = self.session, self.session.status
        options = session.options
        changed, self.step = self.step != status.step, status.step
        self.desk.show_step(status.step, options.mode, options.position, options.transport.is_wifi)
        pairing = status.step == Step.PAIRING
        self.pairing.show_code(session.wifi if pairing else None)
        self.stack.set_visible_child_name("pairing" if pairing else "desk")

        hint = status.hint
        if session.save_failed:
            hint = _("Couldn't save the settings. They apply to this connection.")
        live = status.step == Step.LIVE
        for widget, text in (
            (self.title, status.title),
            (self.hint, hint),
            (self.facts, status.facts),
            (self.camera, camera_note(session.camera) if live else ""),
            (self.mic, mic_note(session.mic) if live else ""),
        ):
            if widget.get_text() != text:
                widget.set_text(text)
            widget.set_visible(bool(text))
        for widget, steps in self.actions:
            widget.set_visible(status.step in steps)
        self.lower.set_visible(status.congested)
        self.create.set_sensitive(not session.preparing_code)
        if changed:
            self.copy_code.set_label(_("Copy"))
            self.diagnostics.set_label(_("Copy diagnostics"))
            # A tablet waiting for an answer needs the window.
            if status.step == Step.ASKING and self.get_root():
                self.get_root().present()
        self.mode.select(options.mode)
        self.priority.select(session.priority)

    def open_settings(self) -> SettingsWindow:
        if not self.settings:
            self.settings = SettingsWindow(self.session, self.get_root())
            self.settings.connect("close-request", self._settings_closed)
        self.settings.present()
        return self.settings

    def _settings_closed(self, _window) -> bool:
        self.settings = None
        return False

    def _copy_code(self) -> None:
        self.get_clipboard().set(self.session.wifi["invitation"])
        self.copy_code.set_label(_("Copied"))

    def _copy_diagnostics(self) -> None:
        self.get_clipboard().set(self.diagnostics_text())
        self.diagnostics.set_label(_("Copied"))

    def close(self, application=None) -> None:
        self.closed = True
        self.pairing.stop()
        if self.settings:
            self.settings.close()
        self.session.close()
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
