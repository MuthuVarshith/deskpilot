"""Sound as it comes from a service, made into what the panel plays: 16 bits, one channel."""

import array
import struct
import sys
from dataclasses import dataclass

from .gateway import ProviderError

LARGEST = 700_000                                 # bytes; one message between our processes is 1 MB


@dataclass(frozen=True)
class Sound:
    pcm: bytes
    rate: int

    def __post_init__(self) -> None:
        if len(self.pcm) < 2 or len(self.pcm) % 2 or not 8000 <= self.rate <= 48000:
            raise ProviderError("BAD_OUTPUT")

    def small(self) -> "Sound":
        """Every two values become one until it fits in a message. It sounds a little duller."""
        s = self
        while len(s.pcm) > LARGEST and s.rate >= 16000:
            v = array.array("h", s.pcm)
            if sys.byteorder == "big":
                v.byteswap()
            half = array.array("h", ((a + b) // 2 for a, b in zip(v[::2], v[1::2], strict=False)))
            if sys.byteorder == "big":
                half.byteswap()
            s = Sound(half.tobytes(), s.rate // 2)
        if len(s.pcm) > LARGEST:
            raise ProviderError("BAD_OUTPUT")
        return s


def from_wav(raw: bytes) -> Sound:
    """Written here, because a service that sends while it speaks does not know the length yet and
    writes a wrong one, which Python's reader refuses."""
    if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ProviderError("BAD_OUTPUT")
    at, form = 12, None
    while at + 8 <= len(raw):
        name, size = raw[at:at + 4], struct.unpack_from("<I", raw, at + 4)[0]
        if name == b"fmt " and len(raw) >= at + 24:
            form = struct.unpack_from("<HHIIHH", raw, at + 8)
        if name == b"data":
            if form is None or form[1] != 1 or form[5] != 16:
                break
            pcm = raw[at + 8:at + 8 + size]
            return Sound(pcm[:len(pcm) // 2 * 2], form[2])
        at += 8 + size + size % 2
    raise ProviderError("BAD_OUTPUT")
