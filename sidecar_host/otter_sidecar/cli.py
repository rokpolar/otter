"""NDJSON process bridge for the WPF shell. stdout contains events only."""

import io
import json
import sys
import threading
from typing import TextIO

from .application.controller import HostController
from .backends import create_virtual_monitor
from .i18n import _

MAX_COMMAND_LENGTH = 16384
TURN_OFF_NEW_MONITOR = "--turn-off-new-monitor"  # Windows setup, after it adds the driver.


class NdjsonHostBridge:
    """Dispatches line-delimited JSON commands from stdin to a HostController."""

    def __init__(
        self,
        input_stream: TextIO = sys.stdin,
        output_stream: TextIO = sys.stdout,
    ):
        self._input = input_stream
        self._output = output_stream
        self._output_lock = threading.Lock()
        self._controller = HostController(self._emit)

    def _emit(self, event: dict) -> None:
        with self._output_lock:
            self._output.write(json.dumps(event, ensure_ascii=False) + "\n")
            self._output.flush()

    def serve(self) -> None:
        try:
            while line := self._input.readline(MAX_COMMAND_LENGTH + 1):
                if len(line.encode("utf-8")) > MAX_COMMAND_LENGTH:
                    while line and not line.endswith("\n"):
                        line = self._input.readline(MAX_COMMAND_LENGTH + 1)
                    self._emit(
                        dict(
                            state="error",
                            title=_("Check the settings"),
                            detail=_("The settings message is too large."),
                        )
                    )
                    continue
                if not self._handle_line(line):
                    break
        finally:
            # EOF also tears down capture if the parent application crashes.
            self._controller.close()

    def _handle_line(self, line: str) -> bool:
        try:
            command = json.loads(line)
            action = command.get("action")
            if action == "start":
                self._controller.start(command.get("options", {}))
            elif action in (
                "sharing",
                "interface",
                "status",
                "invite",
                "cancel",
                "approve",
                "decline",
                "revoke",
                "disconnect",
                "provision",
                "lower",
            ):
                self._controller.wifi_command(action, command.get("value"))
            elif action == "pause":
                self._controller.pause()
            elif action == "quit":
                return False
            else:
                raise ValueError(_("Unsupported connection command."))
        except (ValueError, TypeError, AttributeError) as error:
            self._emit(dict(state="error", title=_("Check the settings"), detail=str(error)))
        return True


def use_utf8_streams() -> None:
    """NDJSON is UTF-8 whatever the console code page. A Korean Windows defaults to cp949, which
    can't write several of our languages. A bad input byte spoils its own line, not the host."""
    for stream, errors in ((sys.stdin, "replace"), (sys.stdout, "backslashreplace")):
        if isinstance(stream, io.TextIOWrapper):
            encoding = "utf-8-sig" if stream is sys.stdin else "utf-8"
            stream.reconfigure(encoding=encoding, errors=errors)


def main() -> None:
    use_utf8_streams()
    monitor = create_virtual_monitor()
    if monitor and sys.argv[1:] == [TURN_OFF_NEW_MONITOR]:
        monitor.turn_off_new()
        return
    if monitor:
        monitor.recover()
    try:
        NdjsonHostBridge().serve()
    finally:
        if monitor:
            monitor.turn_off()


if __name__ == "__main__":
    main()
