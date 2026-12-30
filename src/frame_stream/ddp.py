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

import json
import struct
from math import gcd
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Tuple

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
DEST_STATUS = 251  # JSON about the display

SEQUENCES = 15  # 1..15; 0 means "not used", and such packets are refused

# Frame numbers come round every 15 frames, so which of two frames is older is
# only clear while they are at most 7 apart. After this long without a packet
# more may have been missed, and counting starts afresh. 7 frames at MAX_FPS
# take 58 ms.
MAX_FPS = 120
STALE_SECONDS = 0.055
# Except that the newest frame may go on after a stall this long: its number
# comes round after 125 ms at the earliest.
STALLED_SECONDS = 0.1
MAX_PARTIALS = 2  # unfinished frames kept; more means packets were lost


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


def status_packet(status: Mapping[str, Any]) -> bytes:
    """What a display tells the server about itself, as a DDP status reply."""
    data = json.dumps({'ledmatrix': dict(status)}).encode()
    return HEADER.pack(VERSION_1 | FLAG_REPLY | FLAG_PUSH, 0, 0, DEST_STATUS,
                       0, len(data)) + data


def status_query() -> bytes:
    """Asks a display for its status without sending it a picture."""
    return HEADER.pack(VERSION_1 | FLAG_QUERY | FLAG_PUSH, 0, 0, DEST_STATUS, 0, 0)


def parse_status(raw: bytes) -> Optional[Dict[str, Any]]:
    """The status in a packet from status_packet(), or None for anything else."""
    if len(raw) < HEADER.size:
        return None
    flags, _, _, dest, offset, length = HEADER.unpack_from(raw)
    if (flags & VERSION_MASK != VERSION_1 or not flags & FLAG_REPLY
            or dest != DEST_STATUS or offset or len(raw) != HEADER.size + length):
        return None
    try:
        status = json.loads(raw[HEADER.size:])['ledmatrix']
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    return status if isinstance(status, dict) else None


class _Partial:
    """A frame some of whose packets have arrived."""

    def __init__(self) -> None:
        self.touched = 0.0  # when its latest packet arrived
        self.pieces: Dict[int, bytes] = {}


class FrameAssembler:
    """Rebuilds pictures from packets; hands out only complete ones.

    Copes with packets that are lost, repeated or out of order. Frames come
    out in the order they were sent: once one is complete, any older one
    still missing packets is given up, and nothing more is taken for it.
    ``now`` is any clock in seconds that never goes backwards.

    DDP has no frame number, so frames are counted here, each from its
    distance to the newest one seen. That is wrong if 8 or more frames in a
    row are lost and the next follow at once, or if a packet arrives 8 or more
    frames late: a few frames are then lost, or in the second case, if that
    frame's own copy of the packet is lost too, one piece may be out of date.
    """

    def __init__(self, width: int, height: int) -> None:
        self.frame_bytes = width * height * 3
        self._packets = packet_count(width, height)
        step = (self._packets + _skipped(self._packets)) % SEQUENCES
        self._frames_per_key = pow(step, -1, SEQUENCES)
        self._partials: Dict[int, _Partial] = {}  # by frame count
        self._last_packet: Optional[float] = None
        self.complete = 0
        self.incomplete = 0
        self.malformed = 0
        self._start_afresh()

    def _start_afresh(self) -> None:
        self._newest: Optional[Tuple[int, int]] = None  # frame count, key
        self._done = -SEQUENCES  # frames up to this one are finished with

    def add(self, raw: bytes, now: float) -> Optional[bytes]:
        """Take one packet; returns the picture if this one completes it."""
        packet = parse_packet(raw, self.frame_bytes)
        if packet is None:
            self.malformed += 1
            return None
        key = self._key(packet)
        silence = 0.0 if self._last_packet is None else now - self._last_packet
        self._last_packet = now
        if silence > STALE_SECONDS:
            stalled = self._goes_on(key, packet.offset)
            if stalled is None or silence > STALLED_SECONDS:
                self.flush()
            else:
                stalled.touched = now
        for old in sorted(n for n, partial in self._partials.items()
                          if now - partial.touched > STALE_SECONDS):
            self._finish_with(old)

        number = self._count(key)
        if number <= self._done:
            return None  # a repeat, or too late to matter
        partial = self._partials.setdefault(number, _Partial())
        partial.touched = now
        partial.pieces.setdefault(packet.offset, packet.data)
        if len(partial.pieces) == self._packets:
            del self._partials[number]
            self._finish_with(number)
            self.complete += 1
            return b"".join(data for _, data in sorted(partial.pieces.items()))
        if len(self._partials) > MAX_PARTIALS:
            self._finish_with(min(self._partials))
        return None

    def flush(self) -> None:
        """The stream has stopped: count what is unfinished, start afresh."""
        self.incomplete += len(self._partials)
        self._partials.clear()
        self._start_afresh()

    @staticmethod
    def _key(packet: Packet) -> int:
        """The sequence number the packet's frame started at."""
        return (packet.sequence - 1 - packet.offset // BYTES_PER_PACKET) % SEQUENCES

    def _count(self, key: int) -> int:
        """The frame with this key, as a count that doesn't come round again.

        Which frame arrived first doesn't say which is older: packets can
        overtake each other. The nearer way round is taken.
        """
        if self._newest is None:
            self._newest = (0, key)
            return 0
        newest, newest_key = self._newest
        ahead = (key - newest_key) * self._frames_per_key % SEQUENCES
        if ahead > SEQUENCES // 2:
            return newest + ahead - SEQUENCES
        if ahead:
            self._newest = (newest + ahead, key)
        return newest + ahead

    def _goes_on(self, key: int, offset: int) -> Optional[_Partial]:
        """The newest frame, if it is unfinished and this packet is missing from it."""
        if self._newest is None or self._newest[1] != key:
            return None
        partial = self._partials.get(self._newest[0])
        return None if partial is None or offset in partial.pieces else partial

    def _finish_with(self, number: int) -> None:
        """Take nothing more for this frame or any before it."""
        self._done = number
        for old in [n for n in self._partials if n <= number]:
            self._give_up(old)

    def _give_up(self, number: int) -> None:
        del self._partials[number]
        self.incomplete += 1
