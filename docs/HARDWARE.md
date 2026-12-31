# Hardware

What to buy, and what to know about each part. Putting it together is in
[Build your first display](GETTING_STARTED.md).

> [!IMPORTANT]
> This project can be finicky! RGB LED Matrix displays are not built the same or to a high-quality standard. We have seen many displays arrive dead or partially working in our discord. Please buy from a reputable vendor.

## Shopping list

Links to amzn.to and link.amazon are affiliate links: **as an Amazon Associate, ChuckBuilds earns from
qualifying purchases**, at no extra cost to you. The other links are ordinary ones.

### Complete sets

| Part | One Pi does everything (start here) | Server + small Pi (beta) | Server + ESP32 (beta) |
|---|---|---|---|
| Runs the plugins | Raspberry Pi 4, 2 GB or more | A PC, NAS or home server you have: [Docker](DOCKER.md) | The same |
| Drives the panels | The same Pi, with a Bonnet | Any Pi, also an original Zero W, with a Bonnet | An ESP32-S3 board with a HUB75 socket |
| Panels | Two 64x32 | Two 64x32 | Two 64x32 |
| [Power](#power) | 5 V, 10 A | 5 V, 10 A | 5 V, 10 A |
| Also | Micro-SD card | Micro-SD card | USB data cable |
| Scrolling text | Smoothest | Smoothest; slower on a Zero W | Good when slow |

[Which one suits you?](../README.md#choose-your-setup)

### Computers

| Part | Good to know | Tried by us? |
|---|---|---|
| Raspberry Pi 4: [4 GB](https://amzn.to/4dJixuX), [8 GB](https://amzn.to/4qbqY7F) | The safe choice. 2 GB is enough | Yes |
| Raspberry Pi 5 | Works; [set it up a little differently](#about-the-raspberry-pi) | Should work |
| Raspberry Pi 3B or 3B+ | Works with [less memory](LOW_MEMORY_BOARDS.md) | Yes |
| Raspberry Pi Zero 2 W | Few plugins at a time, or as a display only | Should work |
| Raspberry Pi Zero W (original) | [Display only](NETWORK_DISPLAY.md#a-pi-that-only-shows-the-picture), with a server | Yes |
| [Waveshare ESP32-S3-RGB-Matrix](https://link.amazon/B019obkXA) ([maker's page](https://www.waveshare.com/esp32-s3-rgb-matrix.htm)) | Has the HUB75 socket: needs no Bonnet. [Set it up with WLED](WLED.md) | Yes |
| [Adafruit MatrixPortal S3](https://www.adafruit.com/product/5778) | The same, on WLED's list of boards | No |

A Zero or Zero 2 needs its pins soldered on: buy the version "with headers".

### Panels

Buy HUB75 panels, all of the same kind and in one order. Two next to each other are a
good start.

| Panel | Good to know |
|---|---|
| [Adafruit 64x32, 4 mm](https://www.adafruit.com/product/2278) | Probably the safest choice. Needs no soldering |
| [Waveshare 64x32](https://amzn.to/3Kw55jK) | Needs no soldering |
| Waveshare 96x48, 2.5 mm: [link 1](https://amzn.to/4bydNcv), [link 2](https://amzn.to/4pQdezE) | More detail. Needs the [E line](#the-e-address-line): soldering on the Bonnet, a switch on the Triple Bonnet. Two versions exist, with [different settings](#settings-for-the-waveshare-96x48) |
| [Adafruit 64x64, 2.5 mm](https://www.adafruit.com/product/3649) | Needs the [E line](#the-e-address-line) too |

> [!WARNING]
> Waveshare has sold different versions of its panels under one name, and not all of them
> work here. Panels bought at different times may not match. Panels from AliExpress have
> worked for us too, but are more of a gamble.

**Reported to work.** By us or by people on our Discord, with these settings. Shops change
what they send under the same name, so this is no guarantee.

| Panel | E line | Settings that differ from the defaults |
|---|---|---|
| 64x32, 5 mm, from AliExpress | Not needed | None |
| [128x64, 2 mm, from AliExpress](https://www.aliexpress.us/item/3256801771993603.html) | To "8" | Rows 64, Columns 128, LED RGB Sequence BGR |
| Adafruit 128x64, 2 mm (product 6484) | To "8" | Rows 64, Columns 128 |
| Adafruit 64x64 | To "8" | Rows 64 |
| Waveshare 96x48, both versions | To "8" | [See below](#settings-for-the-waveshare-96x48) |
| 64x32 sold as "1/32 scan" | To "8" | [Special settings](TROUBLESHOOTING.md#only-the-top-half-of-a-64x32-panel-lights-up); not everyone got them to work |

Got another one working? Tell us on [Discord](https://discord.gg/RdrC37rEag): the shop, the
print on the back, and your settings.

**Do two panels match?** Before you put panels from different orders in one chain, compare
their backs: the print, the numbers on the chips, and the labels at the socket (`R1`, `G1`,
`B1` and so on). If any of these differ, the panels may need different settings, and one
chain can have only one set. Try each panel alone first.

### Adapter boards

They connect a Pi to the panels. An ESP32 board from the list above doesn't need one.

| Board | Chains | **Hardware Mapping** | E line | Power |
|---|---|---|---|---|
| [Adafruit RGB Matrix Bonnet](https://www.adafruit.com/product/3211): start here | 1 | `adafruit-hat` | Solder a jumper | One 5 V supply in its round socket runs the panels and the Pi. Separate supplies work too |
| [Adafruit Triple LED Matrix Bonnet](https://www.adafruit.com/product/6358) | 3 | `regular` | Switch | **Two supplies:** USB for the Pi, and a 5 V supply for the panels |
| [Seengreat adapter board](https://amzn.to/3KsnT3j) | 1 | `regular` | See its guide | See its guide |
| [Electrodragon board](https://www.electrodragon.com/product/rgb-matrix-panel-drive-board-raspberry-pi/) | 3 | `regular` | See the picture [below](#the-e-address-line) | See its guide |

A chain is a row of panels, each connected to the next. For panels in several rows, one
chain for each row gives the steadiest picture. How to set that up:
[Several rows, and long chains](DISPLAY_SETTINGS.md#several-rows-and-long-chains).

### Power

| Part | For |
|---|---|
| [5 V, 10 A supply](https://amzn.to/3IKlYqe), or [Adafruit's](https://www.adafruit.com/product/658) | One or two panels whatever they show; up to six with ordinary screens |
| [5 V, 4 A supply](https://www.adafruit.com/product/1466) | One or two panels with ordinary screens, but not with a Pi 5 |
| 5 V, 15 A, with screw terminals | Three panels, whatever they show. For more panels, see the table below |
| A USB power supply for the Pi | When your [adapter board](#adapter-boards) doesn't power the Pi, as with the Triple Bonnet |

It must be **5 V**: 12 V destroys the panels. More amps than you need do no harm; the
panels take only what they use.

**One supply or two?**

| Setup | Power |
|---|---|
| Pi with the Adafruit RGB Matrix Bonnet or HAT | One 5 V supply in the round socket runs everything. Or power the Pi over USB and the panels separately |
| Pi with the Adafruit Triple Bonnet | Two: USB for the Pi, and a 5 V supply for the panels |
| ESP32 board with a HUB75 socket | Its USB-C socket can run the board and the panels, from a USB power supply, not from a computer. Or power the panels separately |

USB-C gives 3 A at most at 5 V. That can do for one or two panels with ordinary screens; for
more, or for bright pictures, power the panels separately. When the Pi or the board has a
supply of its own, leave out its 2 A below.

**With two supplies**, does the picture flicker at random? Connect the minus (GND) of both
with a short wire. One of our users cured it that way.

**How many amps?**

> To be safe whatever is shown: **4 A for each panel + 2 A for the Pi**

| Panels (64x32, 64x64 or 96x48) | Always enough | Ordinary screens use at most about | Can get by with |
|---|---|---|---|
| 1 | 10 A (6 A needed) | 2.5 A | 4 A |
| 2 | 10 A | 3.5 A | 5 A |
| 3 | 15 A (14 A needed) | 4.5 A | 8 A |
| 4 | 20 A (18 A needed) | 6 A | 10 A |
| 6 | 30 A (26 A needed) | 8 A | 10 A |

**You can go smaller.** "Always enough" assumes the worst: every dot white, at 100% brightness.
LEDMatrix hardly ever looks like that. Scores, clocks and weather are mostly black: of 744
pictures from our plugins, a typical one needs 7% of the power of an all white one, and the
brightest 28%. So a smaller supply often works fine.

What you risk with a smaller one: when something bright does come up, such as a photo, an
album cover or a white background, the picture can dim or flicker, or the Pi can restart.
That is a nuisance, not a danger, with a supply that protects itself against overload, as
those of known brands do. Lowering the brightness helps a lot.

If you are buying anyway, buy "always enough". If you already have a smaller one, try it. The
**Display** tab works this out for your panels and brightness (from the release after v3.10.0).

A panel 128 dots wide counts as two, one 256 wide as four. If a panel's maker states its maximum, use that instead
of 4 A. For a Pi 5, count 5 A instead of 2 A (and 1.5 A more
in the last two columns), or give it its own supply.

With three panels or more on a Bonnet, run the power cables from the supply straight to the panels, not
through the Bonnet's round socket: its maker states no limit for it, and suggests a 4 A
supply.

<details>
<summary>The calculation, and what you really use</summary>

```text
amps = panels x 4 x light(brightness) x picture  +  Pi
light(brightness) = ((brightness + 16) / 116)³
```

- **Panels, not pixels.** A panel lights only two of its rows at a time, very quickly one
  after the other. So a 64x64 panel takes no more than a 64x32 one, it is just less bright.
  Makers state 2.5 to 4 A for [64x32](https://www.adafruit.com/product/2278),
  [64x64](https://www.adafruit.com/product/3649) and
  [96x48](https://www.waveshare.com/wiki/RGB-Matrix-P2.5-96x48-F) panels.
- **Brightness** counts for more than you would think, because LEDMatrix's panel library
  follows the way eyes see. (WLED on an ESP32 has its own brightness: count 100%.)

  | Brightness setting | 100% | 90% | 80% | 70% | 50% |
  |---|---|---|---|---|---|
  | Light, and so amps | 100% | 76% | 57% | 41% | 18% |

- **Picture** is how much light it has: 1 for all white, 0.07 for a typical LEDMatrix
  screen, 0.28 for the brightest of our plugins' test pictures and screenshots.
- **Pi:** a Pi 4 takes 0.6 A when idle and about 1.25 A at most
  ([Raspberry Pi](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#power-supply)).

Two panels at 80% with a Pi 4: all white, 2 x 4 x 0.57 + 1.25 = 5.8 A; a typical screen,
2 x 4 x 0.57 x 0.07 + 1.25 = 1.6 A. All of this is calculated, not measured.
</details>

**Too weak?** The picture dims or the Pi restarts when it gets bright. The **Tools** tab says
whether the Pi gets enough power.

### Small parts

| Part | Good to know |
|---|---|
| [Micro-SD card](https://link.amazon/B04A5VkEK), 16 GB or larger | From a known brand; cheap ones fail early |
| Ribbon and power cables | Come with most panels |
| Stand | 3D print [one of these](#mounts-and-stands), with [these screws](https://amzn.to/4mFwNJp) |

## About the Raspberry Pi
- **Raspberry Pi 3B, 4, or 5** (a Pi Zero 2 W also works, with the limits described under the 1GB/low-memory bullet below; the original Pi Zero / Zero W doesn't have enough processing power to run plugins, but it can [show the picture of a LEDMatrix on another computer](NETWORK_DISPLAY.md#a-pi-that-only-shows-the-picture))
  - **Pi 5 users**: the installer automatically detects Pi 5 and builds the `rpi-rgb-led-matrix` library with RP1 support. If you previously installed on a Pi 4 and migrated the SD card, or if you see `mmap` errors in the logs, force a fresh library build:
    ```bash
    sudo RPI_RGB_FORCE_REBUILD=1 ./first_time_install.sh
    ```
  - Pi 5 config: leave `rp1_rio` at `0` (PIO mode, default) and start `gpio_slowdown` at `1`, raising it a step at a time if the image flickers or shows garbage (see `gpio_slowdown` in [Display settings](DISPLAY_SETTINGS.md)).
  - **1GB models (Pi 3B / 3B+), the 512MB Pi Zero 2 W and other low-memory boards**: supported, but the `rpi-rgb-led-matrix` C++ build needs more memory than the Pi has. The installer detects this automatically, compiles with fewer parallel jobs, and adds a temporary swapfile for the build which it removes afterwards. Expect that step to take 15-25 minutes instead of 2-5, and leave at least **3GB free** on the SD card. If you manage swap yourself, opt out with `--skip-swap`. To pin the compiler down further, use `--build-jobs 1`. Once running, keep an eye on memory: see [docs/LOW_MEMORY_BOARDS.md](LOW_MEMORY_BOARDS.md).

## Operating system
- **Raspberry Pi OS Lite, Trixie (Debian 13) or Bookworm (Debian 12)**, 64-bit recommended. Trixie is the current release and the one to pick for a new SD card; an existing Bookworm install works as it is, no upgrade needed. The installer checks this first and stops with directions on anything else (Bullseye and older, the desktop edition, other distributions).
- **Python**: whatever the OS ships, 3.13 on Trixie and 3.11 on Bookworm. Don't install a different Python; the installer and the services use the system `python3`.
- **Networking**: NetworkManager, the default on both. Choosing a WiFi network from the web page and the `LEDMatrix-Setup` hotspot need it; if you switched to dhcpcd in `raspi-config`, switch back (Advanced Options → Network Config → NetworkManager).

## Optional but recommended mod for Adafruit RGB Matrix Bonnet
- By soldering a jumper between pins 4 and 18, you can run a specialized command for polling the matrix display. This provides better brightness, less flicker, and better color.
- The default config uses `hardware_mapping` `adafruit-hat`. If you do the mod, change it to `adafruit-hat-pwm` (Display settings in the web interface, or `config.json`)
- More information available: https://github.com/hzeller/rpi-rgb-led-matrix/tree/master?tab=readme-ov-file
![DSC00079](https://github.com/user-attachments/assets/4282d07d-dfa2-4546-8422-ff1f3a9c0703)

## The E address line

Possibly required, depending on the display you are using.
- Some LED Matrix displays require an "E" addressable line to draw the display properly. The [64x32 Adafruit display](https://www.adafruit.com/product/2278) does NOT require the E addressable line, however the [96x48 Waveshare display](https://amzn.to/4pQdezE) DOES require the "E" Addressable line.
- Various ways to enable this depending on your Bonnet / HAT.

Your display will look like it is "sort of" working but still messed up. 
<img width="841" height="355" alt="image" src="https://github.com/user-attachments/assets/7b8cfa98-270c-4c41-9cdc-146535eec32f" />
or 
<img width="924" height="316" alt="image" src="https://github.com/user-attachments/assets/fda59057-faca-401b-8d55-f0e360cadbdf" />
or
<img width="1363" height="703" alt="image" src="https://github.com/user-attachments/assets/0e833721-1690-4446-a6a9-7c48eed7a633" />

**"8" or "16"?** The Adafruit Bonnet has three pads: E in the middle, "8" and "16" beside it.
The panels we know of need **E joined to "8"**, but some others need "16". If your panel's
guide shows its pins, look which one is E: pin 8 or pin 16. Otherwise start with "8". Join
only two pads: all three together don't work.

How to set addressable E line on various HATs:

- Adafruit Single Chain HATs
<img width="719" height="958" alt="IMG_5228" src="https://github.com/user-attachments/assets/b30e839c-6fc9-4129-a99c-0f4eaf62c89d" />
or
<img width="349" height="302" alt="image" src="https://github.com/user-attachments/assets/2175fa40-98a8-4da7-bcd3-d6b1714e33d2" />

- Adafruit Triple Chain HAT
  ![6358-06](https://github.com/user-attachments/assets/f9570fe5-25c6-4340-811a-a3f0d71559a0)

- ElectroDragon RGB LED Matrix Panel Drive Board
![RGB-Matrix-Panel-Drive-Board-For-Raspberry-Pi-02-768x574](https://github.com/user-attachments/assets/6cfe2545-0fc4-49d6-a314-dfdb229258c6)

2 Matrix display with Rpi connected to Adafruit Single Chain HAT.
![DSC00073](https://github.com/user-attachments/assets/a0e167ae-37c6-4db9-b9ce-a2b957ca1a67)

## Settings for the Waveshare 96x48

Two versions are sold under this name. Look at the print on the back of the panel:

| Print on the back | Settings on the **Display** tab |
|---|---|
| `24S-A2.1` (version 1) | Rows 48, Columns 96; leave Row Address Type at 0 |
| `24S-A1` (version 2) | The same, with Row Address Type 5 and LED RGB Sequence BGR. It can need a GPIO Slowdown of 6 to 8 on a Pi 4 |

If a version 1 panel stays dark, try **Panel Type** FM6126A: one of ours, bought in 2025,
needed it. On an Adafruit Bonnet, solder the [E line](#the-e-address-line) to "8". What the
settings mean: [Display settings](DISPLAY_SETTINGS.md).

## Mounts and stands

I 3D printed stands to keep the panels upright and snug. The STL files are at https://www.thingiverse.com/thing:5169867. Thanks to "Randomwire" for making these for the 4mm Pixel Pitch LED Matrix.

Special Thanks for Rmatze for making:
- 3mm Pixel Pitch RGB Stand for 32x64 Display : https://www.thingiverse.com/thing:7149818 
- 4mm Pixel Pitch RGB Stand for 32x64 Display : https://www.thingiverse.com/thing:7165993

These are not required and you can probably rig up something basic with stuff you have around the house. I used [these screws](https://amzn.to/4mFwNJp).
