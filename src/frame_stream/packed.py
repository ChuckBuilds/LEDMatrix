"""Compressed pictures, from one LEDMatrix to another.

LED pictures are mostly plain areas: compressed, a 192x48 one takes 1 to 3 packets
instead of 20. On Wi-Fi that stalls, those fit in the queues where the 20 would be
dropped. Nothing of the picture is lost.

A display that understands this says so in its status (``packed``); any other gets DDP
(src/frame_stream/ddp.py). Each packet names its frame and when that was sent, which is
what lets the display tell a stalled network from a picture that doesn't change.
"""
import os
import struct
import time
import zlib
from typing import Dict, List, NamedTuple, Optional

#: The format's number, as displays give it in their status.
FORMAT = 1
#: To a DDP display this is a storage reply, which it ignores.
MAGIC = b'LMZ1'
#: magic, stream, frame, sent (microseconds), part, parts, width, height, delay (ms)
HEADER = struct.Struct('>4sIQQHHHHH')
BYTES_PER_PART = 1400
MAX_PARTIALS = 8
LEAST_DELAY_MS = 80  # Playout.RESERVE_SECONDS


def compress(rgb: bytes) -> bytes:
    """The fastest level: better ones take longer and hardly save a packet."""
    return zlib.compress(rgb, 1)


class Packer:
    """Numbers the frames for one display and splits them into packets."""

    def __init__(self, width: int, height: int) -> None:
        self._size = (width, height)
        # Another one after a restart, when numbers and times begin anew.
        self._stream = int.from_bytes(os.urandom(4), 'big')
        self._frame = 0

    def packets(self, data: bytes, now: Optional[float] = None, delay_ms: int = 0) -> List[bytes]:
        """``data`` is from compress(); ``now`` any clock in seconds that only goes up.

        ``delay_ms`` is how long after that to show it; 0 leaves it to the display."""
        self._frame += 1
        sent = int((time.monotonic() if now is None else now) * 1e6)
        parts = [data[at:at + BYTES_PER_PART] for at in range(0, len(data), BYTES_PER_PART)]
        return [HEADER.pack(MAGIC, self._stream, self._frame, sent, index, len(parts),
                            *self._size, delay_ms) + part for index, part in enumerate(parts)]


class Frame(NamedTuple):
    rgb: bytes
    stream: int
    number: int
    sent: float  # seconds, on the sender's clock
    delay: float  # seconds; 0: for the display to decide


class Unpacker:
    """Rebuilds the pictures; hands out only complete ones, in the order sent."""

    def __init__(self, width: int, height: int) -> None:
        self._size = (width, height)
        # zlib adds a few bytes to what it can't make smaller.
        self._most_parts = (width * height * 3 * 101 // 100 + 64) // BYTES_PER_PART + 1
        self._stream: Optional[int] = None
        self._last = 0  # the frame handed out last
        self._partials: Dict[int, Dict[int, bytes]] = {}
        self.complete = 0
        self.incomplete = 0
        self.malformed = 0

    def add(self, raw: bytes) -> Optional[Frame]:
        """Take one packet; returns the picture if this one completes it."""
        if not HEADER.size < len(raw) <= HEADER.size + BYTES_PER_PART:
            self.malformed += 1
            return None
        _, stream, number, sent, index, parts, *size, delay = HEADER.unpack_from(raw)
        if tuple(size) != self._size or not index < parts <= self._most_parts:
            self.malformed += 1
            return None
        if stream != self._stream:
            self.flush()
            self._stream, self._last = stream, number - 1
        if number <= self._last:
            return None  # a repeat, or too late to matter
        partial = self._partials.setdefault(number, {})
        partial[index] = raw[HEADER.size:]
        if len(partial) < parts:
            if len(self._partials) > MAX_PARTIALS:
                del self._partials[min(self._partials)]
            return None
        rgb = self._decompress(b''.join(data for _, data in sorted(partial.items())))
        # Whatever came between is given up, also what never arrived at all.
        self.incomplete += number - self._last - 1
        self._last = number
        self._partials = {n: p for n, p in self._partials.items() if n > number}
        if rgb is None:
            self.malformed += 1
            return None
        self.complete += 1
        return Frame(rgb, stream, number, sent / 1e6, delay / 1000)

    def _decompress(self, data: bytes) -> Optional[bytes]:
        """None unless it is exactly one picture; never more memory than that takes."""
        expected = self._size[0] * self._size[1] * 3
        unzip = zlib.decompressobj()
        try:
            rgb = unzip.decompress(data, expected + 1)
        except zlib.error:
            return None
        return rgb if unzip.eof and len(rgb) == expected else None

    def flush(self) -> None:
        """The stream has stopped: count what is unfinished, start afresh."""
        self.incomplete += len(self._partials)
        self._partials.clear()
        self._stream = None
