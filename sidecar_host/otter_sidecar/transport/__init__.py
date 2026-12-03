"""USB transport adapters for connecting to the Android receiver."""

from .adb import (
    ESTABLISHED,
    LISTEN,
    PACKAGE,
    RECEIVER_QUERY,
    TABLET_PORT,
    AdbConnection,
    AdbDeviceSelector,
    ReceiverVerifier,
    is_usb,
    receiver,
    stale_forwards,
)

__all__ = [
    "AdbConnection",
    "AdbDeviceSelector",
    "ESTABLISHED",
    "LISTEN",
    "PACKAGE",
    "RECEIVER_QUERY",
    "ReceiverVerifier",
    "TABLET_PORT",
    "is_usb",
    "receiver",
    "stale_forwards",
]
