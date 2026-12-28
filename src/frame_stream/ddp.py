"""RGB pictures to DDP packets, and back.

DDP (Distributed Display Protocol, http://www.3waylabs.com/ddp/) carries raw
pixels over UDP. A picture is split into packets of up to 480 pixels, each
saying where its pixels belong, and the last one is flagged "push": show it.

DDP has no frame number, only a sequence number from 1 to 15 that goes up by
one per packet. That is enough to tell frames apart: a packet's place in the
picture is known from its offset, so subtracting it from the sequence number
gives the number the frame *started* at, the same for every packet of a frame
(its "key"). :class:`Packetizer` makes sure neighbouring frames never share a
key; :class:`FrameAssembler` relies on it to never mix two frames.
"""

import struct
from math import gcd
from typing import Dict, List, NamedTuple, Optional, Tuple

DDP_PORT = 4048
HEADER = struct.Struct(">BBBBIH")  # flags, sequence, type, id, offset, length

PIXELS_PER_PACKET = 480
BYTES_PER_PACKET = PIXELS_PER_PACKET * 3

VERSION_1 = 0x40
VERSION_MASK = 0xC0
FLAG_TIMECODE = 0x10  # four extra header bytes, which we skip
FLAG_STORAGE = 0x08
FLAG_REPLY = 0x04
FLAG_QUERY = 0x02
FLAG_PUSH = 0x01

TYPE_RGB24 = 0x0B
TYPE_LEGACY = 0x01  # what senders used for RGB before the types were defined
DEST_DISPLAY = 1

SEQUENCES = 15  # 1..15; 0 means "not used"

# A frame's packets arrive within milliseconds of each other. Anything this
# old belongs to a frame that is never going to be finished, and its key may
# be about to come round again (15 frames is 250 ms at 60 fps).
STALE_SECONDS = 0.15
# Keys remembered as finished, to recognise repeats. Counted in frames, not
# time: after a stall the network delivers many frames at once, so the 15th
# frame after this one, which has its key, can arrive right behind it.
CLOSED_KEYS = 5


def _skipped(packets: int) -> int:
    """Sequence numbers skipped between frames of this many packets.

    So that successive frames start at each of the 15 numbers in turn. Without
    it a 192x48 picture (20 packets) would reuse a key every third frame, a
    7200-pixel one every frame. Never more than 2, which no receiver minds.
    """
    return next(s for s in range(SEQUENCES) if gcd(packets + s, SEQUENCES) == 1)


