<h1 align="center">LEDMatrix</h1>

<p align="center">
  <b>Turn a Raspberry Pi and an LED panel into a live display for your home.</b><br>
  Scores, weather, stocks, music, calendars and more, set up from your browser.
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="https://github.com/ChuckBuilds/ledmatrix-plugins#available-plugins">Plugins</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="#make-your-own-plugin">Make a plugin</a> ·
  <a href="https://discord.gg/RdrC37rEag">Discord</a>
</p>

<p align="center">
  <a href="https://github.com/ChuckBuilds/LEDMatrix/releases"><img src="https://img.shields.io/github/v/release/ChuckBuilds/LEDMatrix?color=blue" alt="Newest release"></a>
  <a href="https://github.com/ChuckBuilds/LEDMatrix/actions/workflows/test.yml"><img src="https://github.com/ChuckBuilds/LEDMatrix/actions/workflows/test.yml/badge.svg?branch=main" alt="Tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPL--3.0--or--later-green" alt="License: GPL 3.0 or later"></a>
  <a href="https://discord.gg/RdrC37rEag"><img src="https://img.shields.io/badge/Discord-community-5865F2?logo=discord&logoColor=white" alt="Discord"></a>
</p>

<p align="center">
  <img src="https://github.com/user-attachments/assets/d10212c9-0d45-4f87-b61d-0a33afb9f160" alt="The next NFL game, with both team logos, on two LED panels" width="100%">
</p>

LEDMatrix is free, open source software for HUB75 LED panels. Install it with one
command, open its web page on your phone or computer, and pick what to show from more
than 80 plugins. No plugin does what you want? Build one in the browser, or describe it
to an AI assistant.

- **Set up in the browser.** Panel size, teams, cities, schedules and brightness, with a
  live preview.
- **Runs on a small Pi.** Raspberry Pi 3B, 4 and 5. A Pi Zero 2 W works, with limits.
- **Yours to change.** Move, restyle or hide what a plugin draws in the Layout Editor.

