"""A stand-in for ``RGBMatrix`` that sends each frame over the network.

``DisplayManager`` draws to it exactly as to a panel. ``SwapOnVSync`` paces the
render loop the way a panel's refresh does, at the configured frame rate, so
scrolling (whole pixels per frame) needs no special case.
"""

import heapq
import itertools
import socket
import threading
import time
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Tuple

from PIL import Image

from src.frame_stream import packed
from src.frame_stream.ddp import Packetizer, parse_status, status_query
from src.frame_stream.settings import NetworkOutput, whole_number
from src.frame_stream.status import write_status
from src.logging_config import get_logger

logger = get_logger(__name__)

#: A picture that doesn't change is sent again this often: the display then
#: knows the server is alive, and a lost picture is soon replaced.
RESEND_SECONDS = 1.0
#: How often to look the address up, when that worked and when it didn't.
LOOKUP_SECONDS = 300.0
STATUS_WRITE_SECONDS = 5.0
LOOKUP_RETRY_SECONDS = 5.0
#: A display is sent compressed pictures until it hasn't answered for this long: it may
#: have been replaced by one that doesn't know them. It answers every 5 seconds.
PACKED_SECONDS = 20.0


def part_of(image: Image.Image, box: Tuple[int, int, int, int],
            size: Tuple[int, int]) -> Image.Image:
    """``box`` of ``image`` as a picture of ``size``. Where the box is wider, by a whole
    number, it has every column as often: one of each is taken."""
    if (box[2] - box[0], box[3] - box[1]) != size:
        return image.resize(size, Image.Resampling.NEAREST, box=box)
    return image if box == (0, 0, *image.size) else image.crop(box)


@lru_cache(maxsize=64)
def _dimmed(level: int) -> List[int]:
    """For Image.point(): every colour at ``level`` of 10,000."""
    return [round(value * level / 10_000) for value in range(256)] * 3


class NetworkCanvas:
    """What ``CreateFrameCanvas`` returns: a picture waiting to be sent.

    Method names mirror the rgbmatrix API.
    """

    # pylint: disable=invalid-name
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.image = Image.new('RGB', (width, height))

    def SetImage(self, image: Image.Image, offset_x: int = 0, offset_y: int = 0,
                 *_args: Any, **_kwargs: Any) -> None:
        self.image.paste(image, (offset_x, offset_y))

    def SetPixel(self, x: int, y: int, red: int, green: int, blue: int) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.image.putpixel((x, y), (red, green, blue))

    def Fill(self, red: int, green: int, blue: int) -> None:
        self.image.paste((red, green, blue), (0, 0, self.width, self.height))

    def Clear(self) -> None:
        self.Fill(0, 0, 0)


