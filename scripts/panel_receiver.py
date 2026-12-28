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

from src.frame_stream.ddp import DDP_PORT, FrameAssembler  # noqa: E402

CONFIG = Path(__file__).resolve().parent.parent / "config" / "config.json"
NO_SIGNAL_SECONDS = 5.0


class Playout:
    """Decides when each frame is shown, to even out uneven arrival.

    Frames leave at the average rate they arrive at, with RESERVE held back
    to cover a delay. The rate is nudged by how full the reserve is, so the
    two clocks can't drift apart.
    """

    RESERVE = 2
    # Longest the first frame waits for the reserve to fill, so that a still
    # picture resent once a second is shown at once, not two seconds later.
    MAX_WAIT = 0.1
    MAX_QUEUE = 6
    MIN_ARRIVALS = 10  # enough to work out a rate from
    NUDGE = 0.05  # change of rate per frame over or under the reserve

    def __init__(self):
        self.queue = deque()
        self.arrivals = deque(maxlen=60)  # since the last pause
        self.last_arrival = None
        self.settling = False  # just after a pause, held-up frames come at once
        self.interval = 1 / 30  # a guess until frames arrive
        self.guessing = True
        self.due = None  # when the next frame should be shown
        self.filling = False  # waiting for the reserve before starting
        self.ran_dry = False  # a frame was due and there was none
        self.late = 0
        self.skipped = 0
        self.longest_gap = 0.0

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
        if enough or (self.guessing and len(self.arrivals) > self.RESERVE):
            self.guessing = not enough
            self.interval = (now - self.arrivals[0]) / (len(self.arrivals) - 1)

    def push(self, frame, now):
        if self.ran_dry:
            # A pause in a moving picture is a late frame; the second between
            # two copies of a still one is not.
            if len(self.arrivals) >= self.MIN_ARRIVALS:
                self.late += 1
            self.ran_dry = False
        self._measure(now)
        if not self.queue and self.due is None:
            self.due = now + self.MAX_WAIT
            self.filling = True
        self.queue.append(frame)
        if self.filling and len(self.queue) > self.RESERVE:
            self.due = now
        if len(self.queue) > self.MAX_QUEUE:
            self.queue.popleft()
            self.skipped += 1

    def pop(self, now):
        """The frame to show now, or None to leave the panel as it is."""
        if self.due is None or now < self.due:
            return None
        if not self.queue:
            self.due = None  # ran dry: refill the reserve before going on
            self.ran_dry = True
            return None
        frame = self.queue.popleft()
        started, self.filling = self.filling, False
        over = len(self.queue) - self.RESERVE
        step = self.interval * (1 - self.NUDGE * over)
        self.due = (now if started else self.due) + step
        if self.due < now - step:
            self.due = now  # fell far behind; don't rush to catch up
        return frame


class Receiver:
    """Everything between the socket and the panel, for one server."""

    def __init__(self, server, width, height):
        self.server = server
        self.size = (width, height)
        self.refused = 0
        self.last_frame = None  # when the last complete frame arrived
        self._reset()

    def _reset(self):
        self.assembler = FrameAssembler(*self.size)
        self.playout = Playout()
        self.shown = 0

    def handle(self, packet, sender, now):
        if sender != self.server:
            self.refused += 1
            return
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
        """True once, when frames have stopped for NO_SIGNAL_SECONDS."""
        if self.last_frame is None or now - self.last_frame < NO_SIGNAL_SECONDS:
            return False
        self.last_frame = None
        return True

    def report(self):
        """What arrived since the last report, or None if nothing did."""
        self.assembler.flush()
        assembler, playout, shown, refused = (
            self.assembler, self.playout, self.shown, self.refused)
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


def run(matrix, sock, receiver, stopping):
    from PIL import Image

    canvas = matrix.CreateFrameCanvas()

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
            show(Image.frombytes("RGB", receiver.size, frame))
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
                             "configured one; 120 divides evenly by 30 and 60")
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
        receiver = Receiver(server, matrix.width, matrix.height)
        stopping = []
        for name in (signal.SIGINT, signal.SIGTERM):
            signal.signal(name, lambda *_: stopping.append(True))
        print(f"{matrix.width}x{matrix.height} panel, waiting for {server} on "
              f"port {args.port} (Ctrl+C stops)", flush=True)
        try:
            run(matrix, sock, receiver, stopping)
        finally:
            matrix.Clear()
            print(receiver.report() or "nothing arrived", flush=True)


if __name__ == "__main__":
    main()
