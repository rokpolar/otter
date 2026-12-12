"""Wi-Fi controls. Peer names are plain labels, never Pango markup."""

from gi.repository import Adw, Gtk
from otter_sidecar.i18n import _


class WifiPanel(Adw.PreferencesGroup):
    def __init__(self, command, lower):
        super().__init__(
            title=_("Wi-Fi sharing"),
            description=_(
                "Use a trusted LAN or hotspot. Choose Wi-Fi and Resume to stream. If blocked, check the firewall and the setup guide."
            ),
        )
        self.command = command
        self.updating = False
        self.sharing = Adw.SwitchRow(title=_("Wi-Fi sharing"))
        self.sharing.connect("notify::active", self.toggle)
        self.add(self.sharing)
        self.problem = Gtk.Label(wrap=True, xalign=0)
        self.add(self.problem)
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, visible=False)
        self.add(self.box)
        self.nic = Gtk.DropDown()
        self.nic.connect("notify::selected", self.select)
        self.box.append(self.nic)
        self.address = Gtk.Label(xalign=0, wrap=True, selectable=True)
        self.address.add_css_class("heading")
        self.box.append(self.address)
        self.invite = self.button(_("Create pairing code"), "invite")
        self.pin_hint = Gtk.Label(
            label=_("Enter these six digits on the tablet on the same network."), wrap=True
        )
        self.pin = Gtk.Label()
        self.pin.add_css_class("title-1")
        self.pin.add_css_class("monospace")
        self.box.append(self.pin_hint)
        self.box.append(self.pin)
        self.qr = Gtk.DrawingArea(content_height=320)
        self.qr.set_draw_func(self.draw)
        self.box.append(self.qr)
        self.code = Gtk.Entry(editable=False)
        self.box.append(self.code)
        self.copy = Gtk.Button(label=_("Copy code"))
        self.copy.connect("clicked", lambda button: self.get_clipboard().set(self.code.get_text()))
        self.box.append(self.copy)
        self.cancel = self.button(_("Cancel pairing"), "cancel")
        self.pending = Gtk.Label(xalign=0, wrap=True)
        self.box.append(self.pending)
        self.accept = self.button(_("Approve"), "approve", "approval")
        self.decline = self.button(_("Decline"), "decline", "approval")
        self.usb = Gtk.Label(xalign=0, wrap=True)
        self.box.append(self.usb)
        self.provision = self.button(_("Enable Wi-Fi for this tablet"), "provision", "usbToken")
        self.disconnect_button = self.button(_("Disconnect tablet"), "disconnect")
        self.peers = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.box.append(self.peers)
        self.lower = Gtk.Button(label=_("Wi-Fi is congested. Restart at 4 Mbps"), visible=False)
        self.lower.connect("clicked", lower)
        self.add(self.lower)
        self.matrix = []
        self.status = {}

    def button(self, name, action, key=None):
        button = Gtk.Button(label=name)
        button.connect("clicked", lambda widget: self.command(action, self.status.get(key)))
        self.box.append(button)
        return button

    def toggle(self, row, param):
        if not self.updating:
            self.command("sharing", row.get_active())

    def select(self, row, param):
        if not self.updating and row.get_selected_item():
            self.command(
                "interface", row.get_selected_item().get_string() if row.get_selected() else ""
            )

    def draw(self, widget, ctx, width, height):
        if not self.matrix:
            return
        ctx.set_source_rgb(1, 1, 1)
        ctx.paint()
        size = len(self.matrix)
        scale = min(width, height) // size
        ctx.translate((width - scale * size) // 2, (height - scale * size) // 2)
        ctx.set_source_rgb(0, 0, 0)
        for y, row in enumerate(self.matrix):
            for x, bit in enumerate(row):
                if bit:
                    ctx.rectangle(scale * x, scale * y, scale, scale)
        ctx.fill()

    def apply(self, status):
        self.status = status
        self.updating = True
        self.sharing.set_active(status["enabled"])
        self.box.set_visible(status["enabled"])
        names = status["interfaces"]
        self.nic.set_model(Gtk.StringList.new([_("Automatic interfaces"), *names]))
        selected = status["interface"]
        self.nic.set_selected(names.index(selected) + 1 if selected in names else 0)
        self.updating = False
        message = status["problem"]
        if status["temporary"] and status["enabled"]:
            message += "\n" + _("Keyring unavailable. Pairings last only until Otter exits.")
        self.problem.set_text(message.strip())
        self.address.set_text("\n".join(f"{a} · TCP {status['port']}" for a in status["addresses"]))
        self.invite.set_sensitive(bool(status["port"]))
        code = status["invitation"]
        if self.code.get_text() != code:
            self.code.set_text(code)
            self.matrix = []
            if code:
                try:
                    import qrcode

                    qr = qrcode.QRCode()
                    qr.add_data(code)
                    self.matrix = qr.get_matrix()
                except ImportError:
                    pass
            self.qr.queue_draw()
        self.qr.set_visible(bool(self.matrix))
        digits = status["pin_code"]
        self.pin.set_text(digits[:3] + " " + digits[3:] if digits else "")
        for widget in (self.pin_hint, self.pin, self.code, self.copy, self.cancel):
            widget.set_visible(bool(code))
        self.pending.set_text(_("Pairing request") + " · " + status["pending"])
        for widget in (self.pending, self.accept, self.decline):
            widget.set_visible(bool(status["approval"]))
        self.disconnect_button.set_visible(bool(status["activePeer"]))
        self.usb.set_text(status["usb"])
        self.provision.set_visible(bool(status["usb"]))
        while child := self.peers.get_first_child():
            self.peers.remove(child)
        for peer in status["peers"]:
            row = Gtk.Box(spacing=8)
            row.append(Gtk.Label(label=peer["label"], hexpand=True, xalign=0, wrap=True))
            button = Gtk.Button(label=_("Revoke"))
            button.connect("clicked", lambda button, key: self.command("revoke", key), peer["id"])
            row.append(button)
            self.peers.append(row)
