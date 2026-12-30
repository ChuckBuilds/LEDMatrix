# LEDMatrix
[![License](https://img.shields.io/badge/license-GPL--3.0-green)](LICENSE)
[![Discord](https://img.shields.io/badge/Discord-community-5865F2?logo=discord&logoColor=white)](https://discord.gg/RdrC37rEag)
[![GitHub Stars](https://img.shields.io/github/stars/ChuckBuilds/ledmatrix?style=flat&color=yellow)](https://github.com/ChuckBuilds/ledmatrix)
[![Codacy Badge](https://app.codacy.com/project/badge/Grade/77fc9b446a5948e5b0aed7a7aaeb1bab)](https://app.codacy.com/gh/ChuckBuilds/LEDMatrix/dashboard?utm_source=gh&utm_medium=referral&utm_content=&utm_campaign=Badge_grade)


## Welcome to LEDMatrix! 
Welcome to the LEDMatrix Project! This open-source project enables you to run an information-rich display on a Raspberry Pi connected to an LED RGB Matrix panel. Whether you want to see your calendar, weather forecasts, sports scores, stock prices, or any other information at a glance, LEDMatrix brings it all together. The leading intent with this project is to consolidate efforts on these panels and projects to be something more modular and robust. We've all seen the reddit posts, raspberry pi forum posts, and advertisements for products based on these technologies. I truly hope to lower the barrier to customizing your LED Panel to enable more people to create the project of their dreams with less focus on the back-end support of updating, managing, or configuring their panels. 

### About This Project

LEDMatrix is a constantly evolving project that I'm building to create a customizable information display. The project is designed to be modular and extensible, with a plugin-based architecture that makes it easy to add new features and displays.

**This project is open source and supports third-party development.** I believe that great projects get better when more people are involved, and I'm excited to see what the community can build together. Whether you want to contribute to the core project, develop your own plugins, or just use and enjoy LEDMatrix, you're welcome here! Seriously, let's work together to make this a definitive place to host an LED panel project instead of lots of half-baked, abandoned, or otherwise unfinished projects that can be found on Reddit, Github, and the internet. 

### A Note from the ChuckBuilds
I'm very new to all of this and am *heavily* relying on AI development tools to create this project. This means I'm learning as I go, and I'm grateful for your patience and feedback as the project continues to evolve and improve.

I'm trying to be open to constructive criticism and support, as long as it's a realistic ask and aligns with this project. If you have ideas for improvements, find bugs, or want to add features to the base project, please don't hesitate to reach out on Discord or submit a pull request. Similarly, if you want to develop a plugin of your own, please do so! I'd love to see what you create.


### Installing the LEDMatrix project on a pi video:
[![Installing LEDMatrix on a Pi](https://img.youtube.com/vi/bkT0f1tZI0Y/hqdefault.jpg)](https://www.youtube.com/watch?v=bkT0f1tZI0Y)

### Setup video and feature walkthrough on Youtube (Outdated but still useful) : 
[![Outdated Video about the project](https://img.youtube.com/vi/_HaqfJy1Y54/hqdefault.jpg)](https://www.youtube.com/watch?v=_HaqfJy1Y54)


-----------------------------------------------------------------------------------
### Connect with ChuckBuilds

- Show support on Youtube: https://www.youtube.com/@ChuckBuilds
- Check out the write-up on my website: https://www.chuck-builds.com/led-matrix/
- Stay in touch on Instagram: https://www.instagram.com/ChuckBuilds/
- Want to chat? Reach out on the LEDMatrix Discord: [https://discord.gg/RdrC37rEag](https://discord.gg/RdrC37rEag)
- Feeling Generous? Consider sponsoring this project or sending a donation (these AI credits aren't cheap!)          

-----------------------------------------------------------------------------------

### Special Thanks to:
- [Hzeller](https://github.com/hzeller/rpi-rgb-led-matrix) for his groundwork on controlling an LED Matrix from the Raspberry Pi
- [Cursor](https://cursor.com/home) for making this project possible
- [CodeRabbit](https://github.com/coderabbitai) for fixing my PR's
- Everyone involved in this project for their patience, input, and support

-----------------------------------------------------------------------------------

## Core Features

<details>
<summary>Core Features</summary>
LEDMatrix is a plugin platform: the displays below are plugins installed
from the built-in Plugin Store (web interface → Plugin Manager), where each can be
individually enabled, ordered, and configured — display durations, teams,
stocks, weather, timezones, and more. The core repo ships with just two
bundled plugins (`starlark-apps` and `web-ui-info`); the official plugins
live in the [ledmatrix-plugins](https://github.com/ChuckBuilds/ledmatrix-plugins)
monorepo and install with one click, and third-party plugins can be
installed from their own GitHub repositories. Displays available in the
store include:

### Time and Weather
- Real-time clock display (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01361](https://github.com/user-attachments/assets/c4487d40-5872-45f5-a553-debf8cea17e9)


- Current Weather, Daily Weather, and Hourly Weather Forecasts (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01362](https://github.com/user-attachments/assets/d31df736-522f-4f61-9451-29151d69f164)
![DSC01364](https://github.com/user-attachments/assets/eb2d16ad-6b12-49d9-ba41-e39a6a106682)
![DSC01365](https://github.com/user-attachments/assets/f8a23426-e6fa-4774-8c87-19bb94cfbe73)


- Google Calendar event display (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01374-1](https://github.com/user-attachments/assets/5bc89917-876e-489d-b944-4d60274266e3)



### Sports Information
The system supports live, recent, and upcoming game information for multiple sports leagues:
- NHL (Hockey) (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01356](https://github.com/user-attachments/assets/64c359b6-4b99-4dee-aca0-b74debda30e0)
![DSC01339](https://github.com/user-attachments/assets/2ccc52af-b4ed-4c06-a341-581506c02153)
![DSC01337](https://github.com/user-attachments/assets/f4faf678-9f43-4d37-be56-89ecbd09acf6)

- NBA (Basketball)
- MLB (Baseball) (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01359](https://github.com/user-attachments/assets/71e985f1-d2c9-4f0e-8ea1-13eaefeec01c)

- NFL (Football) (2x 96x48 Displays 2.5mm Pixel Pitch)
  <img width="2109" height="541" alt="image" src="https://github.com/user-attachments/assets/d10212c9-0d45-4f87-b61d-0a33afb9f160" />
- NCAA Football (2x 96x48 Displays 2.5mm Pixel Pitch)
  <img width="2417" height="610" alt="image" src="https://github.com/user-attachments/assets/9be92869-ee29-4809-9337-69977f228e23" />

- NCAA Men's Basketball
- NCAA Men's Baseball
- Soccer (Premier League, La Liga, Bundesliga, Serie A, Ligue 1, Liga Portugal, Champions League, Europa League, MLS)
- (Note, some of these sports seasons were not active during development and might need fine tuning when games are active)


### Financial Information
- Near real-time stock & crypto price updates
- Stock news headlines
- Customizable stock & crypto watchlists (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01366](https://github.com/user-attachments/assets/95b67f50-0f69-4479-89d0-1d87c3daefd3)
![DSC01368](https://github.com/user-attachments/assets/c4b75546-388b-4d4a-8b8c-8c5a62f139f9)



### Entertainment
- Music playback information from multiple sources:
  - Spotify integration
  - YouTube Music integration
- Album art display
- Now playing information with scrolling text (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01354](https://github.com/user-attachments/assets/7524b149-f55d-4eb7-b6c6-6e336e0d1ac1)
![DSC01389](https://github.com/user-attachments/assets/3f768651-5446-4ff5-9357-129cd8b3900d)



### Custom Display Features
- Custom Text display (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01379](https://github.com/user-attachments/assets/338b7578-9d4b-4465-851c-7e6a1d999e07)

- Youtube Subscriber Count Display (2x 64x32 Displays 4mm Pixel Pitch)
![DSC01376](https://github.com/user-attachments/assets/7ea5f42d-afce-422f-aa97-6b2a179aa7d2)

</details>

-----------------------------------------------------------------------------------
## Hardware

<details>
<summary>Hardware Requirements</summary>

  ## Hardware Requirements

| ⚠️ IMPORTANT |
| :--- |
| This project can be finnicky! RGB LED Matrix displays are not built the same or to a high-quality standard. We have seen many displays arrive dead or partially working in our discord. Please purchase from a reputable vendor. |

### Raspberry Pi
- **Raspberry Pi 3B, 4, or 5** (a Pi Zero 2 W also works, with the limits described under the 1GB/low-memory bullet below; the original Pi Zero / Zero W doesn't have enough processing power to run plugins, but it can [show the picture of a LEDMatrix on another computer](docs/NETWORK_DISPLAY.md#a-pi-that-only-shows-the-picture))
  [Amazon Affiliate Link – Raspberry Pi 4 4GB RAM](https://amzn.to/4dJixuX)
  [Amazon Affiliate Link – Raspberry Pi 4 8GB RAM](https://amzn.to/4qbqY7F)
  - **Pi 5 users**: the installer automatically detects Pi 5 and builds the `rpi-rgb-led-matrix` library with RP1 support. If you previously installed on a Pi 4 and migrated the SD card, or if you see `mmap` errors in the logs, force a fresh library build:
    ```bash
    sudo RPI_RGB_FORCE_REBUILD=1 ./first_time_install.sh
    ```
  - Pi 5 config: leave `rp1_rio` at `0` (PIO mode, default) and start `gpio_slowdown` at `1`, raising it a step at a time if the image flickers or shows garbage (see `gpio_slowdown` under Display Settings).
  - **1GB models (Pi 3B / 3B+), the 512MB Pi Zero 2 W and other low-memory boards**: supported, but the `rpi-rgb-led-matrix` C++ build needs more memory than the Pi has. The installer detects this automatically, compiles with fewer parallel jobs, and adds a temporary swapfile for the build which it removes afterwards. Expect that step to take 15-25 minutes instead of 2-5, and leave at least **3GB free** on the SD card. If you manage swap yourself, opt out with `--skip-swap`. To pin the compiler down further, use `--build-jobs 1`. Once running, keep an eye on memory: see [docs/LOW_MEMORY_BOARDS.md](docs/LOW_MEMORY_BOARDS.md).


### Operating system
- **Raspberry Pi OS Lite, Trixie (Debian 13) or Bookworm (Debian 12)**, 64-bit recommended. Trixie is the current release and the one to pick for a new SD card; an existing Bookworm install works as it is, no upgrade needed. The installer checks this first and stops with directions on anything else (Bullseye and older, the desktop edition, other distributions).
- **Python**: whatever the OS ships, 3.13 on Trixie and 3.11 on Bookworm. Don't install a different Python; the installer and the services use the system `python3`.
- **Networking**: NetworkManager, the default on both. Choosing a WiFi network from the web page and the `LEDMatrix-Setup` hotspot need it; if you switched to dhcpcd in `raspi-config`, switch back (Advanced Options → Network Config → NetworkManager).

### RGB Matrix Bonnet / HAT
- [Adafruit RGB Matrix Bonnet/HAT](https://www.adafruit.com/product/3211) – supports one “chain” of horizontally connected displays  
- [Adafruit Triple LED Matrix Bonnet](https://www.adafruit.com/product/6358) – supports up to 3 vertical “chains” of horizontally connected displays *(use `regular` as hardware mapping)*  
- [Electrodragon RGB HAT](https://www.electrodragon.com/product/rgb-matrix-panel-drive-board-raspberry-pi/) – supports up to 3 vertical “chains”  
- [Seengreat Matrix Adapter Board](https://amzn.to/3KsnT3j) – single-chain LED Matrix *(use `regular` as hardware mapping)*  

### LED Matrix Panels  
(2x in a horizontal chain is recommended)
- [Adafruit 64×32](https://www.adafruit.com/product/2278) – designed for 128×32 but works with dynamic scaling on many displays (pixel pitch is user preference)
**Warning: Lately the Waveshare Panels have had different variations - only some are compatible with this project. I hope to identify what is different to fix it but so far there is a decent chance you get a mis-matched set of panels if you don't buy them all at once! **
- [Waveshare 64×32](https://amzn.to/3Kw55jK) - Does not require E addressable pad
- [Waveshare 96×48](https://amzn.to/4bydNcv) – higher resolution, requires soldering the **E addressable pad** on the [Adafruit RGB Bonnet](https://www.adafruit.com/product/3211) to “8” **OR** toggling the DIP switch on the Adafruit Triple LED Matrix Bonnet *(no soldering required!)*
- There are some Panels on Aliexpress that have worked fine for me, shop around! I think Adafruit is probably the "safest" but they do have some limitation on resolution and layout.
  > Amazon Affiliate Links – ChuckBuilds receives a small commission on purchases  

### Power Supply
- [5V 4A DC Power Supply](https://www.adafruit.com/product/658) (good for 2 -3 displays, depending on brightness and pixel density, you'll need higher amperage for more)
- [5V 10A DC Power Supply](https://amzn.to/3IKlYqe) (good for 6-8 displays, depending on brightness and pixel density)

## Optional but recommended mod for Adafruit RGB Matrix Bonnet
- By soldering a jumper between pins 4 and 18, you can run a specialized command for polling the matrix display. This provides better brightness, less flicker, and better color.
- The default config uses `hardware_mapping` `adafruit-hat`. If you do the mod, change it to `adafruit-hat-pwm` (Display settings in the web interface, or `config.json`)
- More information available: https://github.com/hzeller/rpi-rgb-led-matrix/tree/master?tab=readme-ov-file
![DSC00079](https://github.com/user-attachments/assets/4282d07d-dfa2-4546-8422-ff1f3a9c0703)

## Possibly required depending on the display you are using.
- Some LED Matrix displays require an "E" addressable line to draw the display properly. The [64x32 Adafruit display](https://www.adafruit.com/product/2278) does NOT require the E addressable line, however the [96x48 Waveshare display](https://amzn.to/4pQdezE) DOES require the "E" Addressable line.
- Various ways to enable this depending on your Bonnet / HAT.

Your display will look like it is "sort of" working but still messed up. 
<img width="841" height="355" alt="image" src="https://github.com/user-attachments/assets/7b8cfa98-270c-4c41-9cdc-146535eec32f" />
or 
<img width="924" height="316" alt="image" src="https://github.com/user-attachments/assets/fda59057-faca-401b-8d55-f0e360cadbdf" />
or
<img width="1363" height="703" alt="image" src="https://github.com/user-attachments/assets/0e833721-1690-4446-a6a9-7c48eed7a633" />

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


</details>

<details>

<summary>Mount / Stand options</summary>


## Mount/Stand
I 3D printed stands to keep the panels upright and snug. The STL files are at https://www.thingiverse.com/thing:5169867. Thanks to "Randomwire" for making these for the 4mm Pixel Pitch LED Matrix.

Special Thanks for Rmatze for making:
- 3mm Pixel Pitch RGB Stand for 32x64 Display : https://www.thingiverse.com/thing:7149818 
- 4mm Pixel Pitch RGB Stand for 32x64 Display : https://www.thingiverse.com/thing:7165993

These are not required and you can probably rig up something basic with stuff you have around the house. I used these screws: https://amzn.to/4mFwNJp (Amazon Affiliate Link)

</details>

-----------------------------------------------------------------------------------
## Installation Steps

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

**1. Prepare the Pi.** Put Raspberry Pi OS Lite on a Micro-SD card with SSH
turned on. New to this? Open the pictures below.

<details>

<summary>Preparing the Raspberry Pi</summary>

# Preparing the Raspberry Pi

| ⚠️ IMPORTANT |
| :--- |
| It is required to use the **NEW** Raspberry Pi Imager tool. If your tool doesn't look like my screenshots, be sure to update it. |

1. Create RPI Image on a Micro-SD card (I use whatever I have laying around, size is not too important but I would use 8gb or more) using [Raspberry Pi Imager](https://www.raspberrypi.com/software/)

2. Choose your Raspberry Pi (3B+ in my case)

<img width="512" height="361" alt="Step 1 rpi" src="https://github.com/user-attachments/assets/4d42961c-97f3-46d6-8e3f-b4ac04615ec7" />

3. For Operating System (OS), choose "Other"

<img width="512" height="361" alt="Step 2 Other " src="https://github.com/user-attachments/assets/166a22e8-8067-48df-9f80-50c91f573356" />

5. Then choose Raspbian OS (64-bit) Lite (Trixie). Bookworm Lite (listed as Legacy) also works; see [Operating system](#operating-system)

<img width="512" height="361" alt="Step 4 Trixie Lite 64" src="https://github.com/user-attachments/assets/3b8590ce-b810-4dfe-9253-26e0d4f8ed1e" />

6. For Storage, choose your micro-sd card

| ⚠️ IMPORTANT |
| :--- |
| Make sure it's the correct drive! Data will be erased! |

<img width="512" height="361" alt="Step 5 Select storage" src="https://github.com/user-attachments/assets/d2840c6b-2a07-45a4-bfd4-2a73ee790e87" />

7. Choose the hostname of the device. This will be often used to access the web-ui and will be the name of the device on your network. I recommend "ledpi".

<img width="512" height="361" alt="Step 6 name storage" src="https://github.com/user-attachments/assets/e782ef1e-49c6-4483-9791-96f34c27235d" />

8. Choose your timezone and keyboard layout.

<img width="512" height="361" alt="Step 7 Choose Timezone" src="https://github.com/user-attachments/assets/6cf38b5a-ec72-42af-93b8-e6f5b0874fa6" />

9. Set your username and password. Remember both: you log in to the Raspberry Pi over SSH with them.

<img width="512" height="361" alt="Step 8 set password for root" src="https://github.com/user-attachments/assets/5a3f9eb2-b2fd-4db3-8c51-490fff091fd4" />

10. (Optional) Choose your Wi-fi network and enter wifi password. This can be changed in the future. This is also optional if you are going to connect it via ethermet.

<img width="512" height="361" alt="Step 9 choose network" src="https://github.com/user-attachments/assets/0ac9c69b-d29c-454f-a6ed-ffdaa778729d" />

11. Enable SSH and opt for "Use Password Authentication". You can use public key auth if you know how but for the sake of new folks, let's use the password that we chose in Step 9.

<img width="512" height="361" alt="Step 10 enable Ssh and choose password authentication" src="https://github.com/user-attachments/assets/a2df9994-8be5-4785-9f4c-a2888edb5c78" />

12. Disable Raspberry Pi Connect. It's a VPN / Remote Connection tool built into Raspberry Pi, it seems like there might be a subscription? Not sure but I am not using it.

<img width="512" height="361" alt="step 11 disable RPI connect" src="https://github.com/user-attachments/assets/63808069-b620-49db-a102-76e2b75ad055" />

13. Double check your settings then confirm by clicking "Write".

<img width="512" height="361" alt="step 12 write to disk" src="https://github.com/user-attachments/assets/77a0d193-2953-4c52-971c-3069f55ac70e" />

14. Final warning to be SURE that you have the correct micro-sd card inserted and selected as all data on the drive will be erased.

<img width="512" height="361" alt="Step 13 be very sure you are using the right drive" src="https://github.com/user-attachments/assets/9a46447e-3be6-4838-9114-27415869a3c6" />

You're done with preparing the Operating System. Once the Raspberry Pi Imager has finished writing to the micro-sd card it will let you know it is safe to eject. Eject the micro-sd card and plug it into the Raspberry Pi and turn it on.
</details>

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
[Getting Started](docs/GETTING_STARTED.md#initial-configuration-15-minutes)
goes through it step by step.

<details>
<summary>Manual Installation (Alternative)</summary>

If you prefer to install manually or the one-shot installer doesn't work for your setup:

1. SSH into your Raspberry Pi:
```bash
ssh ledpi@ledpi
```

2. Update repositories, upgrade Raspberry Pi OS, and install git (`first_time_install.sh` installs the build dependencies itself: `python3-pip`, `python-dev-is-python3`, `build-essential`, `cmake`, `ninja-build` and the rest):
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y git
```

3. Clone this repository:
```bash
git clone https://github.com/ChuckBuilds/LEDMatrix.git
cd LEDMatrix
```

4. Run the first-time installation script:
```bash
chmod +x first_time_install.sh
sudo bash ./first_time_install.sh
```

This single script installs services, dependencies, configures permissions and sudoers, and validates the setup.

It finishes by asking whether to reboot. If you run it non-interactively — piped, over a script, or with `-y` — there is no one to ask, so **it reboots immediately without prompting**. Pass `--no-reboot-prompt` to install without rebooting:

```bash
sudo bash ./first_time_install.sh -y --no-reboot-prompt
```

</details>

### Server and Pi (beta)

1. Set up the Pi as [above](#one-pi) and check that its panels work.
2. Start LEDMatrix on the server with Docker: [docs/DOCKER.md](docs/DOCKER.md).
3. Point the two at each other and check the picture:
   [docs/NETWORK_DISPLAY.md](docs/NETWORK_DISPLAY.md).

**Until the next release** (after v3.10.0), both halves need the beta:

- The Pi: on the General tab, set **Update Channel** to Beta, save, and choose
  **Update Code** on the Overview tab. For a new Pi, use the
  [beta install command](docs/GETTING_STARTED.md#1-install-ledmatrix) instead.
- The server: [build the Docker image yourself](docs/DOCKER.md#build-it-yourself).


## Configuration

<details>

<summary>Configuration</summary>

## Configuration

### Initial Setup

For a complete list of every key in `config.json` and
`config_secrets.json`, see
[docs/CONFIG_REFERENCE.md](docs/CONFIG_REFERENCE.md).

For most settings I recommend using the web interface:
Edit the project via the web interface at http://[IP ADDRESS or HOSTNAME]:5000 or http://ledpi:5000 .

If you need to manually edit your config file, you can follow the steps below:
<details>
<summary>Manual Config.json editing </summary>

  1. **First-time setup**:
     The previous `first_time_install.sh` script should've already copied the template to create your config.json:

  2. **Edit your configuration**: 
   ```bash
   sudo nano config/config.json
   ```
</details>


### Automatic Configuration Migration

The system automatically handles configuration updates:
- **New installations**: Creates `config.json` from the template automatically
- **Existing installations**: Automatically adds new configuration options with default values when the system starts
- **Backup protection**: Creates a backup of your current config before applying updates
- **No conflicts**: Your custom settings are preserved while new options are added

Everything is configured via `config/config.json` and `config/config_secrets.json` and are not tracked by Git to prevent conflicts during updates.

</details>


## Running the Display

<details>
<summary>Recommended: Use Web UI Quick Actions</summary>

I recommend using the web-ui "Quick Actions" to control the Display.

<img width="2009" height="201" alt="image" src="https://github.com/user-attachments/assets/49e4db32-05f7-43b4-b7dd-7be7aa28994c" />

</details>


## Plugins

<details>
<summary>How plugins work</summary>

LEDMatrix uses a plugin-based architecture where all display functionality is implemented as plugins. All managers that were previously built into the core system are now available as plugins through the Plugin Store.

### Plugin Store
See the [Plugin Store documentation](https://github.com/ChuckBuilds/ledmatrix-plugins) for detailed installation instructions.

The easiest way to discover and install plugins is through the **Plugin Store** in the LEDMatrix web interface:

1. Open the web interface (`http://your-pi-ip:5000`)
2. Navigate to the **Plugin Manager** tab
3. Browse available plugins in the Plugin Store
4. Click **Install** on any plugin you want
5. Configure and enable plugins through the web UI

### Installing 3rd-Party Plugins

You can also install plugins directly from GitHub repositories:

- **Single Plugin**: Install from any GitHub repository URL
- **Registry/Monorepo**: Install multiple plugins from a single repository

See the [Plugin Store documentation](https://github.com/ChuckBuilds/ledmatrix-plugins) for detailed installation instructions.

**Make your own plugin**, even if you don't write code:

- Build it in the browser with the [Plugin Composer](docs/PLUGIN_COMPOSER.md).
- Have an AI assistant write it: paste the [plugin guide for AI assistants](https://github.com/ChuckBuilds/ledmatrix-plugins/blob/main/docs/LLM_PLUGIN_GUIDE.md) into ChatGPT, Claude or Gemini and say what you want to see. For Claude Code, Codex and Cursor, see [the other ways](https://github.com/ChuckBuilds/ledmatrix-plugins#let-an-ai-assistant-write-it).
- Write it yourself from the [starter template](https://github.com/ChuckBuilds/ledmatrix-plugins/blob/main/CONTRIBUTING.md#adding-a-new-plugin).

**Built-in Managers Deprecated**: The built-in managers (hockey, football, stocks, etc.) are now deprecated and have been moved to the plugin system. **You must install replacement plugins from the Plugin Store** in the web interface instead. The plugin system provides the same functionality with better maintainability and extensibility.
</details>

## Detailed Information

<details>

<summary>Display Settings from RGBLEDMatrix Library</summary>

## Display Settings

If you are copying my exact setup, you can likely leave the defaults alone. However, if you have different hardware or want to customize the display behavior, these settings allow you to fine-tune the LED matrix configuration.

The display settings are located in `config/config.json` under the `"display"` key and are organized into three main sections: `hardware`, `runtime`, and `display_durations`.

The defaults below are the values in `config/config.template.json`. They are what applies when you haven't set a key: on every load, LEDMatrix adds any key your `config.json` lacks from the template, so `DisplayManager`'s own fallbacks are never reached on a normal install.

The web UI and the config API refuse values the rgbmatrix library can't start with. If one is written into `config.json` by hand anyway, the display logs which setting it is (`Failed to initialize RGB Matrix` in `sudo journalctl -u ledmatrix`), runs in fallback mode, and the Display tab shows the message.

### Hardware Configuration (`display.hardware`)

These settings control the physical hardware configuration and how the matrix is driven.

#### Basic Panel Configuration

- **`rows`** (integer, default: 32)
  - Number of LED rows (vertical pixels) in each panel
  - Common values: 16, 32, 48, 64
  - An even number from 8 to 64, the most the rgbmatrix library drives per panel
  - Must match your physical panel configuration

- **`cols`** (integer, default: 64)
  - Number of LED columns (horizontal pixels) in each panel
  - Common values: 32, 64, 96, 128
  - At least 16, with no upper limit
  - Must match your physical panel configuration

- **`chain_length`** (integer, default: 2)
  - Number of LED panels chained together horizontally
  - 1 to 255 (the library's Python binding stores it in one byte); longer chains lower the refresh rate
  - If you have 2 panels side-by-side, set to 2
  - If you have 4 panels in a row, set to 4
  - Total display width = `cols × chain_length`

- **`parallel`** (integer, default: 1)
  - Number of parallel chains (panels stacked vertically)
  - Use 1 for a single row of panels
  - Use 2 if you have panels stacked in two rows
  - 1–3, and no more than your `hardware_mapping` has outputs: `regular` and `classic` have 3 (e.g. the Adafruit Triple LED Matrix Bonnet); `adafruit-hat`, `adafruit-hat-pwm`, `regular-pi1` and `classic-pi1` have 1. The library stops the display service outright on a mismatch, so it is refused
  - Total display height = `rows × parallel`

#### Brightness and Visual Settings

- **`brightness`** (integer, 1-100, default: 90)
  - Display brightness level
  - Lower values (1-50) are dimmer, higher values (50-100) are brighter
  - Recommended: 70-90 for indoor use, 90-100 for bright environments
  - Very high brightness may cause distortion or require more power

#### Hardware Mapping

- **`hardware_mapping`** (string, default: "adafruit-hat")
  - Specifies which GPIO pin mapping to use for your hardware
  - **`"adafruit-hat-pwm"`**: Use this for Adafruit RGB Matrix Bonnet/HAT WITH the jumper mod (PWM enabled). This is the recommended setting for Adafruit hardware with the PWM jumper soldered.
  - **`"adafruit-hat"`**: Use this for Adafruit RGB Matrix Bonnet/HAT WITHOUT the jumper mod (no PWM). Remove `-pwm` from the value if you did not solder the jumper.
  - **`"regular"`**: Standard GPIO pin mapping for direct GPIO connections (Generic). Also the right choice for the Adafruit Triple LED Matrix Bonnet
  - **`"regular-pi1"`**: Standard GPIO pin mapping for Raspberry Pi 1 (older hardware or non-standard hat mapping)
  - **`"classic"`** / **`"classic-pi1"`**: the library's original pin-outs, for old adapter boards wired to them. Not used by current HATs
  - Any other name is refused. `compute-module` is only compiled in when the library is built with `ENABLE_WIDE_GPIO_COMPUTE_MODULE`, which the installer doesn't do. On a Raspberry Pi 5, `classic-pi1` isn't supported
  - Choose the option that matches your specific hardware setup, if aren't sure try them all.
  - Hardware pulsing (see `disable_hardware_pulsing`) needs the panel's OE line on GPIO 18, which `adafruit-hat-pwm` and `regular` provide and `adafruit-hat` does not

#### PWM (Pulse Width Modulation) Settings

These settings affect color fidelity and smoothness of color transitions:

- **`pwm_bits`** (integer, 1-11, default: 9)
  - Color depth per channel: how many brightness levels each LED gets
  - Higher values (9-11) = more color levels, smoother gradients, lower refresh rate
  - Lower values (7-8) = the subtlest shades are dropped for a higher refresh rate; `1` gives 8 colors
  - Recommended: 9-10

- **`pwm_dither_bits`** (integer, 0-2, default: 1)
  - Time-dithers the lowest color bits: their brightness comes from showing them on only some frames
  - Raises the refresh rate; the cost is that dark shades can shimmer slightly
  - `0` = steadiest dim colors, `2` = fastest
  - The rgbmatrix library accepts only 0-2; a higher value stops the display starting

- **`pwm_lsb_nanoseconds`** (integer, 50-3000, default: 130)
  - On-time of the least significant color bit; each higher bit doubles it
  - Lower values = higher refresh rate, but can cost color accuracy or add ghosting on some panels
  - Higher values = less ghosting (faint trails behind bright text on black), lower refresh rate
  - Typical range: 100-300 nanoseconds

#### Advanced Hardware Settings

- **`scan_mode`** (integer, 0-1, default: 0)
  - Order the rows are refreshed in: `0` = progressive, `1` = interlaced
  - Interlaced can look a little smoother when the refresh rate is very low, but usually shows a comb effect on anything moving
  - Leave at `0` unless you are tuning a slow setup

- **`limit_refresh_rate_hz`** (integer, default: 100)
  - Caps the panel refresh rate in Hz; `0` = no cap
  - A steady cap reduces flicker caused by other activity on the Pi, and in camera recordings
  - Scroll speeds are worked out against this value (against 100 Hz when it is `0`), so a cap the panel can actually hold keeps scrolling even
  - Recommended: 80-120. `sudo python3 scripts/scroll_speeds.py --measure` reports the rate your panel really achieves

- **`disable_hardware_pulsing`** (boolean, default: false)
  - `false` = the Pi's hardware PWM times each brightness pulse; `true` = software timing
  - Leave `false` where possible. Software timing is less exact, so a row, or the whole panel, can briefly flash brighter
  - Hardware pulsing needs the panel's OE line on GPIO 18 (`adafruit-hat-pwm`, `regular`, the Adafruit Triple LED Matrix Bonnet). With `adafruit-hat` the library uses software timing anyway
  - It also needs the Pi's onboard sound driver (`snd_bcm2835`) disabled, which `first_time_install.sh` does. Set `true` only if you need the Pi's own audio

- **`inverse_colors`** (boolean, default: false)
  - Inverts all colors (red becomes cyan, etc.)
  - Useful if your panel has inverted color channels
  - Set to `true` only if colors appear inverted

- **`show_refresh_rate`** (boolean, default: false)
  - Prints the live refresh rate to the console; nothing is drawn on the panel
  - Readable when you stop the service and run `sudo python3 run.py` in a terminal; under the service the output is buffered
  - `sudo python3 scripts/scroll_speeds.py --measure` is an easier way to see the real refresh rate

#### Advanced Panel Configuration (Advanced Users Only)

These settings are typically only needed for non-standard panels or custom configurations:

- **`led_rgb_sequence`** (string, default: "RGB")
  - Color channel order for your LED panel
  - Common values: "RGB", "RBG", "GRB", "GBR", "BRG", "BGR"
  - Most panels use "RGB", but some use "GRB" or other orders
  - If red shows as blue, try "BGR" (the Waveshare 96x48 V2 needs it)
  - Check your panel datasheet if colors appear wrong

- **`pixel_mapper_config`** (string, default: "")
  - Advanced pixel mapping configuration
  - Used for custom panel layouts, rotations, or transformations
  - Examples: "U-mapper", "Rotate:90", "Mirror:H"
  - Leave empty unless you need custom mapping
  - See rpi-rgb-led-matrix documentation for full options

- **`orientation`** (string, default: "normal")
  - Rotates the rendered image to match how the panel is physically mounted
  - Set to `"180"` (or use the "Upside Down" option in the web UI's Display
    settings) if the panel is mounted upside down — useful for optimizing
    where the Raspberry Pi and wiring sit relative to the mounting location
  - `"90"` and `"270"` are for a panel mounted on its side; they swap the
    display's width and height
  - Applied independently of `pixel_mapper_config` (appended as a trailing
    `Rotate:<degrees>` mapper), so custom mapper configs keep working alongside it

- **`row_address_type`** (integer, default: 0)
  - How rows are addressed on the panel
  - Most panels use 0 (direct addressing)
  - 1 = AB-addressed, 2 = direct row select, 3 = ABC-addressed,
    4 = ABC shift + DE direct (SM5266), 5 = SM5368 / B707 row shift register
  - ABC panels (no E line, e.g. many 128x64 FM6124 panels) use 3
  - Panels with SM5368 row drivers use 5 with `led_rgb_sequence` `"BGR"` —
    e.g. the Waveshare 96x48 V2 (back silkscreen `24S-A1`; the V1, `24S-A2.1`,
    uses the defaults). This is what Waveshare's `96X48_1_24_SM5368` panel
    type sets in their library fork.
  - SM5368 row drivers are timing-sensitive: if rows jump up and down or the
    bottom row shows a copy of other rows, raise `gpio_slowdown`. On a Pi 4
    with an Adafruit Triple LED Matrix Bonnet, 4 left rows jumping; 6–8 gave a
    stable image.
  - On a Raspberry Pi 5 the rgbmatrix library currently supports only 0 and 2
    (and `parallel` 1-3). Anything else would crash the display service, so on
    a Pi 5 the web UI offers only 0 and 2, the config API refuses the others,
    and if one is set in `config.json` anyway the display logs why and runs in
    fallback mode
  - Check your panel datasheet if display appears corrupted

- **`multiplexing`** (integer, 0-22, default: 0)
  - How pixels are wired on outdoor/specialty panels (P10, P8, P4 and P3 outdoor modules and similar) whose LEDs aren't laid out in straight rows
  - `0` = direct (standard indoor panels)
  - `1` Stripe, `2` Checkered, `3` Spiral, `4` ZStripe, `5` ZnMirrorZStripe,
    `6` Coreman, `7` Kaler2Scan, `8` ZStripeUneven, `9` P10-128x4-Z,
    `10` QiangLiQ8, `11` InversedZStripe, `12`–`14` P10Outdoor1R1G1B v1–v3,
    `15` P10CoremanMapper, `16` P8Outdoor1R1G1B, `17` FlippedStripe,
    `18` P10-32x16-HalfScan, `19` P10-32x16-QuarterScan, `20` P3Outdoor-64x64,
    `21` DoubleZMultiplex, `22` P4Outdoor-80x40
  - If the image is scrambled in a repeating pattern, try the value named after your panel first

- **`panel_type`** (string, default: `""`)
  - Sends a start-up initialization sequence to driver chips that need one
  - `""` = Standard (no initialization) — right for most panels, including FM6124 / FM6124D / FM6124DJ
  - `"FM6126A"` or `"FM6127"` for panels with those chips; try `"FM6126A"` if the panel stays dark or lights only the first pixel on Standard

### Runtime Configuration (`display.runtime`)

These settings control runtime behavior and GPIO timing:

- **`gpio_slowdown`** (integer, default: 3)
  - GPIO timing slowdown factor (0-10): slows GPIO writes so the panel electronics keep up. Higher is more reliable but lowers the refresh rate
  - **Critical setting**: depends on your Raspberry Pi model and your panel
  - **Raspberry Pi Zero/1**: 0-1
  - **Raspberry Pi 2/3**: 1-3
  - **Raspberry Pi 4**: 2-4 (the config template ships 3)
  - **Raspberry Pi 5**: 1–3 in PIO mode (`rp1_rio: 0`, the default). Start at `1` (the library treats `0` as `1` there) and raise it a step at a time if the image flickers or shows garbage — chained panels are the likeliest to need it
  - Panels on `row_address_type` 5 (SM5368 row drivers) can need 6-8 on a Pi 4
  - Too low: garbage, flicker or rows jumping. Too high: a lower refresh rate
  - If you experience issues, try adjusting this value up or down by 1

- **`rp1_rio`** (integer, 0 or 1, default: 0) — Raspberry Pi 5 only
  - Which driver the Pi 5's RP1 chip uses: `0` = PIO (default, less CPU), `1` = RIO (registered I/O, can reach a higher refresh rate)
  - In RIO mode the effect of `gpio_slowdown` is inverted: higher values may be faster
  - Ignored on a Pi 0-4, and applied only if the installed rgbmatrix library supports it

### Display Durations (`display.display_durations`)

Controls how long each screen stays visible in seconds before switching to the next one, keyed by screen. The easy way is the **Rotation** tab, which lists every screen.

- **Durations per screen**
  - Many plugins have several screens: hockey has `nhl_live`, `nhl_recent` and `nhl_upcoming`
  - Format: `"<screen>": <seconds>`
  - Example: `"nhl_live": 45` shows live hockey for 45 seconds
  - Example: `"weather": 20` shows the current weather for 20 seconds
  - If a screen has no duration here, the plugin's own is used (usually 15 seconds)
  - You can also set `display_duration` in each plugin's individual configuration

**Tips for Display Durations:**
- Longer durations (30-60 seconds) = more time to read content, slower cycling
- Shorter durations (10-20 seconds) = faster cycling, less time per display
- Balance based on your preference and how much information each display shows
- For example, if you want more focus on stocks, increase the stock plugin's duration value

### Display Format Settings

- **`use_short_date_format`** (boolean, default: true)
  - Currently has no effect. The web UI still saves it, but no core code
    reads it. Scoreboard plugins that offer a short date format read the
    setting from their own plugin config instead. See
    [CONFIG_REFERENCE.md](docs/CONFIG_REFERENCE.md#display--other-keys).

### Dynamic Duration Settings (`display.dynamic_duration`)

- **`max_duration_seconds`** (integer, optional)
  - Maximum duration cap for plugins that use dynamic durations
  - Some plugins can automatically adjust their display time based on content
  - This setting limits how long they can extend (prevents one display from dominating)
  - Example: If set to 60, a plugin can extend up to 60 seconds even if it requests longer
  - Leave unset to use the default cap (180 seconds; the web UI accepts 30-1800)

### Example Configuration

```json
{
  "display": {
    "hardware": {
      "rows": 32,
      "cols": 64,
      "chain_length": 2,
      "parallel": 1,
      "brightness": 90,
      "hardware_mapping": "adafruit-hat",
      "scan_mode": 0,
      "pwm_bits": 9,
      "pwm_dither_bits": 1,
      "pwm_lsb_nanoseconds": 130,
      "disable_hardware_pulsing": false,
      "inverse_colors": false,
      "show_refresh_rate": false,
      "limit_refresh_rate_hz": 100
    },
    "runtime": {
      "gpio_slowdown": 4
    },
    "display_durations": {
      "calendar": 30,
      "nhl_live": 45,
      "weather": 20,
      "stocks": 25
    },
    "use_short_date_format": true,
    "dynamic_duration": {
      "max_duration_seconds": 60
    }
  }
}
```

### Troubleshooting Display Settings

**Display is blank or shows garbage:**
- Check `rows`, `cols`, `chain_length`, and `parallel` match your physical setup
- Verify `hardware_mapping` matches your HAT/connection type
- Try adjusting `gpio_slowdown`
- Ensure your display doesn't need the E-Addressable line
- If it went blank right after a settings change, the Display tab shows a "simulation mode" banner, and `sudo journalctl -u ledmatrix` shows `Failed to initialize RGB Matrix` followed by the reason. When LEDMatrix refused the settings (for example more than 64 `rows`, `parallel` 2 on an `adafruit-hat` mapping, a misspelled `hardware_mapping`, or on a Raspberry Pi 5 a `row_address_type` other than 0 or 2), the message names each one: change them, save, and restart the display service. Otherwise the library itself failed, and its own message just before names the problem
- A repeating scramble points at `row_address_type` or `multiplexing`; a panel that stays dark, at `panel_type`

**Rows jump up and down, or the bottom row repeats other rows:**
- Raise `gpio_slowdown` a step at a time (SM5368 panels on `row_address_type` 5 can need 6-8 on a Pi 4)

**A row or the whole panel briefly flashes brighter:**
- Set `disable_hardware_pulsing` to `false` (needs the OE line on GPIO 18; see `hardware_mapping`)

**Colors are wrong or inverted:**
- Check `led_rgb_sequence` (try "GRB" if "RGB" doesn't work)
- Try setting `inverse_colors` to `true`
- Verify `hardware_mapping` is correct for your hardware

**Display flickers or is unstable:**
- Increase `gpio_slowdown` by 1-2
- Lower `limit_refresh_rate_hz` to 60-80
- Check power supply (LED matrices need adequate power)

**Display is too dim or too bright:**
- Adjust `brightness` (0-100)
- Very high brightness may require better power supply

**Performance issues:**
- Lower `limit_refresh_rate_hz`
- Reduce `pwm_bits` to 8
- Set `pwm_dither_bits` to 0
</details>

<details>
<summary>Manual SSH Commands (for reference)</summary>

The web interface's quick actions (Start/Stop/Restart Display) call
`sudo systemctl start|stop|restart ledmatrix.service` — see
`execute_system_action()` in
[`web_interface/blueprints/api_v3/system.py`](web_interface/blueprints/api_v3/system.py).
The service runs [`run.py`](run.py) as root.

To run the display in the foreground instead (for debugging), stop the service
first, then from the project root (e.g. `/home/ledpi/LEDMatrix`):

```bash
sudo systemctl stop ledmatrix.service
sudo python3 run.py          # add -d for debug logging
```

This only runs as long as your SSH session stays open.

### Convenience Scripts

Two convenience scripts are provided for easy service management:

- `start_display.sh` - Starts the LED matrix display service
- `stop_display.sh` - Stops the LED matrix display service

Make them executable with:
```bash
chmod +x start_display.sh stop_display.sh
```

Then use them to control the service:
```bash
sudo ./start_display.sh
sudo ./stop_display.sh
```

</details>

<details>
<summary>Service Installation Details</summary>

The first time install will handle this:
The LEDMatrix can be installed as a systemd service to run automatically at boot and be managed easily. The service runs as root to ensure proper hardware timing access for the LED matrix.

### Installing the Service (this is included in the first_time_install.sh)

1. Make the install script executable:
```bash
chmod +x scripts/install/install_service.sh
```

2. Run the install script with sudo:
```bash
sudo ./scripts/install/install_service.sh
```

The script will:
- Detect your user account and home directory
- Install `ledmatrix.service` (display, runs as root), `ledmatrix-web.service`
  (web interface, runs as your user) and the `ledmatrix-update-verify` units,
  with the correct paths
- Enable them to start on boot
- Start them immediately

### Managing the Service

The following commands are available to manage the service:

```bash
# Stop the display
sudo systemctl stop ledmatrix.service

# Start the display
sudo systemctl start ledmatrix.service

# Check service status
sudo systemctl status ledmatrix.service

# View logs
journalctl -u ledmatrix.service

# Disable autostart
sudo systemctl disable ledmatrix.service

# Enable autostart
sudo systemctl enable ledmatrix.service
```

</details>

<details>
<summary>Web Interface Installation Details</summary>

The first time install will handle this:
The LEDMatrix system includes Web Interface that runs on port 5000 and provides real-time display preview, configuration management, and on-demand display controls.

### Installing the Web Interface Service

> The first-time installer (`first_time_install.sh`) already installs the
> web service. The steps below only apply if you need to (re)install it
> manually.

1. Make the install script executable:
```bash
chmod +x scripts/install/install_web_service.sh
```

2. Run the install script with sudo:
```bash
sudo ./scripts/install/install_web_service.sh
```

The script will:
- Copy the web service file to `/etc/systemd/system/`
- Enable the service to start on boot
- Start the service immediately
- Show the service status

### Web Interface Configuration

The web interface can be configured to start automatically with the main display service:

1. In `config/config.json`, ensure the web interface autostart is enabled:
```json
{
    "web_display_autostart": true
}
```

2. The web interface will now start automatically when:
   - The system boots
   - The `web_display_autostart` setting is `true` in your config

### Accessing the Web Interface

Once installed, you can access the web interface at:
```
http://your-pi-ip:5000
```

### Managing the Web Interface Service

```bash
# Check service status
sudo systemctl status ledmatrix-web.service

# View logs
journalctl -u ledmatrix-web.service -f

# Stop the service
sudo systemctl stop ledmatrix-web.service

# Start the service
sudo systemctl start ledmatrix-web.service

# Disable autostart
sudo systemctl disable ledmatrix-web.service

# Enable autostart
sudo systemctl enable ledmatrix-web.service
```

### Web Interface Features

- **Real-time Display Preview**: See what's currently displayed on the LED matrix
- **Configuration Management**: Edit settings through a web interface
- **On-Demand Controls**: Start specific displays (weather, stocks, sports) on demand
- **Service Management**: Start/stop the main display service
- **System Controls**: Restart, update code, and manage the system
- **System Stats**: CPU, memory and temperature on the Overview tab
- **Logs**: View system logs in real-time

### Troubleshooting Web Interface

**Web Interface Not Accessible After Restart:**
1. Check if the web service is running: `sudo systemctl status ledmatrix-web.service`
2. Verify the service is enabled: `sudo systemctl is-enabled ledmatrix-web.service`
3. Check logs for errors: `journalctl -u ledmatrix-web.service -f`
4. Ensure `web_display_autostart` is set to `true` in `config/config.json`

**Port 5000 Not Accessible:**
1. Check if the service is running on the correct port
2. Verify firewall settings allow access to port 5000
3. Check if another service is using port 5000

**Service Fails to Start:**
1. Check Python dependencies are installed. The installer puts them in the
   system Python with `pip install --break-system-packages` (there is no
   virtual environment), so `python3 -c "import flask"` should succeed.
2. Check file permissions and ownership

</details>


### If you've read this far — thanks!  

-----------------------------------------------------------------------------------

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

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, the PR
flow, and how to add a plugin. Bug reports and feature requests go in
the [issue tracker](https://github.com/ChuckBuilds/LEDMatrix/issues).
Security issues should be reported privately per
[SECURITY.md](SECURITY.md).