def packet_count(width: int, height: int) -> int:
    """How many packets one picture takes."""
    return -(-(width * height * 3) // BYTES_PER_PACKET)


class Packetizer:
    """Splits pictures of one size into DDP packets, numbering as it goes."""

    def __init__(self, width: int, height: int) -> None:
        if width < 1 or height < 1:
            raise ValueError(f"not a picture size: {width}x{height}")
        self.frame_bytes = width * height * 3
        self._skip = _skipped(packet_count(width, height))
        self._sequence = 0

    def packets(self, rgb: bytes) -> List[bytes]:
        """The packets for one picture: ``rgb`` is row by row, 3 bytes a pixel."""
        if len(rgb) != self.frame_bytes:
            raise ValueError(f"expected {self.frame_bytes} bytes, got {len(rgb)}")
        result = []
        for offset in range(0, self.frame_bytes, BYTES_PER_PACKET):
            data = rgb[offset:offset + BYTES_PER_PACKET]
            last = offset + len(data) == self.frame_bytes
            flags = VERSION_1 | (FLAG_PUSH if last else 0)
            result.append(HEADER.pack(flags, self._sequence + 1, TYPE_RGB24,
                                      DEST_DISPLAY, offset, len(data)) + data)
            self._sequence = (self._sequence + 1) % SEQUENCES
        self._sequence = (self._sequence + self._skip) % SEQUENCES
        return result


class Packet(NamedTuple):
    sequence: int
    offset: int
    data: bytes


def parse_packet(raw: bytes, frame_bytes: int) -> Optional[Packet]:
    """One pixel packet for a picture of ``frame_bytes``, or None.

    None for anything else: truncated or oversized packets, queries and
    replies, other pixel formats, and pixels outside the picture or not in
    480-pixel steps (usually a sender set to a different panel size). Packets
    without a sequence number too: nothing says which picture they belong to,
    so a lost one could be filled in from the next picture.
    """
    if len(raw) < HEADER.size:
        return None
    flags, sequence, data_type, dest, offset, length = HEADER.unpack_from(raw)
    if flags & VERSION_MASK != VERSION_1:
        return None
    if flags & (FLAG_STORAGE | FLAG_REPLY | FLAG_QUERY) or not sequence & 0x0F:
        return None
    if data_type not in (TYPE_RGB24, TYPE_LEGACY) or dest != DEST_DISPLAY:
        return None
    start = HEADER.size + (4 if flags & FLAG_TIMECODE else 0)
    if offset % BYTES_PER_PACKET or offset >= frame_bytes:
        return None
    if length != min(BYTES_PER_PACKET, frame_bytes - offset):
        return None
    if len(raw) != start + length:
        return None
    last = offset + length == frame_bytes
    if bool(flags & FLAG_PUSH) != last:
        return None  # the picture ends somewhere else: another panel size
    return Packet(sequence & 0x0F, offset, raw[start:])


class _Partial:
    """A frame some of whose packets have arrived."""

    def __init__(self, now: float) -> None:
        self.started = now
        self.pieces: Dict[int, bytes] = {}


class FrameAssembler:
    """Rebuilds pictures from packets; hands out only complete ones.

    Copes with packets that are lost, repeated or out of order. Frames come
    out in the order they were sent: once one is complete, any older one
    still missing packets is given up. ``now`` is any clock in seconds that
    never goes backwards.
    """

    def __init__(self, width: int, height: int) -> None:
        self.frame_bytes = width * height * 3
        self._packets = packet_count(width, height)
        step = (self._packets + _skipped(self._packets)) % SEQUENCES
        self._frames_per_key = pow(step, -1, SEQUENCES)
        self._partials: Dict[int, _Partial] = {}  # by key
        self._closed: List[Tuple[int, float]] = []  # keys done with, and when
        self.complete = 0
        self.incomplete = 0
        self.malformed = 0

    def add(self, raw: bytes, now: float) -> Optional[bytes]:
        """Take one packet; returns the picture if this one completes it."""
        packet = parse_packet(raw, self.frame_bytes)
        if packet is None:
            self.malformed += 1
            return None
        self._expire(now)
        key = self._key(packet)
        if any(key == closed for closed, _ in self._closed):
            return None  # a repeat, or too late to matter
        partial = self._partials.get(key)
        if partial is None:
            if len(self._partials) >= 2:
                self._give_up(min(self._partials,
                                  key=lambda other: self._frames_after(key, other)), now)
            partial = self._partials[key] = _Partial(now)
        partial.pieces.setdefault(packet.offset, packet.data)
        if len(partial.pieces) < self._packets:
            return None

        for other in list(self._partials):
            if self._frames_after(key, other) < 0:
                self._give_up(other, now)
        del self._partials[key]
        self._close(key, now)
        self.complete += 1
        return b"".join(data for _, data in sorted(partial.pieces.items()))

    def flush(self) -> None:
        """The stream has stopped: count what is unfinished, start afresh."""
        self.incomplete += len(self._partials)
        self._partials.clear()
        self._closed.clear()

    @staticmethod
    def _key(packet: Packet) -> int:
        """The sequence number the packet's frame started at."""
        return (packet.sequence - 1 - packet.offset // BYTES_PER_PACKET) % SEQUENCES

    def _frames_after(self, key: int, other: int) -> int:
        """How many frames after ``key``'s frame ``other``'s was sent.

        Negative if it was sent before. Which one arrived first doesn't say:
        packets can overtake each other. Keys come round after 15 frames, so
        the nearer way round is taken.
        """
        frames = (other - key) * self._frames_per_key % SEQUENCES
        return frames if frames <= SEQUENCES // 2 else frames - SEQUENCES

    def _expire(self, now: float) -> None:
        for key, partial in list(self._partials.items()):
            if now - partial.started > STALE_SECONDS:
                del self._partials[key]
                self.incomplete += 1
        self._closed = [(key, at) for key, at in self._closed
                        if now - at <= STALE_SECONDS]

    def _give_up(self, key: int, now: float) -> None:
        del self._partials[key]
        self.incomplete += 1
        self._close(key, now)

    def _close(self, key: int, now: float) -> None:
        self._closed = [*self._closed[1 - CLOSED_KEYS:], (key, now)]
