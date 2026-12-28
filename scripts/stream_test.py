#!/usr/bin/env python3
"""Send a moving test pattern to a network display.

Runs on the server (any computer with Python and Pillow; no panel needed).
Start scripts/panel_receiver.py on the Pi first, then:

    python3 scripts/stream_test.py --address 192.168.1.50 --size 128x64
    python3 scripts/stream_test.py --address 192.168.1.50 --size 128x64 --fps 60

The pattern moves at the same speed whatever the frame rate, so runs at 30 and
60 fps can be compared by eye. What to look for: the vertical lines should
glide without hopping or tearing, the border should touch all four edges, and
the three blocks should be red, green, blue from the left.

See docs/NETWORK_DISPLAY.md.
"""
from __future__ import annotations

import argparse
import re
import socket
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.frame_stream.ddp import DDP_PORT, MAX_FPS, Packetizer  # noqa: E402

FONT = Path(__file__).resolve().parent.parent / "assets/fonts/PressStart2P-Regular.ttf"
PIXELS_PER_SECOND = 60


def parse_size(text):
    match = re.fullmatch(r"(\d{1,4})x(\d{1,4})", text.strip().lower())
    if not match or not int(match[1]) or not int(match[2]):
        raise argparse.ArgumentTypeError(f"{text!r} is not a size like 128x64")
    return int(match[1]), int(match[2])


def positive(text):
    value = float(text)
    if not 0 < value < float("inf"):
        raise argparse.ArgumentTypeError(f"{text!r} is not more than 0")
    return value


def frame_rate(text):
    value = positive(text)
    if value > MAX_FPS:  # the receiver couldn't tell frames apart after a loss
        raise argparse.ArgumentTypeError(f"{text} is more than {MAX_FPS}")
    return value


class Pattern:
    """Scrolling lines and text, a fixed border, colour blocks, a counter."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        try:
            self.font = ImageFont.truetype(str(FONT), 8)
        except OSError:
            self.font = ImageFont.load_default()
        # One strip that repeats exactly, long enough to cut any frame from.
        text = "LEDMatrix stream test   "
        self.period = 8 * len(text)
        copies = width // self.period + 2
        self.strip = Image.new("RGB", (self.period * copies, height))
        draw = ImageDraw.Draw(self.strip)
        draw.fontmode = "1"
        for x in range(0, self.strip.width, 16):
            draw.line([x, height // 2, x, height], fill=(90, 90, 90))
        for copy in range(copies):
            draw.text((copy * self.period, max(2, height // 4 - 4)), text,
                      font=self.font, fill=(255, 200, 0))

    def frame(self, number, fps):
        shift = round(number * PIXELS_PER_SECOND / fps) % self.period
        image = self.strip.crop((shift, 0, shift + self.width, self.height))
        draw = ImageDraw.Draw(image)
        draw.fontmode = "1"
        block = max(2, min(8, self.height // 6))
        for index, color in enumerate(((255, 0, 0), (0, 255, 0), (0, 0, 255))):
            left = 3 + index * (block + 1)
            draw.rectangle([left, self.height - 3 - block, left + block - 1,
                            self.height - 4], fill=color)
        label = str(number)
        left = self.width - 3 - 8 * len(label)
        draw.rectangle([left - 1, self.height - 12, self.width - 3,
                        self.height - 3], fill=(0, 0, 0))
        draw.text((left, self.height - 11), label, font=self.font, fill=(255, 255, 255))
        draw.rectangle([0, 0, self.width - 1, self.height - 1], outline=(0, 90, 160))
        return image


def stream(sock, target, size, fps, duration):
    """Send the pattern; returns (frames sent, frames sent late)."""
    pattern = Pattern(*size)
    packetizer = Packetizer(*size)
    total = max(1, round(fps * duration))
    late = sent = 0
    start = time.monotonic()
    try:
        for number in range(total):
            packets = packetizer.packets(pattern.frame(number, fps).tobytes())
            due = start + number / fps
            wait = due - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            elif wait < -0.5 / fps:
                late += 1
            for packet in packets:
                sock.sendto(packet, target)
            sent += 1
    except KeyboardInterrupt:
        pass
    return sent, late


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--address", required=True, help="the display's address")
    parser.add_argument("--size", type=parse_size, required=True,
                        help="the display's size in pixels, e.g. 128x64")
    parser.add_argument("--fps", type=frame_rate, default=30,
                        help=f"up to {MAX_FPS}, default 30")
    parser.add_argument("--duration", type=positive, default=30,
                        help="seconds, default 30")
    parser.add_argument("--port", type=int, default=DDP_PORT,
                        help=f"default {DDP_PORT}")
    args = parser.parse_args()

    try:
        address = socket.gethostbyname(args.address)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            print(f"sending {args.size[0]}x{args.size[1]} at {args.fps:g} fps to "
                  f"{address}:{args.port} for {args.duration:g}s (Ctrl+C stops)")
            sent, late = stream(sock, (address, args.port), args.size, args.fps,
                                args.duration)
    except OSError as exc:
        sys.exit(f"could not send to {args.address}: {exc}")
    print(f"frames sent: {sent}   sent late by this computer: {late}")


if __name__ == "__main__":
    main()