class _Display:
    """One network display: its part of the picture, and how it is doing."""

    def __init__(self, output: NetworkOutput, pace: int,
                 box: Tuple[int, int, int, int], whole: bool, guest: bool = False) -> None:
        self.address, self.port, self.name = output.address, output.port, output.name
        self.box = box
        self.whole = whole  # shows the whole picture, not a part of it
        self.size = (box[2] - box[0], box[3] - box[1])
        self.guest = guest  # gets its part of a joined ticker, and nothing else from here
        self.wide_box = box
        if output.wide is not None:
            left, top = output.wide
            self.wide_box = (left, top, left + self.size[0] * output.wide_step, top + self.size[1])
        self.packetizer = Packetizer(*self.size)
        self.packer = packed.Packer(*self.size)
        self.packed_until = 0.0  # time.monotonic()
        self.needs_ms = 0  # the delay its network asks for
        # Every so many frames, so that motion stays even, and never more than
        # asked for: 30 of 100 is every fourth, 25. A slow display given a
        # little too much loses far more than that little.
        self.every = -(-pace // output.fps)
        self.period = self.every / pace
        self.fps = output.fps
        self.brightness = output.brightness  # percent of that of the whole picture
        self.passed = 0  # frames since the last one it was sent
        self.behind = False  # it doesn't have the newest picture
        self.last_sent = 0.0
        self.later_due = 0.0  # of the last frame that waits for its time
        self.target: Optional[Tuple[str, int]] = None
        self.problem: Optional[str] = None
        self.answer: Optional[Dict[str, Any]] = None  # its last status
        self.answered_at: Optional[float] = None  # time.time()

    def wants(self, now: float, frames: int = 1) -> bool:
        """Whether to send it the next frame, ``frames`` after the one before."""
        self.passed += frames
        self.behind = (self.passed < self.every
                       and now - self.last_sent < 1.5 * self.period)
        return not self.behind

    @property
    def own_delay_ms(self) -> int:
        """How long it holds a picture back that isn't compressed: LEDMatrix does for a
        moment, and WLED and others show it at once."""
        answer = self.answer or {}
        return packed.LEAST_DELAY_MS if 'version' in answer else 0

    def report(self, problem: Optional[str]) -> None:
        """Log a problem when it starts and when it is over, not every frame."""
        if problem == self.problem:
            return
        if problem:
            logger.warning("Network display %s: %s", self.address, problem)
        elif self.problem:
            logger.info("Network display %s: sending again", self.address)
        self.problem = problem

    def answered(self, status: Dict[str, Any]) -> None:
        size = (status.get('width'), status.get('height'))
        before = self.answer and (self.answer.get('width'), self.answer.get('height'))
        if size != before:
            if size == self.size:
                logger.info("Network display %s answered: %sx%s at %s Hz",
                            self.address, *size, status.get('refresh_hz'))
            else:
                logger.warning(
                    "Network display %s is %sx%s but gets a picture of %dx%d: correct "
                    "its size on the Display tab",
                    self.address, *size, *self.size)
        self.answer, self.answered_at = status, time.time()
        if size == self.size and status.get('packed') == packed.FORMAT:
            self.packed_until = time.monotonic() + PACKED_SECONDS
            self.needs_ms = whole_number(status.get('needs_ms'), 0, 1000) or 0
        else:
            self.packed_until = 0.0

    def status(self) -> Dict[str, Any]:
        return {'address': self.address, 'port': self.port, 'name': self.name, 'fps': self.fps,
                'width': self.size[0], 'height': self.size[1], 'whole': self.whole,
                'problem': self.problem, 'answered_at': self.answered_at,
                'display': self.answer}


class NetworkMatrix:
    """Sends the picture to network displays: to each the whole of it, or the
    parts of it to displays side by side.

    Sending never raises and never waits for a display: with a display or the
    network down, frames are dropped and the reason is logged once.
    """

    # pylint: disable=invalid-name
    def __init__(self, width: int, height: int, output: NetworkOutput,
                 brightness: int = 100, pace: Optional[int] = None) -> None:
        """``pace`` is for show(): how often a second the caller's panels refresh."""
        self.width = width
        self.height = height
        pace = pace or output.pace
        self._period = 1.0 / pace
        self.wide_step = output.wide_step  # of the picture drawn here, in a wide one
        self._displays = [
            _Display(display, pace, (left, 0, left + part, height),
                     not output.side_by_side)
            for display, (left, part) in zip(output.displays, output.parts(width))]
        self._displays += [
            _Display(display, pace, (0, 0, display.width or 0, display.height or 0), True, guest=True)
            for display in output.others]
        # A picture with a part for every display of a chain (joined_size in settings.py):
        # the next to be swapped in, and the last one, which the guests keep.
        self._next_wide: Optional[Image.Image] = None
        self._wide: Optional[Image.Image] = None
        self._wide_here = False  # our own displays show their part of it, too
        self._muted = self._unmuting = False
        # For displays that can't wait themselves: a heap of when to send what.
        self._later: List[Tuple[float, int, _Display, List[bytes]]] = []
        self._later_number = itertools.count()
        self._front = NetworkCanvas(width, height)
        self._brightness = 100
        self.brightness = brightness
        self._status_written = 0.0
        self._presented = time.monotonic()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # A full send buffer drops packets rather than stalling the render loop.
        self._socket.setblocking(False)
        self._lock = threading.Lock()  # the front canvas, numbering, socket and _later
        self._more_later = threading.Event()
        self._later_thread: Optional[threading.Thread] = None
        self._closing = threading.Event()
        self._thread = threading.Thread(
            target=self._keep_alive, name='network-display', daemon=True)
        self._thread.start()
        for display in self._displays:
            threading.Thread(target=self._keep_looking_up, args=(display,),
                             name='network-display-lookup', daemon=True).start()

    @property
    def brightness(self) -> int:
        return self._brightness

    @brightness.setter
    def brightness(self, value: int) -> None:
        # DDP carries no brightness, so it is applied to the pixels -- which is
        # also what the rgbmatrix library does, before its colour curve.
        self._brightness = max(0, min(100, int(value)))

    def set_display_brightness(self, levels: Mapping[Tuple[str, int], int]) -> None:
        """Each display's own brightness, by address and port: percent of ``brightness``.
        Shown at once, also when the picture is a still one."""
        with self._lock:
            changed = [d for d in self._displays
                       if levels.get((d.address, d.port), d.brightness) != d.brightness]
            for display in changed:
                display.brightness = levels[display.address, display.port]
            if changed and not self._closing.is_set():
                self._send(changed)

    def CreateFrameCanvas(self) -> NetworkCanvas:
        return NetworkCanvas(self.width, self.height)

    def SwapOnVSync(self, canvas: NetworkCanvas, framerate_fraction: int = 1) -> NetworkCanvas:
        """Send ``canvas`` once the previous frame has had its time.

        Waits ``framerate_fraction`` frame periods from the previous frame, as
        a panel would, and returns the canvas now free to draw on.
        """
        due = self._presented + max(1, framerate_fraction) * self._period
        now = time.monotonic()
        if now < due:
            time.sleep(due - now)
            self._presented = due
        elif now < due + self._period:
            self._presented = due  # a little late: keep the rhythm
        else:
            self._presented = now
        with self._lock:
            previous, self._front = self._front, canvas
            self._wide_here = self._next_wide is not None
            if self._wide_here:
                if self._wide is None:
                    self._ask_guests()
                self._wide, self._next_wide = self._next_wide, None
            if self._unmuting:
                self._muted = self._unmuting = False
            now = time.monotonic()
            self._send([d for d in self._displays if d.wants(now)])
        return previous

    def show_wide(self, image: Image.Image) -> None:
        """Each display gets its part of ``image`` at the next swap. Displays of other
        processes keep it until end_wide(); ours get what is swapped in next."""
        self._next_wide = image

    def end_wide(self) -> None:
        """Leave the other processes' displays to them again."""
        with self._lock:
            self._wide = self._next_wide = None
            self._wide_here = False
            self._later.clear()

    def mute(self, muted: bool) -> None:
        """Send nothing: another process sends to our displays. After that, begin with the
        next picture, not the one from before."""
        with self._lock:
            if muted:
                self._muted, self._unmuting = True, False
            elif self._muted:
                self._unmuting = True

    def show(self, image: Image.Image, refreshes: int = 1) -> None:
        """Send ``image`` without waiting: panels here set the pace.

        ``refreshes`` is how many of theirs it stays on for.
        """
        with self._lock:
            self._front.SetImage(image)
            now = time.monotonic()
            self._send([d for d in self._displays if d.wants(now, refreshes)])

    # Drawing straight on the panel. Shown at the next resend, unless a frame
    # is swapped in first: DisplayManager.clear() is always followed by one,
    # and sending the black in between would flash.
    def SetImage(self, *args: Any, **kwargs: Any) -> None:
        with self._lock:
            self._front.SetImage(*args, **kwargs)

    def SetPixel(self, *args: Any) -> None:
        with self._lock:
            self._front.SetPixel(*args)

    def Fill(self, red: int, green: int, blue: int) -> None:
        with self._lock:
            self._front.Fill(red, green, blue)

    def Clear(self) -> None:
        self.Fill(0, 0, 0)

    def close(self) -> None:
        """Send the picture as it stands and stop. Safe to call twice."""
        if self._closing.is_set():
            return
        self._closing.set()
        self._more_later.set()
        with self._lock:
            self._later.clear()
            self._send(self._displays)
            self._socket.close()

    def _send(self, displays: List[_Display]) -> None:
        """Send the front canvas; the caller holds the lock."""
        now = time.monotonic()
        for display in displays:
            display.last_sent, display.passed, display.behind = now, 0, False
        if self._muted:
            return
        targets = [(d, d.target) for d in displays if d.target is not None  # looked up
                   and not (d.guest and self._wide is None)]
        if not targets:
            return
        brightness = self._brightness  # read once: the setter runs on another thread
        pictures: Dict[Tuple[int, ...], bytes] = {}  # by brightness and part of the picture
        smaller: Dict[Tuple[int, ...], bytes] = {}
        delay_ms = self._common_delay(now)
        for display, target in targets:
            wide = self._wide if display.guest or self._wide_here else None
            part = display.box if wide is None else display.wide_box
            level = brightness * display.brightness  # in hundredths of a percent
            box = (level, wide is not None, *part)
            if box not in pictures:
                image = self._front.image if wide is None else wide
                image = part_of(image, part, display.size)
                pictures[box] = (image if level == 10_000 else image.point(_dimmed(level))).tobytes()
            if now < display.packed_until:
                if box not in smaller:
                    smaller[box] = packed.compress(pictures[box])
                packets = display.packer.packets(smaller[box], now, delay_ms)
            else:
                packets = display.packetizer.packets(pictures[box])
                wait = (delay_ms - display.own_delay_ms) / 1000
                if wait > 0 and not self._closing.is_set():
                    self._send_later(now + wait, display, packets)
                    continue
            self._send_packets(display, target, packets)

    def _send_packets(self, display: _Display, target: Tuple[str, int],
                      packets: List[bytes]) -> None:
        try:
            for packet in packets:
                self._socket.sendto(packet, target)
        except BlockingIOError:
            return
        except OSError as exc:
            display.report(f"could not send: {exc}")
            return
        display.report(None)

    def _send_later(self, due: float, display: _Display, packets: List[bytes]) -> None:
        """The caller holds the lock."""
        display.later_due = max(due, display.later_due)  # in order, also when the delay shrinks
        heapq.heappush(self._later, (display.later_due, next(self._later_number), display, packets))
        self._more_later.set()
        if self._later_thread is None:
            self._later_thread = threading.Thread(
                target=self._keep_sending_later, name='network-display-later', daemon=True)
            self._later_thread.start()

    def _keep_sending_later(self) -> None:
        while not self._closing.is_set():
            with self._lock:
                now = time.monotonic()
                while self._later and self._later[0][0] <= now and not self._closing.is_set():
                    _, _, display, packets = heapq.heappop(self._later)
                    if display.target is not None:
                        self._send_packets(display, display.target, packets)
                wait = self._later[0][0] - now if self._later else None
                if wait is None:
                    self._more_later.clear()
            if wait is None:
                self._more_later.wait()
            else:
                time.sleep(wait)

    def _ask_guests(self) -> None:
        """How they are: they have been answering another process until now."""
        for target in [d.target for d in self._displays if d.guest and d.target is not None]:
            try:
                self._socket.sendto(status_query(), target)
            except OSError:
                pass  # they also say so every few seconds

    def _common_delay(self, now: float) -> int:
        """The delay for all parts of a wide picture, in milliseconds; 0 leaves it to them.

        Or what scrolls from one display to the next would jump there. It is the one that
        the display with the worst network needs. Those that can't wait themselves, such
        as WLED, are sent their part that much later.
        """
        displays = [d for d in self._displays if self._wide is not None or not d.guest]
        if len(displays) < 2 or (displays[0].whole and not self._wide_here):
            return 0
        return max([packed.LEAST_DELAY_MS] + [
            display.needs_ms for display in displays if now < display.packed_until])

    def _read_answers(self) -> None:
        """Take in what displays say about themselves; the caller holds the lock.

        Our own receiver answers every few seconds. WLED doesn't, so silence
        is not a fault.
        """
        for _ in range(20 * len(self._displays)):
            try:
                raw, sender = self._socket.recvfrom(2048)
            except BlockingIOError:
                return
            except OSError:
                continue  # an earlier packet was refused: nothing listens there
            status = parse_status(raw)
            if status is None:
                continue
            for display in self._displays:
                if display.target == sender:
                    display.answered(status)

    def _write_status(self) -> None:
        now = time.monotonic()
        if now - self._status_written < STATUS_WRITE_SECONDS:
            return
        self._status_written = now
        write_status({'role': 'network',
                      'displays': [display.status() for display in self._displays
                                   if self._wide is not None or not display.guest]})

    def _keep_alive(self) -> None:
        """Resend a picture that isn't changing."""
        # A display that gets only some of the frames can miss the last one
        # when motion stops: look for that more often.
        longest = 0.1 if any(d.every > 1 for d in self._displays) else RESEND_SECONDS
        while True:
            with self._lock:
                if self._closing.is_set():
                    return
                self._read_answers()
                now = time.monotonic()
                self._send([d for d in self._displays if now >= self._resend_at(d)])
                wait = min(self._resend_at(d) for d in self._displays) - now
            self._write_status()
            self._closing.wait(max(0.001, min(wait, longest)))

    @staticmethod
    def _resend_at(display: _Display) -> float:
        return display.last_sent + (3 * display.period if display.behind else RESEND_SECONDS)

    def _keep_looking_up(self, display: _Display) -> None:
        """Keep the address current.

        On a thread of its own because one lookup can take many seconds, and
        neither the render loop nor the resends can wait for it.
        """
        while not self._closing.is_set():
            found = self._look_up(display)
            self._closing.wait(LOOKUP_SECONDS if found else LOOKUP_RETRY_SECONDS)

    def _look_up(self, display: _Display) -> bool:
        try:
            address = socket.gethostbyname(display.address)
        except (OSError, UnicodeError) as exc:
            with self._lock:
                if display.target is None and not self._closing.is_set():
                    display.report(f"could not look up the address: {exc}")
            return False
        with self._lock:
            if self._closing.is_set():
                return True
            first, display.target = display.target is None, (address, display.port)
            if first:
                self._send([display])
        return True
