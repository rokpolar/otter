"""Recent host events for the user to copy when a connection fails. Kept in memory only."""

import os
import platform
import sys
import threading
import time
from collections import deque


class EventLog:
    def __init__(self, capacity=200):
        self.lines = deque(maxlen=capacity)
        self.lock = threading.Lock()

    def add(self, text):
        stamp = time.strftime("%H:%M:%S")
        with self.lock:
            self.lines.append(f"{stamp} {text}")

    def recent(self):
        with self.lock:
            return list(self.lines)


def report(options, events, environ=os.environ):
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
