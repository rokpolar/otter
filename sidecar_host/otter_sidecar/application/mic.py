"""Receives the tablet's microphone and passes it to the virtual one (media.py has the rules)."""

from ..domain.ports import MicSinkError
from ..i18n import _
from ..protocol.mic import (
    MAX_MIC_PAYLOAD,
    MIC_DATA_HEADER,
    MicControlKind,
    MicData,
    MicFailure,
    MicStart,
    MicStop,
    MicStopReason,
    mic_control,
)
from ..protocol.packets import PacketType
from .media import StreamReceiver


class MicReceiver(StreamReceiver):
    THREAD = "OtterMic"
    START, STOP = PacketType.MIC_START, PacketType.MIC_STOP
    READY, FAILED = MicControlKind.READY, MicControlKind.FAILED
    UNKNOWN_FAILURE, INVALID_FAILURE = MicFailure.UNKNOWN, MicFailure.INVALID
    ERROR_REASON = MicStopReason.ERROR
    POLL_SECONDS = 0.01  # The virtual microphone fills in silence when nothing arrives.
    MAX_PACKETS = 10
    FIRST_SOUND_TIMEOUT = 5

    def __init__(self, sink, send, emit):
        self._begin()
        super().__init__(sink, send, emit)

    @property
    def max_body(self) -> int:
        return MIC_DATA_HEADER + MAX_MIC_PAYLOAD

    def _begin(self) -> None:
        self.gap = False
        self.gaps = 0

    def _make_room(self, body: bytes) -> bool:
        if len(self.queue) >= self.MAX_PACKETS:
            # New sound is worth more than old. A START that waits in front has to stay.
            for index, (kind, _body) in enumerate(self.queue):
                if kind == PacketType.MIC_DATA:
                    del self.queue[index]
                    self.overflowed = True
                    break
        return True

    def _missed(self) -> None:
        self.gap = True

    def _parse_start(self, body: bytes) -> MicStart:
        return MicStart.parse(body)

    def _parse_stop(self, body: bytes) -> MicStop:
        return MicStop.parse(body)

    def _control(self, stream_id: int, kind: int, value: int) -> bytes:
        return mic_control(stream_id, kind, value)

    def _media(self, body: bytes) -> None:
        try:
            data = MicData.parse(body, self.stream.payload_bytes)
        except ValueError as error:
            raise MicSinkError(MicFailure.INVALID, self._unreadable) from error
        gap, self.gap = self.gap or data.discontinuity, False
        self.gaps += gap
        self.sink.write(data.payload, gap)

    def _check(self) -> None:
        late = MicSinkError(MicFailure.UNKNOWN, _("No sound arrived from the tablet microphone."))
        self._answer_when_ready(self.sink.poll(), self.FIRST_SOUND_TIMEOUT, late)

    def _status(self, state: str) -> dict:
        """Never anything about the sound itself, not even how loud it is."""
        return {
            "state": state,
            "device": self.sink.label,
            "sampleRate": self.stream.sample_rate,
            "channels": self.stream.channels,
            "gaps": self.gaps,
        }

    @property
    def _unreadable(self) -> str:
        return _("Couldn't read the tablet microphone's sound.")

    @property
    def _broken(self) -> str:
        return _("The virtual microphone stopped working.")
