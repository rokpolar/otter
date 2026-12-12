"""Recent host events kept in memory only for user-initiated diagnostic export."""

import os
import platform
import sys
import threading
import time
from collections import deque


class EventLog:
    """Bounded thread-safe ring buffer of recent connection events."""

    def __init__(self, capacity: int = 200):
        self._lines: deque[str] = deque(maxlen=capacity)
        self._lock = threading.Lock()

    def add(self, text: str) -> None:
        if any(
            field in text.casefold()
            for field in ("pin_code", "otter-pair:", "secret", "token", "password", "private key")
        ):
            return
        stamp = time.strftime("%H:%M:%S")
        with self._lock:
            self._lines.append(f"{stamp} {text}")

    def recent(self) -> list[str]:
        with self._lock:
            return list(self._lines)


class DiagnosticsReport:
    """Formats environment facts, active options, and recent events as plain text."""

    @staticmethod
    def build(options, events: list[str], environ=os.environ) -> str:
        session = environ.get("XDG_SESSION_TYPE", "")
        desktop = environ.get("XDG_CURRENT_DESKTOP", "")
        lines = [
            "Otter host diagnostics",
            f"OS: {platform.platform()} ({platform.machine()})",
            f"Python: {sys.version.split()[0]}",
        ]
        if session or desktop:
            lines.append(f"Session: {session or '?'} {desktop}".rstrip())
        lines += [
            f"Settings: {options}",
            "",
            f"Recent events ({len(events)}):",
            *(events or ["none"]),
        ]
        return "\n".join(lines) + "\n"


def report(options, events: list[str], environ=os.environ) -> str:
    return DiagnosticsReport.build(options, events, environ)
