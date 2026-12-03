"""Bounded incremental Annex-B parser; AUDs delimit complete access units."""

import re

from ..i18n import _
from .packets import MAX_PACKET

START_CODE = re.compile(b"\x00\x00\x00?\x01")
NAL_TYPE_AUD = 9


class AnnexB:
    """Splits an H.264 Annex-B byte stream into complete access units bounded by AUD NALs."""

    def __init__(self):
        self.buffer = bytearray()
        self.unit: list[bytes] = []
        self.size = 0

    def feed(self, chunk: bytes, final: bool = False) -> list[list[bytes]]:
        self.buffer.extend(chunk)
        if len(self.buffer) > MAX_PACKET:
            raise ValueError(_("Encoder output exceeded the video packet limit."))
        starts = list(START_CODE.finditer(self.buffer))
        count = len(starts) if final else max(0, len(starts) - 1)
        units: list[list[bytes]] = []
        for index in range(count):
            end = starts[index + 1].start() if index + 1 < len(starts) else len(self.buffer)
            nal = bytes(self.buffer[starts[index].end() : end]).rstrip(b"\x00")
            if not nal:
                continue
            if (nal[0] & 31) == NAL_TYPE_AUD and self.unit:
                units.append(self.unit)
                self.unit, self.size = [], 0
            self.unit.append(nal)
            self.size += len(nal) + 4
            if self.size > MAX_PACKET - 64:
                raise ValueError(_("The encoded frame is too large."))
        if final:
            self.buffer.clear()
            if self.unit:
                units.append(self.unit)
                self.unit, self.size = [], 0
        elif starts:
            del self.buffer[: starts[count].start()]
        return units
