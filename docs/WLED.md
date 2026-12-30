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
  **Waveshare ESP32-S3-RGB-Matrix** with two 64x32 panels, as 128x32 and as
  64x64. WLED also lists the Adafruit MatrixPortal S3 and others; we have not
  tried those.
- HUB75 panels with a 5 V power supply that is strong enough for them. Don't run
  panels from the computer's USB port.
- A computer with Chrome or Edge, and a USB data cable.
- LEDMatrix on a server: see [DOCKER.md](DOCKER.md).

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

## 2. Tell WLED about the panels

In WLED, under **Config > LED Preferences**, set the LED output to the HUB75
type and enter:

| Setting | 128x32: two 64x32 panels side by side | 64x64: the same two, one above the other |
| --- | --- | --- |
| Panel (width x height) | 64 x 32 | 64 x 32 |
| No. of panels | 2 | 2 |
| Rows x columns | 1 x 2 | 2 x 1 |
| Automatic brightness limiter | off | off |
| Target refresh rate | 0 | 0 |

The brightness limiter estimates power for LED strips and only darkens panels.
Your power supply has to be strong enough without it.

Under **Config > 2D Configuration**, choose **2D Matrix** with one panel of the
whole size, 128 x 32 or 64 x 64. Is the picture upside down? Set **1st LED** to
**Bottom** and **Right**.

Under **Config > Sync Interfaces**, **Receive UDP realtime** has to be on, and
**Disable realtime gamma correction** has to be **off**. It is on in a new WLED,
and then colours look washed out.

Save, and restart the board if WLED asks for it.

## 3. Point LEDMatrix at it

In LEDMatrix's web interface, on the **Display** tab:

| Setting | Value |
| --- | --- |
| Display address | The board's address |
| Port | 4048 |
| Frames per second | 50 |
| Rows, Columns | One panel: 32 and 64 |
| Chain length, Parallel | 2 and 1 for 128x32; 1 and 2 for 64x64 |
| Brightness | 100. WLED's own slider then sets the brightness |

Save, then choose **Restart Display Service** on the Overview tab. The panel
shows the picture within a few seconds.

**Why 50?** The panel refreshes about 100 times a second with these two panels,
and motion is even only when that is a multiple of the frame rate. 30 and 60
wobble. In our tests 50 looked better than 100, too.

## Troubleshooting

| Problem | Try |
| --- | --- |
| The panel shows a WLED effect, not LEDMatrix | Check the address, that **Receive UDP realtime** is on, and that the server can reach UDP port 4048 on the board. Guest networks and VLANs often block it |
| Colours look washed out | Turn **Disable realtime gamma correction** off (step 2) |
| Dark parts disappear | Raise WLED's brightness slider: low brightness costs detail in dark colours |
| The picture is scrambled or cut into halves | Rows x columns in WLED, or the panel settings in LEDMatrix, don't match how the panels stand |
| Upside down | **1st LED**: Bottom and Right (step 2) |
| Red and blue are swapped | Change the colour order in WLED |
| Scrolling stutters | Use 50 frames per second, and place the board where its Wi-Fi is strong. WLED shows the signal under **Info** |
| The board restarts when the picture gets bright | The power supply is too weak |
