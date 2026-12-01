"""NDJSON process bridge for the WPF shell. stdout contains events only."""

import json
import sys
import threading

from .i18n import _
from .session import HostController


def main():
    output_lock = threading.Lock()

    def emit(event):
        with output_lock:
            print(json.dumps(event, ensure_ascii=False), flush=True)

    controller = HostController(emit)
    try:
        for line in sys.stdin:
            if len(line) > 16384:
                raise ValueError(_("The settings message is too large."))
            try:
                command = json.loads(line)
                action = command.get("action")
                if action == "start":
                    controller.start(command.get("options", {}))
                elif action == "pause":
                    controller.pause()
                elif action == "quit":
                    break
                else:
                    raise ValueError(_("Unsupported connection command."))
            except (ValueError, TypeError, AttributeError) as error:
                emit(dict(state="error", title=_("Check the settings"), detail=str(error)))
    finally:
        # EOF also tears down capture if the parent application crashes.
        controller.close()


if __name__ == "__main__":
    main()
