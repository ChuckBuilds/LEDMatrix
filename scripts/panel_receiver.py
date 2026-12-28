#!/usr/bin/env python3
"""Show frames sent over the network on this Pi's panel.

Runs on the Pi, with the panel settings from its config.json. Tell it which
server to listen to; packets from anywhere else are ignored.

    sudo systemctl stop ledmatrix
    sudo python3 scripts/panel_receiver.py --server 192.168.1.10
    sudo systemctl start ledmatrix

Then run scripts/stream_test.py on the server. Ctrl+C stops the receiver. When
a stream ends, and on exit, it prints what arrived.

Like scroll_speeds.py, it never stops or starts the display service itself.
See docs/NETWORK_DISPLAY.md.
"""
from __future__ import annotations

import argparse
import json
import os
import select
import signal
import socket
import sys
import time
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import scan_order  # noqa: E402
from src.frame_stream.ddp import DDP_PORT, FrameAssembler  # noqa: E402

CONFIG = Path(__file__).resolve().parent.parent / "config" / "config.json"
NO_SIGNAL_SECONDS = 5.0


class Playout:
    """Decides when each frame is shown, to even out uneven arrival.

    Frames are held back for RESERVE_SECONDS, then leave at the average rate
    they arrive at. When that rate goes evenly into the panel's refresh (60
    frames a second on 120 Hz), every frame gets the same number of refreshes;
    the reserve drifting too far from its size is put right by one refresh
    now and then, rather than by making every frame uneven.
    """

    RESERVE_SECONDS = 0.08
    # A gap longer than this is a pause (a still picture), not a slow stream.
    MAX_WAIT = 0.1
    MIN_ARRIVALS = 10  # enough to work out a rate from
    EVEN = 0.04  # how near a whole number of refreshes counts as even
    CORRECT_EVERY = 10  # frames between corrections
    DRAWING = 0.001  # a frame due less than this before a refresh misses it
    NUDGE = 0.02  # change of rate per frame off the reserve, when not even

    def __init__(self, refresh_hz=100.0):
        self.queue = deque()
        self.arrivals = deque(maxlen=60)  # since the last pause
        self.last_arrival = None
        self.settling = False  # just after a pause, held-up frames come at once
        self.interval = 1 / 30  # a guess until frames arrive
        self.guessing = True
        self.refresh = 1 / refresh_hz  # seconds; measured as frames are shown
        self.last_shown = None
        self.due = None  # when the next frame should be shown
        self.ran_dry = False  # a frame was due and there was none
        self.since_correction = 0
        self.late = 0
        self.skipped = 0
        self.longest_gap = 0.0

    def room(self, now):
        """Whether the panel refreshes again before the next frame is due.

        Asked right after a refresh. When frames don't divide evenly into
        refreshes, some stay up for one more than others.
        """
        return self.due is not None and self.due + self.DRAWING > now + self.refresh

    @property
    def reserve(self):
        """How many frames to have waiting."""
        return max(2, round(self.RESERVE_SECONDS / self.interval))

    def _measure(self, now):
        """Update the arrival rate, leaving out pauses and the rush after one."""
        gap = 0.0 if self.last_arrival is None else now - self.last_arrival
        self.last_arrival = now
        self.longest_gap = max(self.longest_gap, gap)
        if gap > self.MAX_WAIT:
            self.settling = True
        elif gap >= self.interval / 4:
            self.settling = False
        if self.settling:
            self.arrivals.clear()
        self.arrivals.append(now)
        enough = len(self.arrivals) >= self.MIN_ARRIVALS
        if enough or (self.guessing and len(self.arrivals) > 2):
            self.guessing = not enough
            self.interval = max(0.001, (now - self.arrivals[0])
                                / (len(self.arrivals) - 1))

    def push(self, frame, now):
        if self.ran_dry:
            # A pause in a moving picture is a late frame; the second between
            # two copies of a still one is not.
            if len(self.arrivals) >= self.MIN_ARRIVALS:
                self.late += 1
            self.ran_dry = False
        self._measure(now)
        if self.due is None:
            self.due = now + self.RESERVE_SECONDS
        self.queue.append(frame)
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
        frame = self.queue.popleft()
        self.due += self.interval
        return frame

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

        over = len(self.queue) - self.reserve
        refreshes = self.interval / self.refresh
        whole = max(1, round(refreshes))
        if abs(refreshes - whole) > self.EVEN * whole:
            due = self.due - self.interval * self.NUDGE * over
            self.due = max(due, now)
            return
        self.since_correction += 1
        slack = max(2, self.reserve // 2)
        if abs(over) > slack and self.since_correction >= self.CORRECT_EVERY:
            self.since_correction = 0
            if over < 0:
                whole += 1
            elif whole > 1:
                whole -= 1
            else:
                self.queue.popleft()
                self.skipped += 1
        # Ready part of a refresh early, to be drawn in time for the next one.
        self.due = now + (whole - 0.75) * self.refresh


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
        self.history = deque(maxlen=max((lag for _, _, lag in self.bands), default=1))
        self.image = None  # what is up now
        self.since = 0.0

    def compose(self, image, now, refresh):
        """What to show so that ``image`` appears on the next refresh."""
        if self.image is not None:
            passed = int((now - self.since) / refresh) + 1
            self.history.extendleft([self.image] * min(passed, self.history.maxlen))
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
        self.playout = Playout(self.refresh_hz)
        self.shown = 0

    def handle(self, packet, sender, now):
        if sender != self.server:
            self.refused += 1
            return
        self.last_packet = now
        frame = self.assembler.add(packet, now)
        if frame is not None:
            self.last_frame = now
            self.playout.push(frame, now)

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

    def report(self):
        """What arrived since the last report, or None if nothing did."""
        self.assembler.flush()
        assembler, playout, shown, refused = (
            self.assembler, self.playout, self.shown, self.refused)
        self.refresh_hz = 1 / playout.refresh
        self._reset()
        self.refused = 0
        if not (assembler.complete or assembler.incomplete or assembler.malformed
                or refused):
            return None
        lines = [
            f"frames shown:       {shown}",
            f"frames incomplete:  {assembler.incomplete}  (packets lost on the way)",
            f"frames late:        {playout.late}  (the panel had to wait)",
            f"frames skipped:     {playout.skipped}  (too many arrived at once)",
            f"longest gap:        {playout.longest_gap * 1000:.0f} ms between frames",
            f"panel refresh:      {1 / playout.refresh:.0f} Hz",
        ]
        if assembler.malformed:
            lines.append(f"packets not usable: {assembler.malformed}  (is the sender "
                         f"set to {self.size[0]}x{self.size[1]}?)")
        if refused:
            lines.append(f"packets refused:    {refused}  (not from {self.server})")
        return "\n".join(lines)


def load_config(path):
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        sys.exit(f"could not read the panel settings: {exc}")
    if not isinstance(config, dict):
        sys.exit(f"{path} is not a LEDMatrix config")
    return config


def open_matrix(config, refresh_hz=None):
    """The panel, opened with the options the display service would use."""
    try:
        from src.display_manager import DisplayManager, RGBMatrix, RGBMatrixOptions
        from src.matrix_support import library_refusals, refusal_message
        from src.pi5_matrix_support import is_raspberry_pi_5
    except ImportError as exc:
        sys.exit(f"could not load the display stack ({exc}); is rgbmatrix "
                 "installed on this machine?")
    display = config.get("display") or {}
    refused = refusal_message(library_refusals(
        display.get("hardware"), display.get("runtime"), pi5=is_raspberry_pi_5()))
    if refused:
        sys.exit(refused)
    options = DisplayManager.apply_matrix_options(RGBMatrixOptions(), config)
    if refresh_hz is not None:
        options.limit_refresh_rate_hz = refresh_hz
    if os.geteuid() != 0:
        # Works for members of the gpio group, but the library can only time
        # the panel in software then.
        print("not running as root: colours and flicker will be worse than "
              "with sudo", flush=True)
        options.disable_hardware_pulsing = True
    try:
        return RGBMatrix(options=options)
    except Exception as exc:  # hardware dependent
        sys.exit(f"could not open the panel ({exc}).\nIf the display service is "
                 "running, stop it first:\n    sudo systemctl stop ledmatrix")


def no_signal_image(width, height):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"
    font = ImageFont.load_default()
    left, top, right, bottom = draw.textbbox((0, 0), "No signal", font=font)
    draw.text(((width - right - left) // 2, (height - bottom - top) // 2),
              "No signal", font=font, fill=(200, 60, 0))
    return image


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


def run(matrix, sock, receiver, stopping, bands=None):
    from PIL import Image

    canvas = matrix.CreateFrameCanvas()
    order = ScanOrder(bands)

    def show(image):
        nonlocal canvas
        canvas.SetImage(image)
        canvas = matrix.SwapOnVSync(canvas)

    idle = no_signal_image(*receiver.size)
    show(idle)
    while not stopping:
        now = time.monotonic()
        due = receiver.playout.due
        wait = 0.25 if due is None else min(0.25, max(0.0, due - now))
        if select.select([sock], [], [], wait)[0]:
            # Bounded, so a flood of packets can't stop the panel updating.
            for _ in range(200):
                try:
                    packet, sender = sock.recvfrom(2048)
                except BlockingIOError:
                    break
                receiver.handle(packet, sender[0], time.monotonic())
        now = time.monotonic()
        frame = receiver.next_frame(now)
        if frame is not None:
            show_frame(Image.frombytes("RGB", receiver.size, frame),
                       receiver.playout, order, show)
        elif receiver.playout.ran_dry and (owed := order.pause()) is not None:
            show(owed)
        elif receiver.signal_lost(now):
            show(idle)
            print(f"no signal\n{receiver.report()}\n", flush=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True,
                        help="address of the server; other senders are ignored")
    parser.add_argument("--port", type=int, default=DDP_PORT,
                        help=f"default {DDP_PORT}")
    parser.add_argument("--config", default=CONFIG,
                        help="config.json with the panel settings "
                             "(default: this checkout's)")
    parser.add_argument("--refresh-hz", type=int,
                        help="use this panel refresh limit instead of the "
                             "configured one; use the frame rate or a multiple of it")
    args = parser.parse_args()

    try:
        server = socket.gethostbyname(args.server)
    except OSError as exc:
        sys.exit(f"could not look up {args.server}: {exc}")
    config = load_config(args.config)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        sock.setblocking(False)
        try:
            sock.bind(("", args.port))
        except OSError as exc:
            sys.exit(f"could not listen on port {args.port}: {exc}")
        matrix = open_matrix(config, args.refresh_hz)
        from src.common.frame_timing import measure_refresh_hz
        refresh_hz = measure_refresh_hz(matrix, 2.0) or 100.0
        receiver = Receiver(server, matrix.width, matrix.height, refresh_hz)
        display = config.get("display") or {}
        bands = scan_order.scan_lag_bands(
            display.get("hardware") or {}, matrix.height,
            display.get("scan_order_compensation", "auto"))
        stopping = []
        for name in (signal.SIGINT, signal.SIGTERM):
            signal.signal(name, lambda *_: stopping.append(True))
        print(f"{matrix.width}x{matrix.height} panel at {refresh_hz:.0f} Hz, waiting for {server} on "
              f"port {args.port} (Ctrl+C stops)", flush=True)
        print("scan-order correction: " + (", ".join(
            f"rows {top}-{bottom - 1} {lag} refresh(es) behind while moving"
            for top, bottom, lag in bands) if bands else "off"), flush=True)
        try:
            run(matrix, sock, receiver, stopping, bands)
        finally:
            matrix.Clear()
            print(receiver.report() or "nothing arrived", flush=True)


if __name__ == "__main__":
    main()
