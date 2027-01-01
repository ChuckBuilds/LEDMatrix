"""Shows a picture sent by another LEDMatrix on this device's panels.

The display service runs this instead of plugins when ``display.receiver`` is
enabled (see run.py), and ``scripts/panel_receiver.py`` runs it by hand. The
panels are opened by DisplayManager, so the settings, the web preview and the
hardware status work as they do for plugins.
"""

import copy
import select
import signal
import socket
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Tuple

from PIL import Image

from src import __version__, display_watchdog, scan_order
from src.display_geometry import (
    DEFAULT_CHAIN_LENGTH, DEFAULT_COLS, DEFAULT_PARALLEL, DEFAULT_ROWS,
)
from src.frame_stream.ddp import FrameAssembler, status_packet, status_query
from src.frame_stream.devices import board_model
from src.frame_stream.packed import FORMAT, MAGIC, Unpacker
from src.frame_stream.settings import ReceiverSettings, receiver_settings
from src.frame_stream.status import write_status
from src.logging_config import get_logger

logger = get_logger(__name__)

NO_SIGNAL_SECONDS = 5.0
#: How often the server is told what is being shown here.
STATUS_SECONDS = 5.0
ANSWER_SECONDS = 0.5  # between answers to anyone who asks
#: How often the server's name is looked up while nothing arrives from it.
LOOKUP_SECONDS = 10.0


