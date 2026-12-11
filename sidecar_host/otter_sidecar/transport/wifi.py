"""Wi-Fi transport placeholder until pairing and the TLS listener land (W2)."""

from ..domain.errors import SetupRequired
from ..domain.model import TransportConfig
from ..domain.ports import TransportConnection
from ..i18n import _


def wifi_unavailable(config: TransportConfig) -> TransportConnection:
    """Default Wi-Fi connection factory: stops the session with a setup message, never USB.

    W2 replaces this with a listener whose `connect` returns a `network.adapter.SocketStream`.
    """
    raise SetupRequired(_("Wi-Fi connections aren't available yet. Connect the USB cable."))