| | |
|---|---|
| ![Current weather](https://github.com/user-attachments/assets/d31df736-522f-4f61-9451-29151d69f164) | ![A live hockey game](https://github.com/user-attachments/assets/64c359b6-4b99-4dee-aca0-b74debda30e0) |
| ![Stock prices](https://github.com/user-attachments/assets/95b67f50-0f69-4479-89d0-1d87c3daefd3) | ![The song that is playing](https://github.com/user-attachments/assets/7524b149-f55d-4eb7-b6c6-6e336e0d1ac1) |

[More photos](docs/GALLERY.md)

## What it can show

| | Examples |
|---|---|
| **Sports** | Live, recent and upcoming games: NFL, NBA, WNBA, MLB, NHL, college sports, soccer, UFC, Formula 1, cricket and more. Standings and odds |
| **Weather and time** | Forecasts, radar, clocks, countdowns |
| **Money and news** | Stocks, crypto, headlines from any RSS feed |
| **Home and media** | Google Calendar, Spotify, YouTube Music, 3D printers, flights overhead, Home Assistant over MQTT |
| **Your own** | Text, pictures, GIFs, hundreds of [Starlark (Tidbyt) apps](docs/STARLARK_APPS_GUIDE.md), or [your own plugin](#make-your-own-plugin) |

Everything is a plugin, installed with one click from the Plugin Store in the web
interface. [See all plugins](https://github.com/ChuckBuilds/ledmatrix-plugins#available-plugins).

## What you need

| Part | Good first choice |
|---|---|
| **Raspberry Pi** | Pi 4 with 2 GB or more. A 3B and a 5 work too |
| **LED panels** | Two 64x32 HUB75 panels, which make a 128x32 display |
| **Adapter board** | [Adafruit RGB Matrix Bonnet](https://www.adafruit.com/product/3211), which connects the Pi to the panels |
| **Power supply** | 5 V, 10 A. It plugs into the Bonnet and powers the panels and the Pi. [Other boards](docs/HARDWARE.md#power) can need a second one for the Pi |
| **Micro-SD card** | 16 GB or larger |

The **[shopping list](docs/HARDWARE.md#shopping-list)** has links, complete sets (also with a
server or an ESP32), and which panels need extra soldering. Read it before you buy:
panels differ in quality and wiring.

## Install

### Choose your setup

| Setup | What you need | What you install |
| --- | --- | --- |
| **One Pi does everything.** Start here if you are not sure | A Raspberry Pi with panels | [The one-line installer](#one-pi) |
| **Server + Pi** (beta). Plugins and the web interface run on a PC, NAS or home server; the Pi only shows the picture | The same Pi with panels, and a server with Docker | [The one-line installer on the Pi, Docker on the server](#server-and-pi-beta) |
| **Server + display-only Pi** (beta). As above, on a Pi that does nothing else. Also for an original Pi Zero W, which is too weak for the other two | A Pi with panels, and a server with Docker | [The display-only installation](docs/NETWORK_DISPLAY.md#a-pi-that-only-shows-the-picture) on the Pi, Docker on the server |
| **Server + ESP32** (beta). As above, with a small ESP32 board running WLED instead of the Pi. Fast scrolling is less smooth than on a Pi | An ESP32 board for HUB75 panels, and a server with Docker | [WLED on the board](docs/WLED.md), Docker on the server |

The Pi is set up the same way in the first two. If you want a server, get
the Pi working on its own first and add the server afterwards: nothing you did
is lost, and you can go back at any time.

### One Pi

> **First time with a Raspberry Pi?** Follow
> **[Build your first display](docs/GETTING_STARTED.md)** instead. It has the same steps,
> with the wiring, what you should see after each one, and what to do if you don't.

**1. Prepare the Pi.** Put Raspberry Pi OS Lite on a Micro-SD card with SSH turned on.
New to this? Follow the [step-by-step pictures](docs/PREPARE_SD_CARD.md), or watch the
[installation video](https://www.youtube.com/watch?v=bkT0f1tZI0Y).

With the power off, [connect the panels](docs/GETTING_STARTED.md#3-connect-the-panels).

**2. Connect to it.** Give the Pi a few minutes after plugging it in. Then open
PowerShell on Windows, or Terminal on MacOS or Linux, and connect over SSH with
the username and hostname you chose:

```bash
ssh ledpi@ledpi
```

If the name isn't found, use the Pi's IP address from your router instead:
`ssh ledpi@192.168.1.50`.

**3. Run the installer.** Paste this one command:

```bash
curl -fsSL https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/scripts/install/one-shot-install.sh | bash
```

> [!TIP]
> Paste with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> on Windows, <kbd>Command</kbd>+<kbd>V</kbd> on Mac, or right click. Plain <kbd>Ctrl</kbd>+<kbd>V</kbd> can add unwanted characters.

It takes 10 to 30 minutes, longest on a Pi 3 and other boards with 1GB or less.
At the end it prints the address of the web interface and **reboots the Pi**, so
your SSH session disconnects. After the restart the panel shows that address
too (a single panel shows only part of it until you set Chain Length to 1). The installer is safe to run again if something goes wrong,
and it says what failed and how to fix it.
If you made `~/LEDMatrix` from a ZIP file instead of with git, that folder is
renamed and a new one is made; copy your settings over from the old one.

**4. Set it up.** Open `http://ledpi:5000`, or the Pi's IP address with `:5000`.
On the Display tab, enter your panel size, the number of panels (Chain Length)
and how they are connected (Hardware Mapping), save, and choose **Restart Display
Service** on the Overview tab. Then install plugins from the Plugin Manager.
[Set up the panels](docs/GETTING_STARTED.md#6-set-up-the-panels) says what to enter.

Something wrong? See [Troubleshooting](docs/TROUBLESHOOTING.md), above all
[the panel is blank, garbled or flickers](docs/TROUBLESHOOTING.md#the-panel-is-blank-garbled-or-flickers).
You can also [install by hand](docs/OPERATIONS.md#installing-by-hand).

### Server and Pi (beta)

1. Set up the Pi as [above](#one-pi) and check that its panels work.
2. Start LEDMatrix on the server with Docker: [docs/DOCKER.md](docs/DOCKER.md).
3. Point the two at each other and check the picture:
   [docs/NETWORK_DISPLAY.md](docs/NETWORK_DISPLAY.md).

**Until the next release** (after v3.10.0), both halves need the beta:

- The Pi: on the General tab, set **Update Channel** to Beta, save, and choose
  **Update Code** on the Overview tab. For a new Pi, use the
  [beta install command](docs/GETTING_STARTED.md#5-install-ledmatrix) instead.
- The server: [build the Docker image yourself](docs/DOCKER.md#build-it-yourself).

## Make your own plugin

| You want to | Use |
|---|---|
| Drag and drop, without code | The [Plugin Composer](docs/PLUGIN_COMPOSER.md) in the web interface |
| Describe it to an AI assistant | Paste the [plugin guide for AI assistants](https://github.com/ChuckBuilds/ledmatrix-plugins/blob/main/docs/LLM_PLUGIN_GUIDE.md) into ChatGPT, Claude or Gemini and say what you want to see. [Other ways](https://github.com/ChuckBuilds/ledmatrix-plugins#let-an-ai-assistant-write-it), including Claude Code, Codex and Cursor |
| Write Python yourself | The [starter template](https://github.com/ChuckBuilds/ledmatrix-plugins/blob/main/CONTRIBUTING.md#adding-a-new-plugin) and the [plugin development guide](https://github.com/ChuckBuilds/ledmatrix-plugins/tree/main/docs/plugin-development) |

A plugin is a program with full access to the device it runs on. Only install one from
someone you trust.

## How it works

```mermaid
flowchart LR
  you["You, in a browser"] --> web["Web interface"]
  web -->|"settings, plugins"| display["Display service"]
  internet["Scores, weather,<br/>stocks, music …"] --> plugins["Plugins"]
  plugins --> display
  display --> panel["LED panels"]
  display -.->|"over the network (beta)"| remote["Another Pi, or an<br/>ESP32 with WLED"]
```

Two services run on the Pi. The **web interface** changes settings and installs plugins.
The **display service** loads the plugins, lets each fetch its data in the background, and
draws them in turn on the panels. [How the parts fit together](docs/ARCHITECTURE.md)

## Documentation

| I want to | Read |
|---|---|
| Build it for the first time | [Build your first display](docs/GETTING_STARTED.md) |
| Know what a page or button does | [Web interface guide](docs/WEB_INTERFACE_GUIDE.md) |
| Fix a problem | [Troubleshooting](docs/TROUBLESHOOTING.md) |
| Tune the picture | [Display settings](docs/DISPLAY_SETTINGS.md) |
| Look up a setting | [Settings reference](docs/CONFIG_REFERENCE.md) |
| Run it on a server | [Docker](docs/DOCKER.md), [network displays](docs/NETWORK_DISPLAY.md) |
| Use a board with little memory | [Low-memory boards](docs/LOW_MEMORY_BOARDS.md) |
| Control it from other software | [REST API](docs/REST_API_REFERENCE.md), [MQTT and Home Assistant](integrations/mqtt_bridge/README.md) |
| Use a terminal | [Command line](docs/OPERATIONS.md) |

[All documentation](docs/README.md)

## Community and contributing

LEDMatrix is made by [ChuckBuilds](https://www.chuck-builds.com/led-matrix/) and its
contributors, with a lot of help from AI development tools. Everyone is welcome, whether
you fix a typo, make a plugin or just enjoy your display.

- **Questions, ideas, showing off:** [Discord](https://discord.gg/RdrC37rEag)
- **Bugs and feature requests:** [issues](https://github.com/ChuckBuilds/LEDMatrix/issues)
- **Code and documentation:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Security problems:** privately, see [SECURITY.md](SECURITY.md)
- **Follow or support the project:** [YouTube](https://www.youtube.com/@ChuckBuilds),
  [Instagram](https://www.instagram.com/ChuckBuilds/), or sponsor it on GitHub

### Thanks

- [Henner Zeller](https://github.com/hzeller/rpi-rgb-led-matrix), whose library drives
  the panels
- [Cursor](https://cursor.com/home), for making this project possible
- [CodeRabbit](https://github.com/coderabbitai), for reviewing every pull request
- Everyone who tests, reports, writes plugins and helps others on Discord

## License

LEDMatrix is licensed under the
[GNU General Public License v3.0 or later](LICENSE).

LEDMatrix builds on
[`rpi-rgb-led-matrix`](https://github.com/hzeller/rpi-rgb-led-matrix),
which is GPL-2.0-or-later. The "or later" clause makes it compatible
with GPL-3.0 distribution.

Plugin contributions in
[`ledmatrix-plugins`](https://github.com/ChuckBuilds/ledmatrix-plugins)
are also GPL-3.0-or-later unless individual plugins specify otherwise.
