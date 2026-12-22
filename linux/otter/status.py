"""The step the window shows and the sentence that says it. The Windows app has the same rules in
Models/HostStatus.cs."""

from dataclasses import dataclass
from enum import Enum, auto

from otter_sidecar.i18n import _


class Step(Enum):
    WAITING = auto()
    PAIRING = auto()
    ASKING = auto()
    CONNECTING = auto()
    LIVE = auto()
    PAUSED = auto()
    LOST = auto()
    FAILED = auto()


OUTLINE_STEPS = (Step.WAITING, Step.PAIRING, Step.LOST, Step.FAILED)


class ConnectionMemory:
    """What the session has been through, beyond its latest event. The host retries by itself, so a
    dropped tablet reads as "waiting" a moment later; without this the window would forget it."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self.lost = False  # A streaming tablet dropped and hasn't come back.
        self.problem = ""  # Why the last attempt failed, until one gets through.
        self.input_problem = ""  # Touch stopped while the picture goes on.
        self.restarting = False  # A settings change is restarting a live session.
        self._live = self._answered = False

    def observe(self, event: dict) -> None:
        state = event["state"]
        if state == "streaming":
            problem = self.input_problem if event.get("width") else event["detail"]
            self.reset()
            self.input_problem = problem
            self._live = self._answered = True
        elif state == "preparing" and not event.get("starting"):
            self.lost, self.problem, self._answered = False, "", True
        elif state in ("waiting", "error"):
            self.lost |= self._live and not self.restarting
            self._live = self._answered = False
            if state == "error":
                self.problem, self.restarting = event["detail"], False
        elif state == "paused":
            self.reset()

    def restart(self) -> None:
        restarting = self.restarting or self._live or self._answered
        self.reset()
        self.restarting = restarting


@dataclass(frozen=True)
class HostStatus:
    step: Step
    title: str
    hint: str = ""
    facts: str = ""
    congested: bool = False


def side_title(side: str) -> str:
    return {
        "left": _("The tablet is to the left of the PC"),
        "right": _("The tablet is to the right of the PC"),
        "above": _("The tablet is above the PC"),
        "below": _("The tablet is below the PC"),
    }[side]


def arrangement(mode: str, side: str) -> str:
    return _("The tablet mirrors this PC") if mode == "mirror" else side_title(side)


def host_status(event, active, wifi, memory, options, video=None) -> HostStatus:
    over_wifi = options.transport.is_wifi
    if wifi.get("approval"):
        return HostStatus(
            Step.ASKING,
            _("Connect “{name}”?").format(name=wifi["pending"]),
            _("It will be able to see and control this PC."),
        )
    state = event["state"]
    if not active:
        if state == "error":
            return HostStatus(Step.FAILED, _("Check the connection"), event["detail"])
        return HostStatus(Step.PAUSED, _("Paused"))
    if state == "streaming":
        facts = _("Wi-Fi") if over_wifi else _("USB cable")
        if video:
            facts += f", {video['width']}×{video['height']}, {video['measuredFps']} fps"
        if event.get("congested") and event.get("bitrate", 0) > 4:
            return HostStatus(Step.LIVE, _("Wi-Fi is slow"), facts=facts, congested=True)
        title = arrangement(options.mode, options.position)
        return HostStatus(Step.LIVE, title, memory.input_problem, facts)
    if (memory.restarting and state != "error") or (
        state == "preparing" and not event.get("starting")
    ):
        return HostStatus(Step.CONNECTING, _("Sending the screen to the tablet"))
    if wifi.get("invitation"):
        return HostStatus(Step.PAIRING, _("Enter these numbers on the tablet"))
    if memory.lost:
        hint = _("Check Wi-Fi on both devices.") if over_wifi else _("Check the cable.")
        return HostStatus(Step.LOST, _("Lost the connection to the tablet"), hint)
    hint = memory.problem or wifi.get("problem") or (event["detail"] if state == "waiting" else "")
    if not hint:
        hint = (
            _("Connect from a saved tablet or create a code.")
            if over_wifi
            else _("Plug in a USB-C cable or create a code.")
        )
    return HostStatus(Step.WAITING, _("Waiting for a tablet"), hint)


def priority(chosen: int, streaming: int) -> int:
    """The nearest of the window's three priorities (8, 18 or 30 Mbps). "Match the tablet" is what the
    tablet asked for once it is connected, and 18 Mbps, the tablet app's default, before that."""
    bitrate = chosen or streaming or 18
    return 8 if bitrate < 13 else 18 if bitrate < 24 else 30
