"""Private GLib context and connection for one GNOME screen-sharing session."""

import threading

from .adb import SetupRequired
from .i18n import _


class Bus:
    def __init__(self):
        import gi

        gi.require_version("Gio", "2.0")
        from gi.repository import Gio, GLib

        self.Gio, self.GLib = Gio, GLib
        self.context = GLib.MainContext.new()
        self.loop = GLib.MainLoop.new(self.context, False)
        ready = threading.Event()
        self.connection = None
        self.error = None

        def serve():
            self.context.push_thread_default()
            try:
                address = Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None)
                self.connection = Gio.DBusConnection.new_for_address_sync(
                    address,
                    Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                    None,
                    None,
                )
                ready.set()
                self.loop.run()
            except Exception as error:
                self.error = error
                ready.set()
            finally:
                self.context.pop_thread_default()

        self.thread = threading.Thread(target=serve, name="SidecarDBus", daemon=True)
        self.thread.start()
        if not ready.wait(6) or self.error:
            raise SetupRequired(_("Couldn't connect to the GNOME session bus."))

    def call(self, service, path, interface, method, signature=None, args=()):
        params = self.GLib.Variant(signature, args) if signature else None
        return self.connection.call_sync(
            service, path, interface, method, params, None, self.Gio.DBusCallFlags.NONE, 5000, None
        ).unpack()

    def property(self, service, path, interface, name):
        return self.call(
            service, path, "org.freedesktop.DBus.Properties", "Get", "(ss)", (interface, name)
        )[0]

    def subscribe(self, service, path, interface, signal, callback):
        done, result = threading.Event(), []

        def subscribe(*_args):
            result.append(
                self.connection.signal_subscribe(
                    service,
                    interface,
                    signal,
                    path,
                    None,
                    self.Gio.DBusSignalFlags.NONE,
                    lambda _c, _s, _p, _i, _n, values: callback(values.unpack()),
                )
            )
            done.set()
            return False

        source = self.GLib.idle_source_new()
        source.set_callback(subscribe)
        source.attach(self.context)
        if not done.wait(5):
            raise TimeoutError(_("Timed out waiting for the GNOME display state."))
        return result[0]

    def close(self):
        try:
            self.connection.close_sync(None)
        except Exception:
            pass
        self.loop.quit()
        self.thread.join(timeout=2)
