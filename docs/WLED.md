# An ESP32 with WLED as the display

Beta. A small ESP32 board can show LEDMatrix's picture instead of a Raspberry Pi.
LEDMatrix runs on a server ([Docker](DOCKER.md), or a Pi) and sends the picture
over your network; the board runs [WLED](https://kno.wled.ge/), which is free,
and drives the panels.

**Is it for you?** Still screens, scores, clocks and album art look good. Fast
scrolling is less smooth than on a Pi: some ghosting and small jumps are normal,
because WLED draws each picture onto the panel while it is being shown. If
tickers matter most to you, use a Pi ([NETWORK_DISPLAY.md](NETWORK_DISPLAY.md)).

## What you need

- A board with a HUB75 connector that WLED 16.1 or newer supports. Tested:
  **Waveshare ESP32-S3-RGB-Matrix** with two 64x32 panels. WLED also lists the
  Adafruit MatrixPortal S3 and others; we have not tried those.
- Up to four HUB75 panels, the most WLED drives.
- 5 V power. The board can pass on what its USB-C socket gets, which can do for one or two
  panels with a strong USB power supply; or power the panels separately. Don't run them from
  a computer's USB port. [How many amps?](HARDWARE.md#power)
- A computer with Chrome or Edge, and a USB data cable.
- LEDMatrix on a server: see [DOCKER.md](DOCKER.md). Skip its first step, which is
  for a Pi, and use the board's address where it asks for the Pi's. A Pi with
  LEDMatrix can be the server too.

## 1. Install WLED

This replaces what is on the board now.

1. Connect the board to the computer by USB and open
   [install.wled.me](https://install.wled.me/) in Chrome or Edge.
2. Switch to **Advanced**, choose **HUB75 Matrix**, then your board, for example
   **Waveshare ESP32-S3-RGB-Matrix**.
3. Choose **Install** and follow the steps. At the end, enter your Wi-Fi
   (2.4 GHz).
4. Open the board's address in a browser. Reserve that address in your router so
   that it doesn't change.

## 2. Choose the panel type in WLED

In WLED, under **Config > LED Preferences**, set the LED output to the HUB75
type and save. This has to be done once by hand; LEDMatrix can do the rest.

## 3. Point LEDMatrix at it

In LEDMatrix's web interface, on the **Display** tab (on a Pi, first choose "Runs
plugins and sends the picture to a network display"; Docker has only this):

| Setting | Value |
| --- | --- |
| Address | The board's address. **Find displays on my network** adds the board with its address and size |
| Device with the panels | Your board. It fills in the frames per second and how text scrolls |
| Width, Height | All panels together: 128 and 32 for two side by side, 64 and 64 for two one above the other |
| Frames per second | 21 |
| Under **More**: Size of one panel | 64x32. With it, LEDMatrix can correct WLED's panel settings and say which power supply is needed |
| Under **More**: Port | 4048 |
| Brightness | 100. WLED's own brightness then decides |

Save, then choose **Restart Display Service** on the Overview tab.

After a few seconds the board appears under **Network Display**, with its size,
Wi-Fi signal and free memory. (WLED doesn't report how busy its processor is.) If
some of its settings don't suit LEDMatrix, they are listed there. Choose **Correct
these in WLED**, and LEDMatrix sets:

- the size and arrangement of the panels, from the values above; the board then
  restarts;
- receiving pictures from the network: on;
- colour correction for them: on. A new WLED has it off, and colours look washed
  out;
- the brightness limiter: off, which can restart the board too. It estimates power for LED strips and only darkens
  panels. **Your power supply has to be strong enough without it**;
- the frame rate limit: off.

It changes nothing until you choose that, and nothing else. The slider sets
WLED's brightness.

**Upside down?** In WLED, under **Config > 2D Configuration**, set **1st LED** to
**Bottom** and **Right**. LEDMatrix keeps that.

**More than one row of panels.** WLED expects every second row to be mounted
upside down, so that the cable snakes from row to row. (We have tested 64x64
pictures, but not with the panels really mounted that way.)

**Scrolling text.** WLED draws each new picture while the panels are showing the
old one, so fast text smears or jumps. 21 frames per second looked best in our
tests with two 64x32 panels; 42 was usable, and 30 and 60 wobbled. If 21 is too
slow for you, set **Scrolling text** to "Faster" before raising the frame rate.

## Together with other displays

One server can send to [several displays](NETWORK_DISPLAY.md#several-displays),
WLED or Pi. A Pi can also use [its own panels and network
displays](NETWORK_DISPLAY.md#a-pis-own-panels-and-more) at the same time.

## Setting WLED up by hand

This is what the button does. Use it when WLED is locked with a PIN, or when the
picture is rotated in LEDMatrix, which then can't tell how the panels stand.

| Where in WLED | Setting | 128x32 | 64x64 |
| --- | --- | --- | --- |
| LED Preferences | Panel (width x height) | 64 x 32 | 64 x 32 |
| | No. of panels | 2 | 2 |
| | Rows x columns | 1 x 2 | 2 x 1 |
| | Automatic brightness limiter | off | off |
| | Target refresh rate | 0 | 0 |
| 2D Configuration | 2D Matrix, one panel of | 128 x 32 | 64 x 64 |
| Sync Interfaces | Receive UDP realtime | on | on |
| | Disable realtime gamma correction | off | off |

## Troubleshooting

| Problem | Try |
| --- | --- |
| The panel shows a WLED effect, not LEDMatrix | Check the address, that **Receive UDP realtime** is on, and that the server can reach UDP port 4048 on the board. Guest networks and VLANs often block it |
| Colours look washed out | Choose **Correct these in WLED** (step 3) |
| The board's card says it can't be reached | The server can't open the board's web page (TCP port 80) |
| No card for the board on the Display tab | The network display settings aren't saved yet, or can't be used: see the status line above |
| Dark parts disappear | Raise WLED's brightness slider: low brightness costs detail in dark colours |
| The picture is scrambled or cut into halves | Rows x columns in WLED, or the panel settings in LEDMatrix, don't match how the panels stand |
| Upside down | **1st LED**: Bottom and Right (step 3) |
| Red and blue are swapped | Change the colour order in WLED |
| Scrolling stutters | Choose the board under **Device with the panels**, which sets 21 frames per second, and place the board where its Wi-Fi is strong. WLED shows the signal under **Info** |
| The board restarts when the picture gets bright | The power supply is too weak |