class Playout:
    """Decides when each frame is shown, to even out uneven arrival.

    Frames are held back for RESERVE_SECONDS, then leave at the average rate
    they arrive at. When that rate goes evenly into the panel's refresh (60
    frames a second on 120 Hz), every frame gets the same number of refreshes;
    the reserve drifting too far from its size is put right by one refresh
    now and then, rather than by making every frame uneven.

    Frames that say when they were sent (src/frame_stream/packed.py) are held back for
    longer when the network needs it: a little more than the spread between the quickest
    and the slowest of the last WINDOW_SECONDS. Each is then due that long after it was
    sent, and a lost one leaves its time to the one before it. The server sets the delay
    itself for displays side by side, which have to agree.
    """

    RESERVE_SECONDS = 0.08
    MAX_RESERVE_SECONDS = 0.5
    MARGIN_SECONDS = 0.04  # on top of the spread
    WINDOW_SECONDS = 30
    # A gap longer than this is a pause (a still picture), not a slow stream.
    MAX_WAIT = 0.1
    MIN_ARRIVALS = 10  # enough to work out a rate from
    EVEN = 0.04  # how near a whole number of refreshes counts as even
    CORRECT_EVERY = 10  # frames between corrections
    DRAWING = 0.001  # a frame due less than this before a refresh misses it
    NUDGE = 0.02  # change of rate per frame off the reserve, when not even

    def __init__(self, refresh_hz=100.0):
        self.queue: Deque[Tuple[bytes, float]] = deque()  # and when it was sent
        self.stream: Optional[int] = None  # on whose clock; None: when it arrived, on ours
        # For each of the last seconds, the least and most that frames took, plus the
        # unknown difference between the two clocks.
        self.took: Deque[List[float]] = deque()
        self.least = 0.0
        self.reserve_seconds = self.RESERVE_SECONDS
        self.needs_seconds = self.RESERVE_SECONDS  # what this network asks for
        self.sent = None  # of the frame popped last
        self.span = 1 / 30  # how long that one stays up
        # When frames arrived, or were sent, and their numbers; since the last pause.
        self.arrivals: Deque[Tuple[float, int]] = deque(maxlen=60)
        self.number = 0
        self.last_arrival = None
        self.settling = False  # just after a pause, held-up frames come at once
        self.interval = 1 / 30  # a guess until frames arrive
        self.guessing = True
        self.refresh = 1 / refresh_hz  # seconds; measured as frames are shown
        self.last_shown = None
        self.due = None  # when the next frame should be shown
        self.target = None  # the refresh it is meant for, when frames are even
        self.ran_dry = False  # a frame was due and there was none
        self.since_correction = 0
        self.popped = None  # when the frame being drawn was handed out
        self.drawing = 0.0  # seconds from there to being ready for the panel
        self.late = 0
        self.skipped = 0
        self.longest_gap = 0.0
        self.arrived = None

    def room(self, now):
        """Whether the panel refreshes again before the next frame is due.

        Asked right after a refresh. When frames don't divide evenly into
        refreshes, some stay up for one more than others.
        """
        if self.target is not None:
            # Time to draw twice: what goes up in between, and the next frame.
            again = now + (int(self.drawing / self.refresh) + 1) * self.refresh
            return again + self.drawing + self.DRAWING <= self.target
        return self.due is not None and self.due + self.DRAWING > now + self.refresh

    @property
    def reserve(self):
        """How many frames to have waiting."""
        return max(2, round(self.reserve_seconds / self.interval))

    def _adjust(self, now, sent, stream, delay):
        """Work out the reserve from how long this frame took."""
        if stream != self.stream:
            self.stream = stream
            self.took.clear()
            self.arrivals.clear()
            self.last_arrival = None
            self.queue = deque((frame, sent) for frame, _ in self.queue)
        if stream is None:
            self.least = 0.0
            self.reserve_seconds = self.needs_seconds = self.RESERVE_SECONDS
            return
        took = now - sent
        if self.took and now - self.took[-1][0] < 1:
            self.took[-1][1:] = min(self.took[-1][1], took), max(self.took[-1][2], took)
        else:
            self.took.append([now, took, took])
            while now - self.took[0][0] > self.WINDOW_SECONDS:
                self.took.popleft()
        self.least = min(low for _, low, _ in self.took)
        spread = max(high for _, _, high in self.took) - self.least
        self.needs_seconds = self._within(spread + self.MARGIN_SECONDS)
        self.reserve_seconds = self._within(delay) if delay else self.needs_seconds

    def _within(self, seconds):
        return min(self.MAX_RESERVE_SECONDS, max(self.RESERVE_SECONDS, seconds))

    def _measure(self, now, number):
        """Update the arrival rate, leaving out pauses and the rush after one.

        ``now`` is when a frame was sent, if it says so: the rate is the same."""
        gap = 0.0 if self.last_arrival is None else now - self.last_arrival
        self.last_arrival = now
        if gap > self.MAX_WAIT:
            self.settling = True
        elif gap >= self.interval / 4:
            self.settling = False
        if self.settling:
            self.arrivals.clear()
        self.arrivals.append((now, number))
        enough = len(self.arrivals) >= self.MIN_ARRIVALS
        if enough or (self.guessing and len(self.arrivals) > 2):
            self.guessing = not enough
            first, first_number = self.arrivals[0]
            self.interval = max(0.001, (now - first) / (number - first_number))

    def push(self, frame, now, sent=None, stream=None, number=None, delay=0.0):
        """``sent`` is on the sender's clock, which ``stream`` stands for; ``number``
        counts the lost frames as well, and ``delay`` is the one the server sets."""
        self._adjust(now, sent, stream, delay)
        sent = now if stream is None else sent
        self.longest_gap = max(self.longest_gap, now - (self.arrived or now))
        self.arrived = now
        if self.ran_dry:
            # A pause in a moving picture is a late frame; the second between
            # two copies of a still one is not.
            if len(self.arrivals) >= self.MIN_ARRIVALS:
                self.late += 1
            self.ran_dry = False
        self.number = self.number + 1 if number is None else number
        self._measure(sent, self.number)
        if self.due is None:
            self.due = max(now, sent + self.least + self.reserve_seconds)
        self.queue.append((frame, sent))
        # Far more than the reserve only adds delay.
        while len(self.queue) > 2 * self.reserve + 2:
            self.queue.popleft()
            self.skipped += 1

    def pop(self, now):
        """The frame to show now, or None to leave the panel as it is."""
        if self.due is None or now < self.due:
            return None
        if not self.queue:
            self.due = None  # ran dry: refill the reserve before going on
            self.ran_dry = True
            self.last_shown = None
            return None
        frame, self.sent = self.queue.popleft()
        steps = 1
        if self.stream is not None and self.queue:
            # More than one frame's time to the next: some were lost in between. But no
            # longer than until that one is due, when this one is late itself.
            due = self.queue[0][1] + self.least + self.reserve_seconds
            steps = max(1, round(min(self.queue[0][1] - self.sent, due - now) / self.interval))
        self.span = steps * self.interval
        self.due += self.span
        self.popped = now
        return frame

    def drawn(self, now):
        """The frame from pop() is ready, and waits for the panel's refresh."""
        if self.popped is not None:
            self.drawing += 0.1 * (now - self.popped - self.drawing)
            self.popped = None  # once: it may be shown again for scan order

    def shown(self, now):
        """The frame from pop() has just appeared: work out the next one's time.

        Called right after the panel's refresh, which is what frames are
        lined up with.
        """
        if self.last_shown is not None:
            count = round((now - self.last_shown) / self.refresh)
            if count >= 1:
                measured = (now - self.last_shown) / count
                self.refresh += 0.02 * (measured - self.refresh)
        self.last_shown = now

        if self.stream is None:
            over = len(self.queue) - self.reserve
            slack = max(2, self.reserve // 2)
        else:
            # Not by the queue, which is meant to run down while the network stalls.
            over = (now - self.sent - self.least - self.reserve_seconds) / self.interval
            over, slack = max(-5.0, min(5.0, over)), self.refresh / self.interval
        refreshes = self.span / self.refresh
        whole = max(1, round(refreshes))
        if abs(refreshes - whole) > self.EVEN * whole:
            due = self.due - self.interval * self.NUDGE * over
            self.due = max(due, now)
            self.target = None
            return
        self.since_correction += 1
        if abs(over) > slack and self.since_correction >= self.CORRECT_EVERY:
            self.since_correction = 0
            if over < 0:
                whole += 1
            elif whole > 1:
                whole -= 1
            elif self.queue:
                self.queue.popleft()
                self.skipped += 1
        # Early enough to be drawn in time for its refresh. That takes a fast
        # Pi next to nothing; a Pi Zero W can need more than a refresh, and
        # without the time for it every frame would stay up one too long.
        early = max(0.75, self.drawing / self.refresh + 0.4)
        self.due = now + max(0.0, whole - early) * self.refresh
        self.target = now + whole * self.refresh


class ScanOrder:
    """Lines up the halves of a panel in a moving picture (src/scan_order.py).

    The display service does this when it drives the panel itself. Here it is
    the receiver's job: it goes by the panel's refreshes, which only this end
    can see. Rows that lag two refreshes show what the others did two
    refreshes ago, however long each frame stayed up. A picture following a
    pause is shown as it is.
    """

    def __init__(self, bands):
        self.bands = bands or ()
        # What was up on each of the last refreshes, newest first.
        self.most = max((lag for _, _, lag in self.bands), default=1)
        self.history: Deque[Image.Image] = deque(maxlen=self.most)
        self.image = None  # what is up now
        self.since = 0.0

    def compose(self, image, now, refresh):
        """What to show so that ``image`` appears on the next refresh."""
        if self.image is not None:
            passed = int((now - self.since) / refresh) + 1
            self.history.extendleft([self.image] * min(passed, self.most))
        self.image = image
        return scan_order.compose(image, list(self.history), self.bands)

    def appeared(self, now):
        self.since = now

    @property
    def lagging(self):
        """Whether some rows don't show the current picture yet."""
        return bool(self.bands) and any(old is not self.image for old in self.history)

    def pause(self):
        """Motion has stopped: the picture still to be completed, or None."""
        owed = self.image if self.lagging else None
        self.history.clear()
        self.image = None
        return owed


class Receiver:
    """Everything between the socket and the panel, for one server."""

    def __init__(self, server, width, height, refresh_hz=100.0):
        self.server = server
        self.refresh_hz = refresh_hz
        self.size = (width, height)
        self.refused = 0
        self.last_frame = None  # when the last complete frame arrived
        self.last_packet = None  # when the server last sent anything
        self._reset()

    def _reset(self):
        self.assembler = FrameAssembler(*self.size)
        self.unpacker = Unpacker(*self.size)
        self.playout = Playout(self.refresh_hz)
        self.shown = 0

    def handle(self, packet, sender, now):
        if sender != self.server:
            self.refused += 1
            return
        self.last_packet = now
        if packet.startswith(MAGIC):
            packed = self.unpacker.add(packet)
            if packed is not None:
                self.last_frame = now
                self.playout.push(packed.rgb, now, packed.sent, packed.stream, packed.number,
                                  packed.delay)
            return
        frame = self.assembler.add(packet, now)
        if frame is not None:
            self.last_frame = now
            self.playout.push(frame, now)

    def _count(self, what):
        return getattr(self.assembler, what) + getattr(self.unpacker, what)

    def next_frame(self, now):
        frame = self.playout.pop(now)
        if frame is not None:
            self.shown += 1
        return frame

    def signal_lost(self, now):
        """True once, when frames have stopped for NO_SIGNAL_SECONDS.

        Also when packets stop without one frame ever being complete (a wrong
        size, a very poor connection): that is when the counts matter most.
        """
        since = self.last_packet if self.last_frame is None else self.last_frame
        if since is None or now - since < NO_SIGNAL_SECONDS:
            return False
        self.last_frame = self.last_packet = None
        return True

    def status(self):
        """What the server is told, for its web interface."""
        playout = self.playout
        return {'width': self.size[0], 'height': self.size[1],
                'refresh_hz': round(1 / playout.refresh, 1),
                'version': __version__, 'model': board_model(),
                'packed': FORMAT, 'delay_ms': round(playout.reserve_seconds * 1000),
                'needs_ms': round(playout.needs_seconds * 1000),
                'shown': self.shown, 'incomplete': self._count('incomplete'),
                'unusable': self._count('malformed'), 'late': playout.late,
                'skipped': playout.skipped,
                'longest_gap_ms': round(playout.longest_gap * 1000)}

    def report(self):
        """What arrived since the last report, or None if nothing did."""
        self.assembler.flush()
        self.unpacker.flush()
        complete, incomplete, malformed = map(
            self._count, ('complete', 'incomplete', 'malformed'))
        playout, shown, refused = self.playout, self.shown, self.refused
        self.refresh_hz = 1 / playout.refresh
        self._reset()
        self.refused = 0
        if not (complete or incomplete or malformed or refused):
            return None
        lines = [
            f"frames shown:       {shown}",
            f"frames incomplete:  {incomplete}  (packets lost on the way)",
            f"frames late:        {playout.late}  (the panel had to wait)",
            f"frames skipped:     {playout.skipped}  (too many arrived at once)",
            f"longest gap:        {playout.longest_gap * 1000:.0f} ms between frames",
            f"held back for:      {playout.reserve_seconds * 1000:.0f} ms",
            f"panel refresh:      {1 / playout.refresh:.0f} Hz",
        ]
        if malformed:
            lines.append(f"packets not usable: {malformed}  (is the sender "
                         f"set to {self.size[0]}x{self.size[1]}?)")
        if refused:
            lines.append(f"packets refused:    {refused}  (not from {self.server})")
        return "\n".join(lines)


def show_frame(image, playout, order, show, clock=time.monotonic):
    """Show one frame, then its lagging rows on the refreshes after it.

    ``show`` returns right after the refresh it appears on. A step there is no
    time for is left out: the next frame matters more.
    """
    show(order.compose(image, clock(), playout.refresh))
    order.appeared(clock())
    playout.shown(clock())
    while order.lagging and playout.room(clock()):
        show(order.compose(image, clock(), playout.refresh))
        order.appeared(clock())


def panel_layout(display: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The panel settings a server can copy, or None.

    None with a pixel mapper of its own: the web interface has no field for it.
    """
    hardware = display.get('hardware') or {}
    if hardware.get('pixel_mapper_config'):
        return None
    return {'rows': hardware.get('rows', DEFAULT_ROWS),
            'cols': hardware.get('cols', DEFAULT_COLS),
            'chain_length': hardware.get('chain_length', DEFAULT_CHAIN_LENGTH),
            'parallel': hardware.get('parallel', DEFAULT_PARALLEL),
            'orientation': hardware.get('orientation', 'normal')}


class PanelReceiver:
    """The receiver's main loop: socket in, panels out."""

    def __init__(self, display: Any, sock: socket.socket, settings: ReceiverSettings,
                 refresh_hz: float, say: Callable[[str], None] = logger.info) -> None:
        self.display = display
        self.sock = sock
        self.settings = settings
        self.say = say
        self.matrix = display.matrix
        self.receiver = Receiver('', self.matrix.width, self.matrix.height, refresh_hz)
        config = display.config.get('display') or {}
        bands = scan_order.scan_lag_bands(
            config.get('hardware') or {}, self.matrix.height,
            config.get('scan_order_compensation', 'auto'))
        self.order = ScanOrder(bands)
        self.canvas = self.matrix.CreateFrameCanvas()
        self.stopping = False
        self._idle: Optional[Image.Image] = None  # "No signal", while it is up
        self._idle_ip: Optional[str] = None  # the address it shows
        self._next_address = 0.0
        self._panels = panel_layout(config)
        self._next_lookup = 0.0
        self._lookup_failed = False
        self._next_status = 0.0
        self._next_answer = 0.0
        self._next_file = 0.0
        self._received_at: Optional[float] = None  # time.time()

    def stop(self, *_args: Any) -> None:
        self.stopping = True

    def run(self) -> None:
        watchdog = display_watchdog.watchdog
        watchdog.bind_render_thread()
        self._show_no_signal()
        while not self.stopping:
            watchdog.loop_pass()
            if self.receiver.last_packet is None:
                self._look_up_server()
            self._refresh_address()
            self._receive()
            self._present()
            self._write_status()

    def _refresh_address(self) -> None:
        """Keep the address under "No signal" right: at boot Wi-Fi is often later."""
        now = time.monotonic()
        if self._idle is None or now < self._next_address:
            return
        self._next_address = now + LOOKUP_SECONDS
        if self.display.local_ip(self.receiver.server) != self._idle_ip:
            self._show_no_signal()

    def _look_up_server(self) -> None:
        """Find the server's address; again now and then, as it can change.

        Only while nothing arrives from it: a lookup can take seconds.
        """
        now = time.monotonic()
        if now < self._next_lookup:
            return
        self._next_lookup = now + LOOKUP_SECONDS
        try:
            address = socket.gethostbyname(self.settings.server)
        except (OSError, UnicodeError) as exc:
            if not self._lookup_failed:
                self.say(f"could not look up {self.settings.server}: {exc}; trying again")
            self._lookup_failed = True
            return
        self._lookup_failed = False
        if address != self.receiver.server:
            self.receiver.server = address
            self.say(f"waiting for a picture from {address}")

    def _receive(self) -> None:
        due = self.receiver.playout.due
        wait = 0.25 if due is None else min(0.25, max(0.0, due - time.monotonic()))
        if not select.select([self.sock], [], [], wait)[0]:
            return
        # Bounded, so a flood of packets can't stop the panel updating.
        for _ in range(200):
            try:
                packet, sender = self.sock.recvfrom(2048)
            except BlockingIOError:
                return
            except OSError:
                continue  # a status that could not be delivered
            now = time.monotonic()
            if packet == status_query():
                # Anyone may ask, so that a display can be found before it is
                # set up; only now and then, so that it can't be kept busy.
                if now >= self._next_answer:
                    self._next_answer = now + ANSWER_SECONDS
                    self._send_status(sender)
                continue
            self.receiver.handle(packet, sender[0], now)
            if sender[0] == self.receiver.server and now >= self._next_status:
                self._next_status = now + STATUS_SECONDS
                self._send_status(sender)

    def _send_status(self, server: Tuple[str, int]) -> None:
        try:
            self.sock.sendto(status_packet(
                {**self.receiver.status(), 'panels': self._panels,
                 'yours': server[0] == self.receiver.server}), server)
        except OSError:
            pass  # the server only shows it; the picture matters more

    def _write_status(self) -> None:
        now = time.monotonic()
        if now < self._next_file:
            return
        self._next_file = now + STATUS_SECONDS
        write_status({'role': 'receiver', 'server': self.settings.server,
                      'received_at': self._received_at, **self.receiver.status()})

    def _present(self) -> None:
        now = time.monotonic()
        playout = self.receiver.playout
        frame = self.receiver.next_frame(now)
        if frame is not None:
            self._received_at = time.time()
            image = Image.frombytes('RGB', self.receiver.size, frame)
            self._idle = None
            moving = len(playout.arrivals) >= playout.MIN_ARRIVALS
            show_frame(image, playout, self.order, self._swap)
            self.display.mirror(image, moving)
        elif playout.ran_dry and (owed := self.order.pause()) is not None:
            self._swap(owed)
        elif self.receiver.signal_lost(now):
            self.say(f"no signal from {self.receiver.server}\n{self.receiver.report()}")
            self._received_at, self._next_file = None, 0.0  # say so at once
            self._show_no_signal()
        elif self._idle is not None:
            # The preview is throttled, and its age tells the web interface
            # that the display is alive: keep offering it the picture.
            self.display.mirror(self._idle, False)

    def _swap(self, image: Image.Image) -> None:
        self.canvas.SetImage(image)
        self.receiver.playout.drawn(time.monotonic())
        self.canvas = self.matrix.SwapOnVSync(self.canvas)

    def _show_no_signal(self) -> None:
        # With the address, because that is what the server needs to be told.
        self._idle_ip = self.display.local_ip(self.receiver.server)
        self._idle = image = self.display.message_image(
            ["No signal", *([self._idle_ip] if self._idle_ip else [])])
        self._swap(image)
        self.display.mirror(image, False)


def panel_config(config: Mapping[str, Any], *, refresh_hz: Optional[int] = None,
                 software_timing: bool = False) -> Dict[str, Any]:
    """The display service's config, with what would change the picture taken out.

    The server has already copied the picture for a double-sided display, and
    a display that shows a picture doesn't send one on.
    """
    display = copy.deepcopy(dict(config.get('display') or {}))
    display.pop('output', None)
    display.pop('double_sided', None)
    hardware = display['hardware'] = dict(display.get('hardware') or {})
    if refresh_hz is not None:
        hardware['limit_refresh_rate_hz'] = refresh_hz
    if software_timing:
        hardware['disable_hardware_pulsing'] = True
    return {**config, 'display': display}


def run_receiver(config: Mapping[str, Any], settings: ReceiverSettings,
                 say: Callable[[str], None] = logger.info,
                 fail_without_panel: bool = False, **overrides: Any) -> Optional[str]:
    """Show the server's picture until SIGINT or SIGTERM.

    Returns the closing counts, or None when nothing arrived. When the panels
    can't be opened it waits to be stopped, or with ``fail_without_panel``
    raises RuntimeError.
    """
    from src.common.frame_timing import measure_refresh_hz
    from src.display_manager import DisplayManager

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        sock.setblocking(False)
        sock.bind(('', settings.port))
        display = DisplayManager(panel_config(config, **overrides),
                                 suppress_test_pattern=True)
        stopped: List[bool] = []
        for name in (signal.SIGINT, signal.SIGTERM):
            signal.signal(name, lambda *_: stopped.append(True))
        try:
            if display.matrix is None:
                if fail_without_panel:
                    raise RuntimeError("could not open the panels; the reason is above")
                # Already logged, and shown in the web interface. Exiting would
                # have systemd start us into the same failure every 10 seconds.
                display_watchdog.watchdog.bind_render_thread()
                while not stopped:
                    display_watchdog.watchdog.loop_pass()
                    time.sleep(0.5)
                return None
            refresh_hz = measure_refresh_hz(display.matrix, 2.0) or 100.0
            panels = PanelReceiver(display, sock, settings, refresh_hz, say)
            for name in (signal.SIGINT, signal.SIGTERM):
                signal.signal(name, panels.stop)
            panels.stopping = bool(stopped)
            say(f"{display.matrix.width}x{display.matrix.height} panel at "
                f"{refresh_hz:.0f} Hz, listening on port {settings.port}")
            panels.run()
            report: Optional[str] = panels.receiver.report()
            return report
        finally:
            display_watchdog.watchdog.stopping()
            display.cleanup()


def main(config: Mapping[str, Any]) -> None:
    """The display service, as a receiver."""
    settings = receiver_settings(config)
    if settings is None:
        raise ValueError("display.receiver is not enabled")
    logger.info("Showing the picture sent by %s; plugins do not run on this device",
                settings.server)
    report = run_receiver(config, settings)
    if report:
        logger.info("Stopped\n%s", report)
