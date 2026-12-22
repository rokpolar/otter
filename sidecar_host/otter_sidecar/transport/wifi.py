"""Only the controller's current generation can take an authenticated stream."""

from ..domain.errors import SetupRequired
from ..i18n import _


def wifi_unavailable(config):
    raise SetupRequired(_("Turn on Accept Wi-Fi connections in Settings and choose a network."))


class WifiConnection:
    def __init__(self, listener):
        self.listener = listener
        self.stream = None
        self.cancelled = False
        self.features = 0

    def connect(self, stop, emit):
        emit("waiting", _("Connect from a saved tablet or create a code."))
        listener = self.listener
        with listener.cv:
            listener.waiter = self
            try:
                while not (self.cancelled or stop.is_set() or listener.stop.is_set()):
                    if self.stream:
                        return self.stream
                    listener.cv.wait(0.2)
                raise InterruptedError()
            finally:
                if listener.waiter is self:
                    listener.waiter = None

    def verify(self):
        pass

    def interrupt(self):
        with self.listener.cv:
            self.cancelled = True
            if self.stream:
                self.stream.shutdown()
            self.listener.cv.notify_all()

    def close(self):
        self.interrupt()
        if self.stream:
            self.stream.close()
            with self.listener.cv:
                if self.listener.slot and self.listener.slot[1] is self.stream:
                    self.listener.slot = None
