# Network display

Beta. Run LEDMatrix on one machine (the **server**) and show its picture on a
Raspberry Pi with panels (the **display**) over your network. The server does
the work: plugins, downloads, drawing, the web interface. The display only shows
the finished picture.

| You want | Use |
| --- | --- |
| One Pi that does everything | The [normal installation](../README.md#install). Nothing on this page applies, and nothing changes unless you turn it on |
| Plugins on a PC, NAS or home server, panels on a Pi | This page, with the [Docker image](DOCKER.md) on the server |
| Plugins on one Pi, panels on another | This page; both have a normal installation |
| Plugins on a server, panels on an ESP32 board | [WLED.md](WLED.md) |
| Plugins on another computer, and a Pi that does nothing but show the picture | This page, with the [display-only installation](#a-pi-that-only-shows-the-picture) on the Pi |
| A Pi with panels, and more displays that copy or extend them | [A Pi's own panels, and more](#a-pis-own-panels-and-more) |
| One scrolling picture across two Pis | Multi-Display Sync on the Display tab, not this |

One server sends to one display, or to [several](#several-displays). A display is a Pi with either a normal
LEDMatrix installation whose panels already work (tested on a Pi 4) or the
display-only one (tested on a Pi Zero W), or an ESP32 board with
[WLED](WLED.md). Other DDP receivers should work but have not been tried.

The possible setups:

```mermaid
flowchart TB
  subgraph a["A. One Raspberry Pi"]
    a1["Pi: display and web interface"] -->|"GPIO"| a2["LED panels"]
  end

  subgraph b["B. Server and a Raspberry Pi"]
    b1["Docker container or another computer:<br/>plugins and web interface"] -->|"DDP, UDP 4048"| b2["Pi as receiver:<br/>full or display-only install"]
    b2 -->|"GPIO"| b3["LED panels"]
  end

  subgraph c["C. Server and WLED"]
    c1["Docker container or another computer:<br/>plugins and web interface"] -->|"DDP, UDP 4048"| c2["ESP32 with WLED"]
    c1 -.->|"checks settings, HTTP 80"| c2
    c2 --> c3["LED panels"]
  end

  subgraph d["D. Panels here and elsewhere"]
    d1["Pi: display and web interface"] -->|"GPIO"| d2["LED panels"]
    d1 -->|"DDP, UDP 4048"| d3["Network display"]
  end
  classDef group fill:transparent,stroke:#888
  class a,b,c,d group
```

## Which device for the panels?

All of them show the picture of the same LEDMatrix, so plugins and settings are
the same whatever you choose. On the server's Display tab, **Device with the
panels** fills in good starting values; everything can be changed afterwards.

| Device | Starting values | Tried? |
| --- | --- | --- |
| Raspberry Pi 5 | 100 frames per second | Should work |
| Raspberry Pi 4 | 100 frames per second | Tested |
| Raspberry Pi 3 | 100 frames per second | Should work |
| Raspberry Pi 2 | 50 frames per second | Should work |
| Raspberry Pi Zero 2 W | 50 frames per second | Should work |
| Raspberry Pi Zero or Zero W | 30 frames per second, text moves 1 pixel at a time | Tested |
| ESP32-S3: Waveshare RGB-Matrix, with WLED | 21 frames per second, text moves 1 pixel at a time | Tested |
| ESP32-S3: another board with WLED | 21 frames per second, text moves 1 pixel at a time | Should work |

A Pi gives the smoothest scrolling. On an ESP32 with WLED, clocks, scores and
weather look good, and scrolling text is best kept slow.

**Yours isn't here, or works although it says "Should work"?** Please [tell
us](https://github.com/ChuckBuilds/LEDMatrix/issues): the device, the panels and
the values that look best. The list is `src/frame_stream/devices.py`, one entry
for each device.

## Does a server make the Pi faster?

**It frees memory, not much processor time.** The hardest work on a Pi is lighting the
panels, hundreds of times a second for every row, and that stays on the Pi. We measured the
same screens on a Raspberry Pi 4 (2 GB) with two 96x48 panels at 100 Hz:

| | Pi does everything | Pi only shows the picture |
| --- | --- | --- |
| Memory of the display program | 210 to 325 MB | 47 MB |
| Processor, scrolling stocks (100% = one of four cores) | 88 to 89% | 85% |
| Processor, a clock | 70% | 65% |
| Late frames while scrolling | 1.2% | None in 40 seconds |

About 64% of a core went to the panels alone, in every case. (Each figure is from 30 to 42
seconds, over Wi-Fi; late frames are counted a little differently on the two sides.)

| Your Pi | Is a server worth it? |
| --- | --- |
| Pi 4 or 5 that works well | Not for speed. For other reasons, maybe: one place for the settings, or several displays |
| Pi 3 or Zero 2 W, short of memory, or with many plugins | Yes: this is where the memory helps |
| Pi Zero W (original) | It needs one: it can't run plugins well |

In return, the picture depends on your network and the server. If text scrolls less
smoothly than before, a network cable usually helps.

## Set it up

Each machine needs the other's address. Reserve both in your router so that
they don't change.

**1. The display.** (A Pi with the
[display-only installation](#a-pi-that-only-shows-the-picture) has no web
interface and is ready after installing: go on with step 2.) In the Pi's web interface, on the **Display** tab, under
**Network Display**, choose "Shows the picture of another LEDMatrix" and enter
the server's address. Save, then choose **Restart Display Service** on the
Overview tab.

The panel says "No signal" and shows the Pi's own address, which the server
needs next. (No address there? Use the one you opened the Pi's web interface
with.) From now on this starts by itself at boot and picks up again
whenever the server returns.

**2. The server.** Follow [DOCKER.md](DOCKER.md), or use another machine with
LEDMatrix installed. In its web interface, on the **Display** tab:

- under **Network Display**, choose "Runs plugins and sends the picture to a
  network display" (Docker has only this);
- choose **Find displays on my network**, then **Add it** beside your display. That
  fills in its address, size and device. Enter the size if it stays empty: a new WLED
  board may not know it yet. Or choose **Add a display by hand**; the
  size is that of all its panels together: 128 and 32 for two panels of 64x32 side
  by side;
- set **Brightness** to 100, so that the display's own setting decides.

Save and restart the display here too. If the picture arrives, you are done.

If the status line says that the sizes differ, choose **Use the size it says it
has** in the display's entry, save, and restart once more. An older version on the
Pi doesn't say its size: enter it yourself.

**3. Check it.** The line at the bottom of **Network Display**, on either
machine, says how it is going:

| Message | Meaning |
| --- | --- |
| The display at ... is showing the picture | It works |
| The display at ... is 128x64 but gets a picture of 192x48 | The size entered for it is wrong. Choose **Use the size it says it has** in its entry, or [enter it yourself](#set-it-up) |
| Sending to .... It has not answered, or The Raspberry Pi ... has not answered | See [Troubleshooting](#troubleshooting). Normal for displays that aren't LEDMatrix, such as [WLED](WLED.md) |
| Can't send to ... | The reason follows: usually a wrong address or no network |
| No picture from ... at the moment | The server is off, not sending, or sends to another address |
| Not running yet | The display service hasn't started with these settings |

**More than one display.** See [Several displays](#several-displays).

**Finding a display.** On the Display tab, **Find displays on my network** asks every
address of one home network and lists the WLED panels and LEDMatrix displays that
answer. It searches the network the page was opened on. For another one, such as a
separate network for smart devices, first add a display by hand with an address of
it: one whose first three numbers are the display's, such as 192.168.20.1 for
192.168.20.57. LEDMatrix displays answer from version 3.11.0.

**Updates.** Everything is one project with one version number. Different versions
usually work together, and the server's status line says when they differ:

| Where | How |
| --- | --- |
| Server in Docker | `docker compose pull && docker compose up -d`; plugins and settings are kept. [With two displays](DOCKER.md#updates) it is a little longer |
| Pi with the normal installation | In its web interface, or by itself: see the [README](../README.md) |
| Pi that is display-only | Run its [installation command](#a-pi-that-only-shows-the-picture) again; its settings are kept |
| ESP32 with WLED | WLED updates itself separately, in its own web page. LEDMatrix doesn't need it to |

**Going back.** Choose "Runs plugins on its own panels" on the Pi, save and
restart the display. Its plugins, schedules and settings were kept.

## A Pi that only shows the picture

The display-only installation has no plugins and no web interface, so it is
quick and small enough for an original Pi Zero W. Use a Pi without LEDMatrix on
it, connect over SSH, and run this with your server's address and your panels:

```bash
curl -fsSL https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/scripts/install/one-shot-install.sh | bash -s -- --display-only --server 192.168.1.10 --rows 32 --cols 64 --chain-length 2 --hardware-mapping adafruit-hat
```

It takes a few minutes, or up to half an hour on a Pi Zero W, and ends with the Pi's
address, which the server needs. The display then starts by itself whenever the
Pi does.

`--hardware-mapping` is `adafruit-hat` for the Adafruit HAT or bonnet,
`adafruit-hat-pwm` if its jumper is soldered, and `regular` for boards with
three panel connectors.

To change a setting later, give just that one:

```bash
sudo ~/LEDMatrix/scripts/install/install_display.sh --gpio-slowdown 3
```

`--help` lists them all. Raise `--gpio-slowdown` if pixels are wrong or sparkle.
To update, run the long command again.

**Pi Zero W.** Two 64x32 panels showing still pictures leave about half of its
single core free, with the panel at 99 Hz. It starts with a slightly lower colour
quality (`--pwm-bits 6`), because with more the picture flashed now and then.
Larger panels need more, and scrolling has not been tested on it.

## Several displays

One server can send to up to 16 displays. Set each of them up as above, then add
them to the list under **Network Display**. Each has a name of your choice, an
address, a size and its own frames per second.

**Their order in the list is their order from left to right.** When you move a
display, change its place with the arrows, save, and restart. The rest of its
settings stay.

**With more than one** decides what they show:

- **All show the same.** The same plugins at the same time, on displays of any
  size: see [Different sizes](#different-sizes).
- **One wide picture, side by side.** Each shows its part, the first display on
  the left. At the same height, the plugins draw one picture as wide as all of them
  together. For others, see [One scroll across different
  heights](#one-scroll-across-different-heights).

The displays don't refresh at exactly the same moment, so something scrolling
across the gap between two of them can look a little out of step there. That shows more
the faster it scrolls.

**Frames per second** can differ. Side by side, the slowest display sets the rate for
all, so that scrolling has the same speed everywhere. When all show the same, the
picture is drawn at the highest rate, and a
slower display gets every second, third or fourth frame of it, never more than
its setting: with 100 and 30, it gets 25. Use 30 for an original Pi Zero W. A
display that is off doesn't hold up the others.

All displays show the same plugins at the same time. For different plugins on
each, [run one LEDMatrix for
each](DOCKER.md#displays-of-different-sizes).

### Different sizes

With "All show the same", nothing is stretched: LEDMatrix draws everything once for
each size, so text and logos fit every display. Displays of the same size share one
picture.

- **They change plugins together.** A scroll takes longer on a wider display, so the
  next plugin waits until it has finished on all of them. A display that is done
  sooner shows the end of it, or starts it again, depending on the plugin.
- **The first display in the list leads.** The preview on the Overview page is
  its picture.
- **In Vegas mode** each display runs its own ticker: the same plugins, but not at the
  same place at the same moment.
- **Each size takes memory and processor time** like another LEDMatrix, since it is a
  process of its own; about 75 MB in our tests with a few plugins. That suits a
  PC, a NAS or a home server better than a small Pi.
- **Plugins run once for each size.** Downloaded data is shared. A plugin that something
  else connects to, or that signs in somewhere under a fixed name, may work at the first
  size only.
- **A size with a problem doesn't stop the others.** If its process ends, it is
  started again 10 seconds later; if it hangs, after a minute or two. In the log, its lines have the size in front, such as `[192x48]`.

### One scroll across different heights

With "One wide picture, side by side" and [Vegas mode](CONFIG_REFERENCE.md) on, the
ticker goes on from each display to the next, also when they differ in height. Each
shows it drawn for its own height.

- **Nothing to match up.** One process moves the ticker for all displays, in the order
  of the list, at one speed.
- **Everything starts at the same place on all of them.** Text is often wider on a taller
  display, so a smaller one has a larger gap after it.
- **One speed in real distance.** Enter the **LED spacing** of every display: it is the
  number in the panel's name, so a P4 has 4 mm, and it is often printed on the back. Or
  divide the width of a panel in millimetres by its number of columns. Text then
  crosses all displays at the same speed. The scroll speed in Vegas mode counts in pixels
  of the display with the closest LEDs; on the others text moves fewer pixels in that
  time, so it is a little less even there. Until every display has a spacing, all
  move the same number of pixels, and text is faster where the LEDs are further apart.
- **Outside Vegas mode**, and while a plugin interrupts or pauses the ticker, each
  display shows the plugin at its own size. Neighbours of the same height and LED spacing
  share one picture.
- **After a start** the ticker begins again for each size that comes up.
- **Scores change when they next come round**, not while they are on the display.
- **A plugin that picks something new by itself**, such as Of the Day, can have a
  different item at each height.

The notes under [Different sizes](#different-sizes) on memory and plugins apply here too.
It doesn't work with a Pi's own panels as part of the picture, which need the same height,
or with the double-sided display.

## A Pi's own panels, and more

A Pi that runs plugins on its own panels can send the picture to network displays
as well, for example to an ESP32 with [WLED](WLED.md) or to another Pi. Under
**Network Display**, choose "Runs plugins on its own panels and on network
displays" and add them as above. **With more than one** decides what
they show:

- **All show the same:** copies of the Pi's picture, so they must be the same size as
  its panels.
- **One wide picture, side by side:** the Pi's panels come first, on the left, and
  the picture goes on across the network displays. Under **Hardware
  Configuration**, enter only the Pi's panels. The height must be the same
  everywhere. It can't be combined with the double-sided display.

The Pi's panels set the pace. If the network settings can't be used, the Pi's
panels go on without the others.

This differs from **Multi-Display Sync**, where two Pis each run LEDMatrix and
share only scrolling content. It can't use an ESP32.

## Troubleshooting

**The panel stays on "No signal".**

1. Is the server's address on the Pi right? With Docker it is the address of the
   machine Docker runs on, not the container's. Pictures from any other address
   are ignored.
2. Is the Pi's address on the server right, and the port the same on both (4048)?
3. Can they reach each other? Guest networks and separate VLANs often block it.
   UDP port 4048 has to be open from the server to the Pi.
4. Is the display's size on the server right? A picture of another size is not
   shown.

**The picture is scrambled.** Both sizes have the same number of pixels but a
different shape, for example 256x32 and 128x64. Correct the size in the display's
entry on the server.

**Scrolling is jumpy.** Choose the **Device with the panels** first, for values that
suit it. For a Pi other than a Zero, set frames per second to 100, or to the refresh rate
shown in the status line. Then run the [stream test](#the-stream-test) to see
whether the network is the cause. A cable to the Pi is the surest cure.

**Scrolling jumps ahead by a pixel or two, every second or every few seconds.** The panels
refresh a little too slowly for the pictures. Motion is even when every picture stays up
for the same number of refreshes: 50 frames per second need 100 refreshes a second, and at
98 a picture is cut short again and again. Long chains and 64-row panels are often just
below. The server's status line says how often the Pi's panels refresh. On the Pi:

1. Set **Limit Refresh Rate** to twice the frames per second, such as 100 for 50.
2. If the panels don't reach that, lower **PWM LSB Nanoseconds** in small steps, such as
   from 130 to 100 to 80, and restart the display each time. Go a step back if dark colours
   smear or ghost. One **PWM Bit** fewer helps too, but costs shades of colour.
3. Or send fewer frames per second, so that two or three times as many fit.

On a [display-only Pi](#a-pi-that-only-shows-the-picture), which has no web interface, these
are `limit_refresh_rate_hz`, `pwm_lsb_nanoseconds` and `pwm_bits` under `display.hardware` in
`config/config.json` ([all settings](CONFIG_REFERENCE.md)). Then restart it with
`sudo systemctl restart ledmatrix`.

On a 512x64 display with a Pi 4, going from 130 to 80 raised 87 refreshes to a steady 100,
and the jumps were gone.

Update both ends: LEDMatrix 3.12.0 and newer evens out Wi-Fi pauses of up to about
0.4 seconds by itself, see [Wi-Fi that stalls](#wi-fi-that-stalls).

**One display is slightly behind another.** A Pi on Wi-Fi that stalls shows the picture
up to half a second later. Improving its Wi-Fi, or a cable, shortens that by itself.

**Text leans by a pixel while it scrolls.** Known on some panels: the upper and
lower half are about a pixel apart while the picture moves, and line up when it
stops. Still being looked into.

**The picture is too dark.** Brightness is applied on both ends. Set the server
to 100.

**Logs.** On the Pi: `journalctl -u ledmatrix -f`. In Docker: `docker compose
logs -f`, or the Logs tab.

## Settings

The web interface writes these to `config/config.json`; every key is in
[CONFIG_REFERENCE.md](CONFIG_REFERENCE.md#displays-and-screens). On the server:

```json
"display": {"output": {"type": "network"}},
"displays": {
  "shelf": {"name": "Shelf", "address": "192.168.1.50", "port": 4048,
            "width": 128, "height": 32, "fps": 100}
},
"screens": [{"id": "main", "arrangement": "mirror", "displays": ["shelf"]}]
```

On the display:

```json
"display": {
  "receiver": {"enabled": true, "server": "192.168.1.10", "port": 4048}
}
```

They take effect when the display service restarts.

For [several displays](#several-displays), `displays` in the screen lists their ids
from left to right, and `arrangement` is `mirror` or `chain`.

**Frame rate.** `fps` is how often frames are sent while something moves. Scroll
speeds are worked out from it as they are from a panel's refresh rate: whole
pixels per frame. With the default, 100, a ticker set to 100 pixels per second
moves 1 pixel at a time. At 60 it moves 3 at a time every second frame. Below 40,
text moves at most 2 pixels at a time and is therefore slower: it has to stay
legible. `scroll_step`, **Scrolling text** on the Display tab, sets that limit
yourself: with 1, text is easiest to read and never moves faster than `fps` pixels
per second. With displays at different rates, both limits count for the fastest
one; the others skip frames, so text moves further each time there. Give displays
that should show tickers the same rate. A Pi that also uses its own panels keeps
to their refresh rate, and has no such setting. A picture that isn't changing is sent once a second.

**Brightness.** Each display has a slider in its entry on the Display tab, to match
displays that look different side by side. It is a share of the server's **Brightness**:
with 90 there and 50 here, the display shows 45 percent. Moving it takes effect within a few
seconds, without a restart. It darkens the picture before it is sent, so at low values
dark shades get lost; for a big difference, turn down the display's own brightness
first (the Pi's Display tab, or WLED's slider).

**Schedules.** The server's on and off hours and its dim schedule count for all
its network displays at once. The Pi's own schedules are not used while it shows the
server's picture.

**Network use.** A moving 192x48 picture at 100 frames per second is about 23
Mbit/s; it grows with the number of pixels and the frame rate.

**Without Docker, for developers.** On a PC, check out the repository, install
`requirements.txt` and `web_interface/requirements.txt` in a Python environment
(the panel library is not needed), and run `python3 run.py` and
`python3 web_interface/start.py`.

## The stream test

This sends a moving pattern instead of plugins, to see how well your network
copes. You need the Pi, and a second computer with a checkout of this
repository, Python and Pillow. Stop the server's display while you test.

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
| incomplete | Some of the frame's packets were lost, so it was not shown. Of compressed pictures also the frames that were lost entirely |
| late | Times a moving picture stopped because the next frame was not there |
| skipped | Frames dropped because too many arrived at once after a delay |
| longest gap | Longest time between two complete frames |

A frame that is lost entirely is in no count; it shows up only as the
difference from "frames sent".

Many late and skipped frames with few incomplete ones mean the network delays
packets without losing them, which is typical of Wi-Fi. A wired connection is
the surest fix. On a Pi, Wi-Fi power saving is also worth ruling out, until the
next reboot, with `sudo iw dev wlan0 set power_save off`.

## How it works

```
server                                         display (Pi)
plugins > DisplayManager > NetworkMatrix  ==>  PanelReceiver > DisplayManager > panels
                                 ^   DDP, UDP 4048   |
                                 +---- status, 5 s --+
```

| File | Part |
| --- | --- |
| `src/display_layout.py` | Reads, checks and saves `displays` and `screens` |
| `src/vegas_mode/joined.py` | One ticker across displays of different heights |
| `src/frame_stream/settings.py` | Reads and checks `display.output` and `display.receiver` |
| `src/frame_stream/network_matrix.py` | Stands in for the panel library on the server: paces the render loop, sends frames, reads answers |
| `src/frame_stream/ddp.py` | The packet format, both ways. Standard library only |
| `src/frame_stream/packed.py` | The compressed format, between LEDMatrix devices |
| `src/frame_stream/receiver.py` | The display's side: timing, scan order, "No signal" |
| `src/frame_stream/wled.py` | Reads and corrects a WLED display's settings, for the web interface |
| `src/frame_stream/status.py` | What the web interface shows, by way of `/tmp/led_matrix_network_display.json` |
| `run.py` | Starts the receiver instead of the plugins when `display.receiver` is on |
| `scripts/panel_receiver.py`, `scripts/stream_test.py` | The stream test |

Because the server's stand-in has the panel library's interface, plugins,
scrolling and the web preview need no changes. Tests are in
`test/test_frame_stream_ddp.py` (format, timing),
`test/test_frame_stream_packed.py` (compressed format, networks that stall) and
`test/test_network_output.py` (settings, both ends together).

The receiver:

- Uses packets only from the server's address, and ignores malformed ones.
- Shows a picture only once all of it has arrived.
- Holds frames back to even out delays: for 0.08 s, or for longer when they are
  compressed and the network needs it.
- Gives every frame the same number of panel refreshes when the frame rate
  allows it.
- Corrects moving pictures for the order the panel lights its rows, as the
  display service does (`display.scan_order_compensation`). Without this,
  scrolling text looks slightly blurred.
- Shows "No signal" after five seconds without a frame, and resumes by itself.

The address check stops accidents, not attackers: the format has no password or
encryption, and a sender's address can be faked. Keep the stream on your home
network.

## Wi-Fi that stalls

Wi-Fi can pause for a few tenths of a second, again and again, with a good signal. Two
things keep that from being seen, both automatic and without a setting:

- **Compressed pictures.** LED pictures are mostly plain areas, so a 192x48 one takes 1 to
  3 packets instead of 20, and nothing is lost of it. Those few wait out a pause in the
  access point, where the 20 would be dropped. A display that understands them says so in
  its status (`"packed": 1`). Others, such as WLED, and one that hasn't answered for 20
  seconds, get [DDP](#frame-format).
- **A delay that adjusts.** Each compressed frame says when it was sent. The display holds
  frames back a little longer than the slowest of the last 30 seconds took: 0.08 seconds
  on a good network, 0.5 at most. `delay_ms` in the status is the delay in use.
  Displays that show one wide picture side by side all use the longest that one of them
  needs (`needs_ms`), or scrolling text would jump where they meet. WLED can't wait, so the
  server sends it its part that much later.

Measured on a Pi 4 whose Wi-Fi paused for 0.3 seconds every 1.3 seconds, with a 192x48
picture at 50 frames per second:

| | 3.11.0 | With both |
| --- | --- | --- |
| Frames lost | 5 to 7% | none |
| Stops in the motion | about one a second | none |
| Data | 11.5 Mbit/s | 0.3 Mbit/s |

A compressed packet has a header of 34 bytes, big-endian: `LMZ1`, a random number for this
run of the server (4 bytes), the frame's number (8), when it was sent in microseconds (8),
this packet's index and how many the frame has (2 each), width and height (2 each), and the
delay in milliseconds, 0 to let the display decide (2). The rest, up to 1400 bytes, is a piece of the picture's pixels compressed with zlib.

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

**Status.** Our receiver answers the address the picture came from with a DDP
reply (flags `0x45`, destination 251) holding JSON:
`{"ledmatrix": {"width": 192, "height": 48, "refresh_hz": 100.0, ...}}`. Its
`panels` holds the display's rows, columns, chain length, parallel and
orientation; it is `null` with a custom pixel mapper. The server only uses the size.

DDP doesn't carry the panel's size, so it is set on both ends. The receiver
ignores a picture with a different number of pixels, but the format can't tell two
sizes with the same number apart: 256x32 sent to a 128x64 panel shows
scrambled, with clean counts.

**Telling frames apart.** The sequence number goes up by one per packet, so
`(sequence - 1 - offset / 1440) mod 15` is the same for every packet of one
frame. The sender skips up to two numbers between frames, chosen by picture
size, so that this value differs for 15 frames in a row. A receiver can use it
to keep late packets out of the next picture, or ignore it and show what it has
at the "show it now" packet. Our Pi receiver needs the numbers: it ignores
packets sent with sequence number 0, which DDP allows for "not used".

**Limits.** The receiver relies on at most 120 frames per second. If 8 or more
frames in a row are lost, or a packet arrives 8 or more frames late, a few more
frames can be lost before it is back in step.
