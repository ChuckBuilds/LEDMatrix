# Build your first display

From a box of parts to a display that shows the weather. You need no experience with a
Raspberry Pi. Plan about an hour and a half; for much of it you wait for the installer.

This guide builds the simplest setup: one Raspberry Pi that does everything. If you want
a server or an ESP32 board later, [compare the setups](../README.md#choose-your-setup);
starting this way loses you nothing.

```mermaid
flowchart LR
  A["1. Get the parts"] --> B["2. Prepare<br/>the SD card"] --> C["3. Connect<br/>the panels"] --> D["4. Power on<br/>and connect"] --> E["5. Install"] --> F["6. Set up<br/>the panels"] --> G["7. Add plugins"]
```

## 1. Get the parts

| Part | What it does |
|---|---|
| Raspberry Pi 4 (a 3B or 5 works too) | The small computer that runs LEDMatrix |
| Two 64x32 HUB75 panels | The display. Each comes with a flat **ribbon cable** for the picture and a **power cable** |
| Adafruit RGB Matrix Bonnet | A board that sits on the Pi and connects it to the panels |
| 5 V, 10 A power supply | Powers the panels and, through this Bonnet, the Pi. [Other boards](HARDWARE.md#power) can need a second supply |
| Micro-SD card, 16 GB or larger | The Pi's disk. You also need a way to plug it into your computer |

The [shopping list](HARDWARE.md#shopping-list) has links, and says which panels need
soldering: to start, choose ones that don't.

You also need a computer, and Wi-Fi or a network cable. The Pi 3B has only 2.4 GHz Wi-Fi.

## 2. Prepare the SD card

Follow [Prepare the SD card](PREPARE_SD_CARD.md), which has a picture of every step. Write
down what you choose for these; you need them again:

| | In this guide |
|---|---|
| **Hostname**, the Pi's name on your network | `ledpi` |
| **Username** and **password** | `ledpi`, and one of your own |

Choose your Wi-Fi there too. When it's done, put the card into the Pi, but **don't power
it on yet**.

## 3. Connect the panels

> [!IMPORTANT]
> Everything stays unplugged from the wall until step 4.

1. **Board on the Pi.** Press the Bonnet onto the Pi's two long rows of pins. All 40 pins
   go in, and the board covers the Pi instead of sticking out over its edge.
2. **Picture.** Look at the back of a panel. It has two identical sockets, and arrows
   that point from the **input** to the **output**. Run a ribbon cable from the Bonnet to
   the input of the first panel, and another from its output to the input of the second.
   The plugs have a bump that fits a notch in the socket, so they go in one way round.
3. **Power.** Plug the power cable into the socket in the middle of each panel. Fasten
   the other end to the Bonnet's screw terminal: **red to +5V, black to GND**. Swapping
   these two can destroy a panel, so check them twice.

<img src="https://github.com/user-attachments/assets/a0e167ae-37c6-4db9-b9ce-a2b957ca1a67" alt="The back of two panels in a row, connected to a Pi with a Bonnet" width="600">

*Seen from the back, the picture runs from left to right: ribbon cable from the Bonnet to
the first panel's input, then from its output to the next panel. The red and black cables
go to the screw terminal, and one 5 V supply plugs into the Bonnet.*

## 4. Power on and connect

1. Plug the 5 V supply into the round socket of the Bonnet. It powers the Pi too, as in the
   picture. **With the Triple Bonnet it doesn't:** there, connect the 5 V supply to the
   panels, and power the Pi over USB.
   **The panels stay dark for now.** That is normal: nothing draws on them yet. A light on
   the Pi blinks.
2. Wait about three minutes. The first start takes longer than later ones.
3. On your computer, open **PowerShell** (Windows) or **Terminal** (Mac, Linux), type this
   and press Enter:

   ```bash
   ssh ledpi@ledpi
   ```

   The first `ledpi` is your username, the second one the hostname.
4. It asks whether you trust this computer: type `yes`. Then type your password. **Nothing
   appears while you type it**; press Enter at the end.

You are connected when the line starts with `ledpi@ledpi`. What you type now runs on
the Pi.

| It says | Do this |
|---|---|
| `Could not resolve hostname` | Try `ssh ledpi@ledpi.local`. Or look up the Pi's address in your router's list of devices, and use it: `ssh ledpi@192.168.1.50` |
| `Connection timed out` or `refused` | Wait two more minutes. Then check that your computer is on the same network, and that SSH was turned on in step 2 |
| `Permission denied` | The username or password isn't the one from step 2 |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | Normal after writing the SD card again: [what to do](TROUBLESHOOTING.md#remote-host-identification-has-changed) |

If the Pi never appears, write the SD card again and check the Wi-Fi name and password,
or connect the Pi with a network cable.

## 5. Install LEDMatrix

Paste this one line and press Enter. On Windows, paste with a right click; on a Mac, with
<kbd>Command</kbd>+<kbd>V</kbd>.

```bash
curl -fsSL https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/scripts/install/one-shot-install.sh | bash
```

It takes 10 to 30 minutes and prints a lot of text. At the end it shows an address such as
`http://192.168.1.50:5000`: **write it down**. Then the Pi restarts by itself, and the
connection closes.

**What you should see:** a few minutes later, the panels show that same address. If they
stay dark or show garbage, go on: you set them up in the next step.

It stopped with an error? The message says what to do. You can run the same line again
safely.

<details>
<summary>The newest features, before they are released (beta)</summary>

The line above installs the newest release (the **stable** channel). The **beta** channel
follows the newest code. You need it for a server or an ESP32 until the release after
v3.10.0:

```bash
curl -fsSL https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/scripts/install/one-shot-install.sh | LEDMATRIX_CHANNEL=beta bash
```

You can switch later: on the **General** tab, under **Update Channel**.
</details>

## 6. Set up the panels

Open the address from step 5 in the browser of any device at home. `http://ledpi:5000`
often works too. This is the web interface, where you do everything from now on. Its
first page has a **Getting Started** list of these same steps.

1. Open the **Display** tab and fill in:

   | Setting | For two 64x32 panels on a Bonnet | Otherwise |
   |---|---|---|
   | **Rows** | 32 | The panel's height |
   | **Columns** | 64 | The panel's width, of one panel |
   | **Chain Length** | 2 | How many panels are connected in a row |
   | **Hardware Mapping** | `adafruit-hat` | See the [shopping list](HARDWARE.md#adapter-boards) |

2. Save.
3. Open the **Overview** tab and choose **Restart Display Service**.
4. Open the **General** tab, set your **Timezone**, city, state and country, and save.
   Clocks and weather use them.

**What you should see:** a readable picture across both panels. The **Overview** tab shows
the same picture.

| You see | Change |
|---|---|
| Nothing | Check the power, and that the ribbon cable is in the first panel's input |
| Only one panel works | **Chain Length**, and the cable between the panels |
| Garbage or sparkles | On the **Display** tab, under **Advanced Hardware & Display Options**, raise **GPIO Slowdown** by one, save, restart, repeat |
| Wrong colours | **LED RGB Sequence** |

More: [the panel is blank, garbled or flickers](TROUBLESHOOTING.md#the-panel-is-blank-garbled-or-flickers).

## 7. Add plugins

Everything LEDMatrix shows is a plugin.

1. Open the **Plugin Manager** tab and scroll to **Plugin Store**.
2. Install a clock and the weather: they need no account or key.
3. Under **Installed Plugins**, switch each one on. It appears on the panels within
   seconds.
4. Each plugin has a tab of its own in the second row, for its settings. For sports, that
   is where you choose your teams.

Impatient? **Run On-Demand** on a plugin's tab shows it right away.

**That's it: you have built a LEDMatrix.** Show it to us on
[Discord](https://discord.gg/RdrC37rEag).

## What next

| You want to | Read |
|---|---|
| Change the order, or how long each screen stays | The **Rotation** tab |
| Turn it off or dim it at night | The **Schedule** tab |
| Let it update itself | **General** tab: [updates](WEB_INTERFACE_GUIDE.md#general-tab) |
| Put panels above each other, or add more | [Several rows, and long chains](DISPLAY_SETTINGS.md#several-rows-and-long-chains) |
| Scroll everything as one long ticker | [Vegas mode](ADVANCED_FEATURES.md#1-vegas-scroll-mode) |
| Know what a page or button does | [Web interface](WEB_INTERFACE_GUIDE.md) |
| Show something nobody made yet | [Make your own plugin](../README.md#make-your-own-plugin) |
| Take it to another Wi-Fi | [WiFi](WIFI_NETWORK_SETUP.md): without a network it opens one of its own, `LEDMatrix-Setup` |
| Fix a problem | [Troubleshooting](TROUBLESHOOTING.md) |

## Words you will meet

| Word | Meaning |
|---|---|
| **HUB75** | The kind of socket these panels have. The panels are also sold as "RGB LED matrix" |
| **64x32** | Width x height in dots (pixels) |
| **P2.5, P4** | The distance between two dots, in millimetres. Smaller means a smaller, finer display |
| **Chain** | Panels connected in a row, one to the next |
| **Bonnet, HAT** | A board that sits on the Pi |
| **SSH** | Typing commands on another computer over the network |
| **Hostname, IP address** | The name and the number of a device on your network |
| **Service** | A program that starts by itself and keeps running |
| **Plugin** | One thing the display can show |
