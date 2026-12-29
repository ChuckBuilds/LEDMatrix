#!/usr/bin/env python3
"""Show a picture sent over the network on this Pi's panel, by hand.

For a display that does this every day, set display.receiver in config.json
instead and leave it to the display service. This is for trying things out: it
prints what arrived when a stream ends, and on exit.

    sudo systemctl stop ledmatrix
    sudo python3 scripts/panel_receiver.py --server 192.168.1.10
    sudo systemctl start ledmatrix

Then run scripts/stream_test.py on the server. Ctrl+C stops the receiver. Like
scroll_speeds.py, it never stops or starts the display service itself.
See docs/NETWORK_DISPLAY.md.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.frame_stream.ddp import DDP_PORT  # noqa: E402
from src.frame_stream.receiver import run_receiver  # noqa: E402
from src.frame_stream.settings import ReceiverSettings  # noqa: E402

CONFIG = Path(__file__).resolve().parent.parent / "config" / "config.json"


def load_config(path):
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        sys.exit(f"could not read the panel settings: {exc}")
    if not isinstance(config, dict):
        sys.exit(f"{path} is not a LEDMatrix config")
    return config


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

    software_timing = os.geteuid() != 0
    if software_timing:
        # Works for members of the gpio group, but the library can only time
        # the panel in software then.
        print("not running as root: colours and flicker will be worse than "
              "with sudo", flush=True)
    try:
        report = run_receiver(
            load_config(args.config), ReceiverSettings(args.server, args.port),
            say=lambda text: print(text, flush=True),
            fail_without_panel=True, refresh_hz=args.refresh_hz, software_timing=software_timing)
    except ImportError as exc:
        sys.exit(f"could not load the display stack ({exc}); is rgbmatrix "
                 "installed on this machine?")
    except RuntimeError as exc:
        sys.exit(str(exc))
    except OSError as exc:
        sys.exit(f"could not listen on port {args.port}: {exc}\nIf the display "
                 "service is running, stop it first:\n    sudo systemctl stop ledmatrix")
    print(report or "nothing arrived")


if __name__ == "__main__":
    main()
