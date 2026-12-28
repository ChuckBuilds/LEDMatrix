# Network display

LEDMatrix can run on one machine and show its picture on another over the
network. This is being built in steps. So far there is a **stream test**: a
server sends a moving test pattern and a Pi shows it on its panel, to find out
how smooth streaming is on your network. The display service can't send its own
picture yet, and nothing here changes a normal install.

## Try it

You need a Pi with LEDMatrix installed and working, and a second computer (the
server) with a checkout of this repository, Python and Pillow.

1. On the Pi, stop the display service and start the receiver with the
   server's address. It uses the panel settings from the Pi's `config.json`.

   ```bash
   sudo systemctl stop ledmatrix
   sudo python3 scripts/panel_receiver.py --server 192.168.1.10
   ```

   It prints the panel's size, and the panel says "No signal".

2. On the server, send the pattern with the Pi's address and that size, at 30
   and then 60 frames per second:

   ```bash
   python3 scripts/stream_test.py --address 192.168.1.50 --size 128x64
   python3 scripts/stream_test.py --address 192.168.1.50 --size 128x64 --fps 60
   ```

3. Five seconds after each run the panel says "No signal" and the receiver
   prints its counts. Press Ctrl+C to stop it, then start the service again:

   ```bash
   sudo systemctl start ledmatrix
   ```

The pattern moves at the same speed at both rates. The vertical lines should
glide without hopping, the border should touch all four edges, and the blocks
should be red, green and blue from the left.

Motion is even only when the panel's refresh rate is the frame rate or a
multiple of it: 100 Hz can't show 30 or 60 frames per second evenly. The
receiver prints the rate the panel really reaches; `--refresh-hz` changes its
limit, for example to 120 for 30, 60 or 120 frames per second.

Moving text also looks slightly soft on any panel, streamed or not, because
your eye follows it while each frame stands still. Compare with
`sudo python3 scripts/scroll_speeds.py --demo 60`, which scrolls on the Pi alone.

## Reading the counts

| Count | Meaning |
| --- | --- |
| shown | Frames put on the panel. Compare with "frames sent" on the server |
| incomplete | Some of the frame's packets were lost, so it was not shown |
| late | Times a moving picture stopped because the next frame was not there |
| skipped | Frames dropped because too many arrived at once after a delay |
| longest gap | Longest time between two complete frames |

A frame that is lost entirely is in no count; it shows up only as the
difference from "frames sent".

Many late and skipped frames with few incomplete ones mean the network delays
packets without losing them, which is typical of Wi-Fi. A wired connection is
the surest fix. On a Pi, Wi-Fi power saving is also worth ruling out, until the
next reboot, with `sudo iw dev wlan0 set power_save off`.

## What the receiver does

- Uses packets only from the server's address, and ignores malformed ones.
- Shows a picture only once all of it has arrived.
- Holds frames back for 0.08 s to even out delays.
- Gives every frame the same number of panel refreshes when the frame rate
  allows it.
- Corrects moving pictures for the order the panel lights its rows, as the
  display service does (`display.scan_order_compensation`).
- Shows "No signal" after five seconds without a frame, and resumes by itself.

The address check stops accidents, not attackers: the format has no password or
encryption, and a sender's address can be faked. Keep the stream on your home
network.

## Frame format

The format is [DDP](http://www.3waylabs.com/ddp/), over UDP port 4048. A
picture is its pixels row by row from the top left, three bytes each (red,
green, blue), split into packets of up to 480 pixels. Numbers are big-endian.

| Byte | Content |
| --- | --- |
| 0 | `0x40`; `0x41` on a picture's last packet, meaning "show it now" |
| 1 | Sequence number, 1 to 15 and round again |
| 2 | `0x0B`: RGB, 8 bits per colour |
| 3 | `0x01`: the display |
| 4–7 | Where these pixels start in the picture, in bytes |
| 8–9 | Number of bytes that follow: 1440, or less in the last packet |
| 10– | The pixels |

DDP doesn't carry the panel's size, so it is set on both ends. The receiver
ignores a picture with a different number of pixels, but it can't tell two
sizes with the same number apart: 256x32 sent to a 128x64 panel shows
scrambled, with clean counts.

**Telling frames apart.** The sequence number goes up by one per packet, so
`(sequence - 1 - offset / 1440) mod 15` is the same for every packet of one
frame. The sender skips up to two numbers between frames, chosen by picture
size, so that this value differs for 15 frames in a row. A receiver can use it
to keep late packets out of the next picture, or ignore it and show what it has
at the "show it now" packet. Our Pi receiver needs the numbers: it ignores
packets sent with sequence number 0, which DDP allows for "not used".

The code is in `src/frame_stream/ddp.py`, which needs only Python's standard
library.
