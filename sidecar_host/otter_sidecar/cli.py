"""NDJSON process bridge for the WPF shell. stdout contains events only."""

import json
import sys
import threading
from typing import TextIO

from .application.controller import HostController
from .i18n import _

MAX_COMMAND_LENGTH = 16384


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
            for line in self._input:
                if len(line) > MAX_COMMAND_LENGTH:
                    raise ValueError(_("The settings message is too large."))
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


def main() -> None:
    NdjsonHostBridge().serve()


if __name__ == "__main__":
    main()
