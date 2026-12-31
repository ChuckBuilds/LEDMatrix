# Troubleshooting Guide

- [The panel is blank, garbled or flickers](#the-panel-is-blank-garbled-or-flickers)
- [I can't reach my Pi](#i-cant-reach-my-pi)
- [Quick checks](#quick-diagnosis-steps)
- [Problems by category](#common-issues-by-category): web interface, WiFi, plugins, weather
- [Can't reach the Pi over SSH after installing](#cant-reach-the-pi-over-ssh-after-installing)
- [A setting has no effect, or changes are not saved](#settings-problems)

## The panel is blank, garbled or flickers

A new installation shows its own web address on the panel. If you see that, the
wiring and settings are right, and only plugins are missing.

Otherwise, first look at the **Display** tab of the web interface
(`http://<your-pi>:5000`). A "simulation mode" banner there means that the panel
could not be started; `sudo journalctl -u ledmatrix -n 50` says why, after
`Failed to initialize RGB Matrix`.

All settings below are on the Display tab. Save, then click **Restart Display
Service** on the **Overview** tab.

| What you see | Try, in this order |
|---|---|
| Nothing at all | Panel power on? Ribbon cable in the panel's **input** (the arrows on the back point away from it)? Then **Hardware Mapping**: `adafruit-hat` for an Adafruit HAT or Bonnet, `adafruit-hat-pwm` only if you soldered the PWM jumper, `regular` for direct wiring and the Triple Bonnet. Then **Panel Type** (`FM6126A` or `FM6127`), for panels with those driver chips |
| Only one of several panels works | **Chain Length** is the number of panels in a row. The default is 2: set it to 1 for a single panel |
| Garbage, sparkles, jumping rows | Raise **GPIO Slowdown** one step at a time. Usual: Pi Zero and 1: 0-1, Pi 2 and 3: 1-3, Pi 4: 2-4, Pi 5: 1-3 |
| The top and bottom halves show the same, or every other part is missing, on a 64 row panel | The panel needs the **E line**: solder the E jumper on the HAT (see the panel's or HAT's guide) |
| The bottom half of a 64x32 panel stays black | [Only the top half lights up](#only-the-top-half-of-a-64x32-panel-lights-up) |
| Scrambled in a repeating pattern | **Multiplexing**, then **Row Address Type**. Most indoor panels use 0 for both |
| While text scrolls, the top half of the picture is shifted sideways | Update LEDMatrix first: newer versions correct this for most layouts. If it stays, set **Scan Mode** to 1, which can make moving edges look grainy |
| Wrong colours | **LED RGB Sequence**, for example `RBG` or `BGR` |
| Flicker, or scrolling that stutters | [Step by step](#flicker-and-stutter-step-by-step) |
| Dim, or it restarts on bright pictures | The power supply is too weak. Count [4 A for each panel and 2 A for the Pi](HARDWARE.md#power) |

### Only the top half of a 64x32 panel lights up

The top 16 rows are fine and the bottom 16 stay black, on every panel and with every cable.
Check the ribbon cable first. If that isn't it, the panel may be a **1/32 scan** type (look
for "1/32 scan" in the shop's description). Most 64x32 panels are 1/16 scan. A 1/32 scan
panel needs the [E line](HARDWARE.md#the-e-address-line), and is driven as if it had 64 rows.

> [!NOTE]
> This comes from a LEDMatrix user who got two such panels working on a Pi 4 with an
> Adafruit Bonnet. We have no such panel to test, and it did not help everyone.

1. Connect the E line on your adapter board.
2. On the **Display** tab, set **Rows** to 64, although the panel has 32. Leave **Row
   Address Type** and **Multiplexing** at 0. Save.
3. The picture is now made for 64 rows, so its lower half is missing. To correct that, open
   the **Config Editor** tab, find `pixel_mapper_config` under `display` → `hardware`, and
   enter the line for your panels:

   | Panels in a row | `pixel_mapper_config` |
   |---|---|
   | 1 | `"Remap:64,32\|0,0n"` |
   | 2 | `"Remap:128,32\|64,0n\|0,0n"` |
   | 2, if the halves are swapped | `"Remap:128,32\|0,0n\|64,0n"` |

   The first two numbers are the width and height of the whole display. After them comes one
   part for each panel, so their number must match **Chain Length**.
4. Save, then restart the display service.

### Flicker and stutter, step by step

Change one thing at a time, and restart the display service after each. Stop when it looks
right.

1. **Power.** Does the web interface say `under-voltage detected right now`? Then the Pi gets
   too little voltage. A supply with plenty of amps can still cause this through long or thin
   cables: use short, thick ones. The **Tools** tab shows whether it happened since the last
   start.
2. **PWM jumper.** On an Adafruit HAT or Bonnet, the
   [soldered jumper](HARDWARE.md#optional-but-recommended-mod-for-adafruit-rgb-matrix-bonnet)
   makes a big difference against sudden brighter flashes. Set **Hardware Mapping** to
   `adafruit-hat-pwm` only if you soldered it: without the jumper, the panel can stay dark.
   With the jumper, or a Triple Bonnet, leave **Disable Hardware Pulsing** off.
3. **GPIO Slowdown.** Sparkles or jumping rows: one step up. A clean picture that flickers:
   try one step down, which makes the panel refresh faster.
4. **Limit Refresh Rate (Hz).** Flicker that comes and goes while the Pi is busy often means
   that it can't hold the rate you ask for. Measure what it manages, and set the limit a
   little below that:

   ```bash
   cd ~/LEDMatrix
   sudo systemctl stop ledmatrix
   sudo python3 scripts/scroll_speeds.py --measure
   sudo systemctl start ledmatrix
   ```

   Don't go too low: at 30 Hz, everyone sees flicker.
5. **PWM Bits.** Lower it to 8, then 7. The panel refreshes faster and loses only the
   subtlest shades.
6. **Scrolling that stutters.** Use fewer plugins, above all on a Pi 3 or a Zero 2 W. Short
   stutters just after a start, while plugins load their data, are normal. In Vegas mode, the
   **Logs** tab shows the speed reached, as `Vegas FPS`.

A Pi 3B can drive large displays, such as three 128x64 panels, but has little to spare. A
Pi 4 loads data faster; the settings above still matter there.

What each setting does is in
[Display settings](DISPLAY_SETTINGS.md). For a display fed over
the network, see [NETWORK_DISPLAY.md](NETWORK_DISPLAY.md).

## I can't reach my Pi

In this order. The first step that works tells you what was wrong.

1. **Wait.** After the installation, the web page can take 15 minutes to appear the first
   time, with a slow SD card or Wi-Fi. After a normal restart, allow a few minutes.
2. **Use the number, not the name.** `http://ledpi:5000` doesn't work in every home network.
   Look up the Pi's IP address in your router's list of devices, and open
   `http://<that address>:5000`. It starts with `http`, not `https`, and needs the `:5000`.
   The address can change; most routers can reserve one for the Pi.
3. **Is it on your network?** If the router doesn't list the Pi, look at the Wi-Fi networks
   around you. **LEDMatrix-Setup** means that the Pi lost your Wi-Fi:
   [bring it back](#cant-reach-the-pi-over-ssh-after-installing). This is also what happens
   when you change your Wi-Fi's name or password. Without that network, connect a network
   cable, or a keyboard and a screen.
4. **SSH works, but not the web page?** Then only the web interface has a problem. Restart
   it, and read why it stopped:

   ```bash
   sudo systemctl restart ledmatrix-web
   sudo journalctl -u ledmatrix-web -n 50
   ```

   If that doesn't help, see
   [Web interface & service issues](#web-interface--service-issues). Running the
   [installer](GETTING_STARTED.md#5-install-ledmatrix) again is safe and often repairs it.
5. **The web page opens, but reacts badly?** Try another browser.
6. **Nothing works, or it forgets everything after a restart?** Unplug the power for ten
   seconds. If the trouble comes back, suspect the SD card: they wear out. Write a new one
   and [start again](PREPARE_SD_CARD.md).

### "Remote host identification has changed"

SSH shows this warning after you write the SD card again. The Pi has a new key, and your
computer remembers the old one. If you did **not** write the card again, find out first which
device has that address.

Make your computer forget the old key, with the name or address you connect to. This is the
same in PowerShell, on a Mac and on Linux:

```bash
ssh-keygen -R ledpi
```

Connect again and answer `yes`.

## Quick Diagnosis Steps

Run these checks first to quickly identify common issues:

### 1. Check Service Status

```bash
# Check all LEDMatrix services
sudo systemctl status ledmatrix
sudo systemctl status ledmatrix-web
sudo systemctl status ledmatrix-wifi-monitor

# Is the setup hotspot on?
nmcli connection show --active
```

**Note:** Look for `active (running)` status and check for error messages in the output.

### 2. View Service Logs

**IMPORTANT:** The web service logs to **syslog**, NOT stdout. Use `journalctl` to view logs:

```bash
# View all recent logs
sudo journalctl -u ledmatrix -n 50
sudo journalctl -u ledmatrix-web -n 50

# Follow logs in real-time
sudo journalctl -u ledmatrix -f

# View logs from last hour
sudo journalctl -u ledmatrix-web --since "1 hour ago"

# Filter for errors only
sudo journalctl -u ledmatrix -p err
```

### 3. Run Diagnostic Scripts

```bash
# Web interface diagnostics
bash scripts/diagnose_web_interface.sh

# WiFi setup verification
./scripts/verify_wifi_setup.sh

# Captive portal troubleshooting
./scripts/troubleshoot_captive_portal.sh
```

> Weather is provided by the `ledmatrix-weather` plugin (installed via the
> Plugin Store). It needs no API key; see
> [Weather shows no data](#weather-shows-no-data).

### 4. Check Configuration

```bash
# Verify web interface autostart
cat config/config.json | grep web_display_autostart

# Check plugin enabled status
cat config/config.json | grep -A 2 "plugin-id"

# Verify API keys present
ls -l config/config_secrets.json
```

### 5. Test Manual Startup

```bash
# Test web interface manually
python3 web_interface/start.py

# If it works manually but not as a service, check systemd service file
```

---

## Common Issues by Category

### Installation & Build Issues

#### "This version of Raspberry Pi OS is not supported"

LEDMatrix installs on Raspberry Pi OS Lite **Trixie** (Debian 13, Python
3.13) or **Bookworm** (Debian 12, Python 3.11). The installer checks
`/etc/os-release` before it changes anything and stops on anything else.

**Check what you have:**
```bash
grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release
python3 --version
```

**Solutions:**
- `VERSION_ID="11"` (Bullseye) or older: flash a new card with Raspberry Pi
  Imager, choosing Raspberry Pi OS Lite (64-bit). Trixie is recommended;
  Bookworm (Legacy) also works. An in-place upgrade from Bullseye is not
  supported by Raspberry Pi and is not worth the risk.
- "A desktop is running": use the Lite image, not the desktop one, or boot
  to the console with `sudo systemctl set-default multi-user.target` and
  reboot. Desktop packages that are installed but not running only produce a
  warning, and the install continues.
- "python3 is Python 3.x; LEDMatrix needs Python 3.11 or newer": something
  has replaced the system `python3`. Point it back at the OS's own Python
  (`/usr/bin/python3` should be 3.11 on Bookworm, 3.13 on Trixie).
- `sudo bash scripts/check_system_compatibility.sh` runs the same checks
  without installing anything.

#### "This Pi manages its network with dhcpcd, not NetworkManager"

A warning, not an error: the install carries on and the display works. But
choosing a WiFi network from the web page and the `LEDMatrix-Setup` hotspot
both need NetworkManager, the default on Bookworm and Trixie. It appears
when dhcpcd was selected in `raspi-config`. Switch back with a keyboard and
screen attached (or over Ethernet), since the WiFi connection drops briefly:

```bash
sudo raspi-config   # Advanced Options -> Network Config -> NetworkManager
sudo reboot
```

#### Step 6 fails: "Failed building wheel for rgbmatrix"

**Symptoms:**

```
note: This error originates from a subprocess, and is likely not a problem with pip.
  ERROR: Failed building wheel for rgbmatrix
Failed to build rgbmatrix
✗ Failed to install rpi-rgb-led-matrix Python package
```

**Cause:**

Almost always the kernel's out-of-memory killer, not missing build tools. The
`rpi-rgb-led-matrix` library compiles roughly 45 C++ translation units, two of
them Cython-generated — a single `cc1plus` on those can peak near 800MB. The
build system defaults to running several of those at once, which exceeds RAM on
512MB and 1GB boards. Because the OOM killer writes nothing to pip's output, the
failure looks like a toolchain problem, and `sudo apt install -y
python-dev-is-python3 cmake build-essential` will report everything is already
up to date.

**How to confirm:**

```bash
dmesg -T | grep -i "out of memory"     # look for "Killed process ... (cc1plus)"
free -h                                 # total RAM and swap
```

**Fix:**

Current versions of the installer handle this automatically: they cap build
parallelism based on available RAM and add a temporary swapfile for the build,
removing it when the build finishes. If you are on an older checkout, or the
temporary swapfile could not be created, either force a serial compile:

```bash
sudo ./first_time_install.sh --build-jobs 1
```

or add permanent swap and re-run the installer, which resumes at Step 6:

```bash
sudo apt install -y dphys-swapfile
sudo sed -i 's/^#\?CONF_SWAPSIZE=.*/CONF_SWAPSIZE=2048/' /etc/dphys-swapfile
sudo sed -i 's/^#\?CONF_MAXSWAP=.*/CONF_MAXSWAP=2048/' /etc/dphys-swapfile
sudo dphys-swapfile swapoff && sudo dphys-swapfile setup && sudo dphys-swapfile swapon
sudo ./first_time_install.sh
```

`CONF_MAXSWAP` matters: it defaults to 2048 and silently clamps `CONF_SWAPSIZE`,
so setting only `CONF_SWAPSIZE` to a larger value has no effect.

**Related:**

- The installer needs roughly 3GB free on the card to place the swapfile. If
  disk is tight it will say so and skip the swapfile: `sudo apt clean` first.
- `sudo bash scripts/check_system_compatibility.sh` reports RAM and disk.
- `sudo bash scripts/diagnose_dependencies.sh` dumps build-dependency state.

---

### Web Interface & Service Issues

#### Service Not Running/Starting

**Symptoms:**
- Cannot access web interface at http://your-pi-ip:5000
- `systemctl status ledmatrix-web` shows `inactive (dead)`

**Solutions:**

1. **Start the service:**
   ```bash
   sudo systemctl start ledmatrix-web
   ```

2. **Enable on boot:**
   ```bash
   sudo systemctl enable ledmatrix-web
   ```

3. **Check why it failed:**
   ```bash
   sudo journalctl -u ledmatrix-web -n 50
   ```

#### web_display_autostart is False

**Symptoms:**
- Service exists but web interface doesn't start automatically
- Logs show service starting but nothing happens

**Solution:**

```bash
# Edit config.json
nano config/config.json

# Set web_display_autostart to true
{
  "web_display_autostart": true,
  ...
}

# Restart service
sudo systemctl restart ledmatrix-web
```

#### Import or Dependency Errors

**Symptoms:**
- Logs show `ModuleNotFoundError` or `ImportError`
- Service fails to start with Python errors

**Solutions:**

1. **Install dependencies** as root, so the root display service can import
   them:
   ```bash
   sudo python3 -m pip install --break-system-packages --no-cache-dir -r requirements.txt
   sudo python3 -m pip install --break-system-packages --no-cache-dir -r web_interface/requirements.txt
   ```

2. **Test imports step-by-step:**
   ```bash
   python3 -c "from src.config_manager import ConfigManager; print('OK')"
   python3 -c "from src.plugin_system.plugin_manager import PluginManager; print('OK')"
   python3 -c "from web_interface.app import app; print('OK')"
   ```

3. **Check Python path:**
   ```bash
   python3 -c "import sys; print(sys.path)"
   ```

#### Port Already in Use

**Symptoms:**
- Error: `Address already in use`
- Service fails to bind to port 5000

**Solutions:**

1. **Check what's using the port:**
   ```bash
   sudo lsof -i :5000
   ```

2. **Kill the conflicting process:**
   ```bash
   sudo kill -9 <PID>
   ```

   Leave the web interface itself on port 5000: the setup hotspot sends people
   there, and an edited `start.py` stops automatic updates.

#### Permission Issues

**Symptoms:**
- `Permission denied` errors in logs
- Cannot read/write configuration files

**Solutions:**

[PERMISSIONS.md](PERMISSIONS.md) lists the expected owner and mode of every
file and directory, and which `scripts/fix_perms/` script to run as which
user. Don't `chown -R` the whole project: the two sudo helper scripts in
`scripts/fix_perms/` must stay owned by root.

```bash
# Config files: web user owns both; secrets must stay 640
stat -c '%U:%G %a %n' config/config.json config/config_secrets.json
sudo chmod 644 config/config.json
sudo chmod 640 config/config_secrets.json

# Which user the web interface runs as
sudo systemctl cat ledmatrix-web | grep User
```

#### Flask/Blueprint Import Errors

**Symptoms:**
- `ImportError: cannot import name 'app'`
- `ModuleNotFoundError: No module named 'blueprints'`

**Solutions:**

1. **Verify file structure:**
   ```bash
   ls -l web_interface/app.py
   ls -ld web_interface/blueprints/api_v3/
   ls -l web_interface/blueprints/pages_v3.py
   ```

2. **Check for __init__.py files:**
   ```bash
   ls -l web_interface/__init__.py
   ls -l web_interface/blueprints/__init__.py
   ```

3. **Test import manually:**
   ```bash
   cd /home/ledpi/LEDMatrix
   python3 -c "from web_interface.app import app"
   ```

---

#### Issue: Updates and the update channel

**Symptoms:**
- The General tab says "Stable: this device runs code newer than the newest
  release ... keeps following main"
- Tools shows a version such as `v3.8.0` instead of a branch name, or `git
  status` over SSH says `HEAD detached at v3.8.0`
- Update Code says "already up to date" while GitHub's `main` has newer commits

**Explanation:** these are the Stable update channel working as intended
(`auto_update.channel`, General → Update Channel). Stable installs the
newest release tag, which git checks out without a branch ("detached
HEAD"); that is normal and every update path handles it. Stable never
installs an older version than the one running, so a device that is ahead of
the newest release keeps following `main` until a release includes its
commit, then switches to releases on its own.

**Solutions:**

1. **Want the newest code instead?** Set Update Channel to **Beta** and click
   Update Code. The device leaves the release for `main` and pulls it.
   Or from SSH:
   ```bash
   curl -X POST http://localhost:5000/api/v3/system/update-channel \
        -H 'Content-Type: application/json' -d '{"channel": "beta"}'
   ```
2. **See what the next update will do:**
   ```bash
   curl 'http://localhost:5000/api/v3/system/update-channel?fetch=1'
   ```
3. **Local changes after a channel switch:** edits that no longer fit the new
   version are kept in the git stash rather than lost; `git stash list`
   shows them as "LEDMatrix autostash before update".
4. **A new install is on a release, not `main`.** The one-shot installer
   checks out the newest release. For the newest code instead, install with
   `LEDMATRIX_CHANNEL=beta`:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/scripts/install/one-shot-install.sh | LEDMATRIX_CHANNEL=beta bash
   ```

---

#### Issue: Update Code Fails

| Message | Cause |
|---|---|
| `you need to resolve your current index first`, `needs merge` or `unmerged files` | An earlier update stopped halfway, because a file of LEDMatrix itself had been changed on the Pi. Every update fails until this is cleared |
| `not a git repository` | Over SSH: you aren't in the LEDMatrix folder. Type `cd ~/LEDMatrix` first. If it still says so, that folder was copied from a ZIP file: run the [installer](GETTING_STARTED.md#5-install-ledmatrix), which keeps the old folder as `LEDMatrix.old-` and the date. Your `config.json` and `config_secrets.json` are in its `config` folder: copy them into the new one, and install your plugins again from the **Plugin Manager** tab. Or, from a version without plugins, [start here](MIGRATION_GUIDE.md#from-a-version-without-plugins) |

To clear a half-finished update, connect over SSH. **Changes you made to LEDMatrix's own
files are undone.** The second and third line save your settings and those changes in your
home folder first:

```bash
cd ~/LEDMatrix
cp -r config ~/ledmatrix-config-backup
git diff HEAD > ~/my-ledmatrix-changes.txt
git rebase --abort      # "no rebase in progress" is fine
git reset --hard
```

Then click **Update Code** again. Your settings normally stay as they are. Only with a very
old version can they be gone: copy `config.json` back from `~/ledmatrix-config-backup`.

If the update stops the same way again, this copy has commits of its own. Keep them on a
separate branch, go to the newest code, and run the installer, which also brings everything
around it up to date:

```bash
cd ~/LEDMatrix
git rebase --abort
git fetch origin && git branch "my-changes-$(date +%s)" && git reset --hard origin/main
sudo ./first_time_install.sh
```

---

#### Issue: "service settings ... are not applied yet" after an update

**Symptoms:**
- Update Code's message, or the web interface log, says an update changes
  service settings that are not applied yet, and to run the installer
- The display logs `ledmatrix.service differs from systemd/ledmatrix.service`
  at startup

**Explanation:** updates install the systemd units a new version changes
through the root helper `/usr/local/sbin/ledmatrix-refresh-units`, which the
installer sets up and grants to the web user in
`/etc/sudoers.d/ledmatrix_web`. A device installed before that has neither,
so the new unit settings (for example the display's watchdog) wait for a
reinstall. The update itself is fine.

**Solution:** re-run the installer once, as root:
```bash
cd ~/LEDMatrix
sudo ./first_time_install.sh
# or, lighter: install the units and helper, then the sudo rules
sudo ./scripts/install/install_service.sh
./scripts/install/configure_web_sudo.sh
```
Check it worked:
```bash
ls -l /usr/local/sbin/ledmatrix-refresh-units   # root root, rwxr-xr-x
sudo -l | grep ledmatrix-refresh-units           # the two rules
```
A message that the helper **refused** a unit (`refusing to install it`)
means a template in `systemd/` was edited so that it would run as another
account or from another folder. The message names the template. Look at
what changed with `git diff -- systemd/`, save any edit you want to keep,
then restore only that file, for example
`git checkout -- systemd/ledmatrix-web.service`.

---

### WiFi & AP Mode Issues

#### Can't Reach the Pi over SSH after Installing

There are two unrelated causes. Try `ping ledpi` and look at the WiFi networks around you:

| What you see | Cause |
|---|---|
| A WiFi network called **LEDMatrix-Setup** | The Pi lost your WiFi and opened its own network for setup |
| The Pi answers `ping`, perhaps even the web page loads, but SSH closes at once: `kex_exchange_identification: Connection closed by remote host` | It ran out of memory |

**It opened its own network.** About 90 seconds after losing WiFi, with no Ethernet
connected, the Pi makes an open network, **LEDMatrix-Setup**, and leaves yours.

1. Join **LEDMatrix-Setup** with your phone or computer. It has no password.
2. Open `http://192.168.4.1:5000`, go to the **WiFi** tab and choose your network.
3. Join your own network again. The Pi is back there within a minute or so.

You can also log in with `ssh ledpi@192.168.4.1` and run
`sudo nmcli device wifi connect "YourNetwork" password "YourPassword"`. That ends the
setup network and this SSH connection with it. With an Ethernet cable, SSH keeps working
at the Pi's Ethernet address.

To stop it from ever opening that network, switch off **Auto-Enable AP Mode** on the
**WiFi** tab. If the Pi then loses your WiFi, you need a cable, or a keyboard and a
screen, to get back in.

To turn the WiFi monitor off entirely (over Ethernet or with a keyboard and a screen,
**not** over LEDMatrix-Setup, because it cuts that connection halfway):

```bash
sudo systemctl disable --now ledmatrix-wifi-monitor
curl -X POST http://localhost:5000/api/v3/wifi/ap/disable     # end the setup network
# or, if the web interface is not running:
sudo systemctl stop hostapd dnsmasq
sudo nmcli connection down LEDMatrix-Setup-AP
```

Then, either way, connect to your own network:

```bash
sudo nmcli device wifi connect "YourNetwork" password "YourPassword"
```

**It ran out of memory.** On a board with 512 MB or 1 GB, nothing new can start any
more, SSH included, and the panel is usually dark. Only unplugging the power helps. See
[LOW_MEMORY_BOARDS.md](LOW_MEMORY_BOARDS.md) for how to prevent it.

Afterwards, check the installation:

```bash
cd ~/LEDMatrix
./scripts/verify_installation.sh
```

#### AP Mode Not Activating

**Symptoms:**
- WiFi disconnected but AP mode doesn't start
- Cannot find "LEDMatrix-Setup" network

**Solutions:**

1. **Check auto-enable setting:**
   ```bash
   cat config/wifi_config.json | grep auto_enable_ap_mode
   # Should show: "auto_enable_ap_mode": true
   ```

2. **Verify WiFi monitor service is running:**
   ```bash
   sudo systemctl status ledmatrix-wifi-monitor
   ```

3. **Wait for grace period (90 seconds):**
   - AP mode requires 3 consecutive disconnected checks at 30-second intervals
   - Total wait time: 90 seconds after WiFi disconnects

4. **Check if Ethernet is connected:**
   ```bash
   nmcli device status
   # If Ethernet is connected, AP mode won't activate
   ```

5. **Check required services:**
   ```bash
   systemctl is-active NetworkManager   # must say "active"
   sudo systemctl status hostapd
   sudo systemctl status dnsmasq
   ```
   On a fresh install `hostapd` shows as **masked**. That is expected, on
   Bookworm and Trixie alike: Debian's hostapd package masks the service
   when it is installed without a configuration, so the hotspot is brought
   up through NetworkManager instead (look for `nmcli hotspot fallback` in
   `journalctl -u ledmatrix-wifi-monitor`). If NetworkManager is not
   active, see "This Pi manages its network with dhcpcd" above.

6. **Manually enable AP mode:**
   ```bash
   # Via API (the WiFi blueprint is mounted under /api/v3)
   curl -X POST http://localhost:5000/api/v3/wifi/ap/enable

   # Via Python
   python3 -c "
   from src.wifi_manager import WiFiManager
   wm = WiFiManager()
   wm.enable_ap_mode()
   "
   ```

#### Cannot Connect to AP Mode / Connection Refused

**Symptoms:**
- Can see "LEDMatrix-Setup" network but can't connect to web interface
- Browser shows "Connection Refused" or "Can't connect to server"
- AP mode active but web interface not accessible

**Solutions:**

1. **Verify web server is running:**
   ```bash
   sudo systemctl status ledmatrix-web
   # Should be active (running)
   ```

2. **Use correct IP address and port:**
   - Correct: `http://192.168.4.1:5000`
   - `http://192.168.4.1` without the port may not work

3. **Check wlan0 has correct IP:**
   ```bash
   ip addr show wlan0
   # Should show: inet 192.168.4.1/24
   ```

4. **Verify the hotspot is on:**
   ```bash
   nmcli connection show --active   # LEDMatrix-Setup-AP
   ```
   Where hostapd is used instead, `systemctl is-active hostapd dnsmasq` says
   `active` twice.

5. **Test from the Pi itself:**
   ```bash
   curl http://192.168.4.1:5000
   # Should return HTML
   ```

#### DNS Resolution Failures

**Symptoms:**
- Captive portal doesn't redirect automatically
- DNS lookups fail when connected to AP mode

**Solutions:**

1. **Check dnsmasq status:**
   ```bash
   sudo systemctl status dnsmasq
   sudo journalctl -u dnsmasq -n 20
   ```

2. **Verify DNS configuration:**
   ```bash
   # One of the two, depending on how the hotspot was started
   cat /etc/NetworkManager/dnsmasq-shared.d/ledmatrix-captive.conf
   cat /etc/dnsmasq.d/ledmatrix-captive.conf
   ```

3. **Test DNS resolution:**
   ```bash
   nslookup captive.apple.com
   # Should resolve to 192.168.4.1 when in AP mode
   ```

4. **Manual captive portal testing:**
   - Try these URLs manually:
     - `http://192.168.4.1:5000`
     - `http://captive.apple.com`
     - `http://connectivitycheck.gstatic.com/generate_204`

#### Firewall Blocking Port 5000

**Symptoms:**
- Services running but cannot connect
- Works from Pi but not from other devices

**Solutions:**

1. **Check UFW status:**
   ```bash
   sudo ufw status
   ```

2. **Allow port 5000:**
   ```bash
   sudo ufw allow 5000/tcp
   ```

3. **Check iptables:**
   ```bash
   sudo iptables -L -n
   ```

4. **Temporarily disable firewall to test:**
   ```bash
   sudo ufw disable
   # Test if it works, then re-enable and add rule
   sudo ufw enable
   sudo ufw allow 5000/tcp
   ```

---

### Settings Problems

Settings are in `config/config.json`, API keys and passwords in
`config/config_secrets.json`. Every plugin has a section named after its id. Changing
settings in the web interface avoids most of the problems below; every key is explained
in [CONFIG_REFERENCE.md](CONFIG_REFERENCE.md).

#### A Setting Has No Effect, or the Log Warns About It

| Message or symptom | Cause |
|---|---|
| Nothing loads after editing by hand | Invalid JSON, often a comma after the last entry. Check it with `python3 -m json.tool config/config.json` |
| `Plugin X config does not match its schema (loading anyway)` | A wrong type (`"30"` instead of `30`, `"true"` instead of `true`, a text where a `{ }` section belongs) or a missing required setting. The message says which |
| `Plugin 'X' has no config_schema.json` | The plugin's settings can't be checked. For its author: [Plugin settings](PLUGIN_CONFIGURATION_GUIDE.md) |
| `Plugin ID 'X' conflicts with reserved config key` | The plugin has the name of one of LEDMatrix's own settings and must be renamed |
| `Plugin ID 'X' may conflict with 'x'` | Two plugin ids differ only in upper and lower case |

#### Changes Are Not Saved

Look at the message in the web interface, then check that the disk is not full (`df -h`)
and that your user may write to `config/` ([PERMISSIONS.md](PERMISSIONS.md)). The reason
is in `sudo journalctl -u ledmatrix-web -n 50`.

To see what LEDMatrix has stored; passwords and keys are left out:

```bash
curl http://localhost:5000/api/v3/config/main
curl "http://localhost:5000/api/v3/plugins/config?plugin_id=football-scoreboard"
```

#### Going Back to Earlier Settings

Before each save, LEDMatrix copies the old settings to `config/backups/` and keeps the
five newest copies. List them, then copy one back; replace the date and time in this
example with those of the copy you want:

```bash
ls -la config/backups/
cp config/backups/config.json.backup.20261230_184502_123456 config/config.json
```

#### Enable Debug Logging

There is no setting for it. Run the display in the foreground:

```bash
sudo systemctl stop ledmatrix
sudo python3 run.py -d        # or: sudo LEDMATRIX_DEBUG=true python3 run.py
```

Only the value `true` works; `1` is ignored. Press Ctrl+C to stop, then
`sudo systemctl start ledmatrix`.

---

### Plugin Issues

#### The Plugin Is On, but Nothing Shows

A plugin with nothing to show is skipped, without an error. That is what usually happens with
sports. On the plugin's own tab, check all of these:

| Check | Why |
|---|---|
| The league is enabled | One plugin can have several, each with its own switch: football has the NFL and college football |
| Live, recent or upcoming games are on | Each league has its own switch for each |
| Your favorite teams | With "favorite teams only" on, all other games are left out |
| The league is playing | Out of season, there can be nothing to show |

Then find out whether it is the plugin or the rotation:

1. Click **Run On-Demand** on the plugin's tab, which shows it right away. If the panel stays
   on something else, look in the **Logs** tab for `No content for on-demand mode`: the
   plugin works, but has nothing to show.
2. Try a plugin that always has something, such as a clock.
3. Did you install many plugins at once? They load their data one after the other. Give a
   small Pi a few minutes.

#### Plugin Not Enabled

**Symptoms:**
- Plugin installed but doesn't appear in rotation
- Plugin shows in web interface but is greyed out

**Solutions:**

1. **Enable in configuration:**
   ```json
   {
     "plugin-id": {
       "enabled": true,
       ...
     }
   }
   ```

   Or toggle the plugin on in the **Plugin Manager** tab, which writes the
   same flag.

2. **Wait a few seconds.** The display service watches `config.json` and
   loads a newly enabled plugin without a restart
   (`DisplayController._reconcile_enabled_plugins()` in
   [`src/display_controller.py`](../src/display_controller.py)). This
   needs hot reload, which is on unless `LEDMATRIX_HOT_RELOAD=false` is set.

3. **If it still does not appear**, check the logs for a config validation
   error, then restart: `sudo systemctl restart ledmatrix`

#### Plugin Not Loading

**Symptoms:**
- Plugin enabled but not showing
- Errors in logs about plugin

**Solutions:**

1. **Check plugin directory exists:**
   ```bash
   ls -ld plugin-repos/plugin-id/
   ```

2. **Verify manifest.json:**
   ```bash
   cat plugin-repos/plugin-id/manifest.json
   # Verify all required fields present
   ```

3. **Check dependencies installed.** Install them with `sudo`: the display
   service runs as root and does not see packages pip put in your user's
   `~/.local` (see [PLUGIN_DEPENDENCY_GUIDE.md](PLUGIN_DEPENDENCY_GUIDE.md)):
   ```bash
   if [ -f plugin-repos/plugin-id/requirements.txt ]; then
     sudo python3 -m pip install --break-system-packages --no-cache-dir -r plugin-repos/plugin-id/requirements.txt
   fi
   ```

4. **Check logs for plugin errors:**
   ```bash
   sudo journalctl -u ledmatrix -f | grep plugin-id
   ```

5. **Load and render the plugin headlessly:**
   ```bash
   python3 scripts/check_plugin.py --plugin plugin-id
   ```

#### Panel Frozen, or the Display Restarts Every Few Minutes

**Symptoms:**
- The panel stops changing while `systemctl status ledmatrix` says `active`
- The display restarts on its own, a couple of minutes after it froze
- `/api/v3/health` shows `checks.display_loop.status` as `stalled`

The display's render loop checks in with systemd every few seconds
(`WatchdogSec=120` in `ledmatrix.service`) and writes a heartbeat to
`/run/ledmatrix/display-heartbeat.json`. When the loop gets stuck -- almost
always inside one plugin's `display()` -- the check-ins stop, and after two
minutes systemd kills and restarts the display. The kill dumps every thread's
stack into the log, so it says which plugin was stuck.

**Solutions:**

1. **Find the stuck plugin.** Look for the watchdog kill and the stack dump
   after it. The render loop is the thread whose stack runs through
   `display_controller.py` in `run` (usually the `Current thread` block);
   the first `plugin-repos/...` file in it is the plugin:
   ```bash
   sudo journalctl -u ledmatrix --since "1 hour ago" | grep -A40 "Watchdog timeout"
   ```

2. **Check the heartbeat by hand.** Its age should stay under about ten
   seconds while the display runs:
   ```bash
   cat /run/ledmatrix/display-heartbeat.json
   curl -s http://localhost:5000/api/v3/health | python3 -m json.tool | grep -A3 display_loop
   ```
   `not_reported` means the display writes no heartbeat: it has not drawn
   its first frame yet, or it runs an older version.

3. **Disable the plugin** in the web UI and report it to its author with the
   stack dump. Restarts that repeat back off from 10 seconds to two minutes
   apart, so a plugin that hangs on every start does not restart the display
   hundreds of times an hour.

4. **Is the watchdog installed?** Updates install new unit settings once the
   installer has set up `ledmatrix-refresh-units`; installs from before that
   keep their old unit until the installer is re-run (a startup warning says
   the unit differs from its template):
   ```bash
   systemctl show -p WatchdogUSec ledmatrix   # 2min once running; 0 = not installed
   sudo ./scripts/install/install_service.sh
   ```
   `WatchdogUSec` reads `15min` for the first minutes after a start: that is
   the start-up allowance, narrowed to two minutes once the first frame is on
   the panel.

5. **A plugin that legitimately blocks longer** than two minutes (it should
   not; `display()` runs on the render thread) can be given more time with a
   drop-in, `sudo systemctl edit ledmatrix`:
   ```ini
   [Service]
   WatchdogSec=300
   ```
   `WatchdogSec=0` turns the watchdog off.

#### Stale Cache Data

**Symptoms:**
- Plugin shows old data
- Data doesn't update even after restarting
- Clearing cache in web interface doesn't help

**Solutions:**

1. **Manual cache clearing:**

   The cache does not live in the project directory. The cache manager
   uses the first writable location among `/var/cache/ledmatrix`,
   `~/.ledmatrix_cache`, `/opt/ledmatrix/cache`, and
   `$TMPDIR/ledmatrix_cache`. The easiest option is the helper script:

   ```bash
   # Clear the cache with the helper script
   sudo python3 scripts/utils/clear_cache.py --clear-all

   # Or remove files manually from the cache dir in use, e.g.:
   sudo rm -rf /var/cache/ledmatrix/*

   # Restart display
   sudo systemctl restart ledmatrix
   ```

2. **Check cache permissions.** Expected: `root:ledmatrix`, `drwxrwsr-x`.
   `setup_cache.sh` restores that layout (see
   [PERMISSIONS.md](PERMISSIONS.md#repair-scripts)):
   ```bash
   ls -ld /var/cache/ledmatrix
   sudo bash scripts/install/setup_cache.sh
   ```

---

### Weather shows no data

The `ledmatrix-weather` plugin uses Open-Meteo, which is free and needs no API key
or account. An `api_key` left from an older version is ignored.

1. In the plugin's tab, check **city**, **state** and **country**
   (`location_city`, `location_state`, `location_country`), or set latitude and
   longitude instead.
2. Watch the **Logs** tab for lines with `ledmatrix-weather`.
3. Check that the Pi reaches the service:
   ```bash
   curl -s "https://api.open-meteo.com/v1/forecast?latitude=40.7&longitude=-74&current=temperature_2m"
   ```
   It should answer with a line of JSON that contains a temperature.

---

## Diagnostic Commands Reference

### Service Commands

```bash
# Check status
sudo systemctl status ledmatrix
sudo systemctl status ledmatrix-web
sudo systemctl status ledmatrix-wifi-monitor

# Start service
sudo systemctl start <service-name>

# Stop service
sudo systemctl stop <service-name>

# Restart service
sudo systemctl restart <service-name>

# Enable on boot
sudo systemctl enable <service-name>

# Disable on boot
sudo systemctl disable <service-name>

# View service file
sudo systemctl cat <service-name>

# Reload systemd after editing service files
sudo systemctl daemon-reload
```

### Log Viewing Commands

```bash
# View recent logs (last 50 lines)
sudo journalctl -u ledmatrix -n 50

# Follow logs in real-time
sudo journalctl -u ledmatrix -f

# View logs from specific time
sudo journalctl -u ledmatrix --since "1 hour ago"
sudo journalctl -u ledmatrix --since "2024-01-01 10:00:00"

# View logs until specific time
sudo journalctl -u ledmatrix --until "2024-01-01 12:00:00"

# Filter by priority (errors only)
sudo journalctl -u ledmatrix -p err

# Filter by priority (warnings and errors)
sudo journalctl -u ledmatrix -p warning

# Search logs for specific text
sudo journalctl -u ledmatrix | grep "error"
sudo journalctl -u ledmatrix | grep -i "plugin"

# View logs for multiple services
sudo journalctl -u ledmatrix -u ledmatrix-web -n 50

# Export logs to file
sudo journalctl -u ledmatrix > ledmatrix.log
```

### Network Testing Commands

```bash
# Test connectivity
ping -c 4 8.8.8.8
ping -c 4 api.openweathermap.org

# Test DNS resolution
nslookup api.openweathermap.org
dig api.openweathermap.org

# Test HTTP endpoint
curl -I http://your-pi-ip:5000
curl http://192.168.4.1:5000

# Check listening ports
sudo lsof -i :5000
sudo netstat -tuln | grep 5000

# Check network interfaces
ip addr show
nmcli device status
```

### File/Directory Verification

```bash
# Check file exists
ls -l config/config.json
ls -l plugin-repos/plugin-id/manifest.json

# Check directory structure
ls -la web_interface/
ls -la plugin-repos/

# Check file permissions
ls -l config/config_secrets.json

# Check file contents
cat config/config.json | jq .
cat config/wifi_config.json | grep auto_enable
```

### Python Import Testing

```bash
# Test core imports
python3 -c "from src.config_manager import ConfigManager; print('OK')"
python3 -c "from src.plugin_system.plugin_manager import PluginManager; print('OK')"
python3 -c "from src.display_manager import DisplayManager; print('OK')"

# Test web interface imports
python3 -c "from web_interface.app import app; print('OK')"
python3 -c "from web_interface.blueprints.api_v3 import api_v3; print('OK')"

# Test WiFi manager
python3 -c "from src.wifi_manager import WiFiManager; print('OK')"

# Test plugin import
python3 -c "
import sys
sys.path.insert(0, 'plugin-repos/plugin-id')
from manager import PluginClass
print('Plugin imports OK')
"
```

---

## Reinstalling Service Files

If a systemd service file is corrupted or missing, do NOT hand-write
one. The real unit files live in the repo's `systemd/` directory
(`ledmatrix.service`, `ledmatrix-web.service`,
`ledmatrix-wifi-monitor.service`) and contain a
`__PROJECT_ROOT_DIR__` placeholder that the install scripts substitute
with your actual checkout path:

```bash
# Reinstall the display service unit
sudo ./scripts/install/install_service.sh

# Reinstall the web interface service unit
sudo ./scripts/install/install_web_service.sh
```

`ledmatrix-web.service` runs as the user who installed LEDMatrix, not as root. For
service control and WiFi it uses a short list of `sudo` rules; see
[PERMISSIONS.md](PERMISSIONS.md). `scripts/utils/start_web_conditionally.py` starts
the web server only if `web_display_autostart` is on.

---

## Complete Diagnostic Script

Run this script for comprehensive diagnostics:

```bash
#!/bin/bash

echo "=== LEDMatrix Diagnostic Report ==="
echo ""

echo "1. Service Status:"
systemctl status ledmatrix --no-pager -n 5
systemctl status ledmatrix-web --no-pager -n 5
echo ""

echo "2. Recent Logs:"
journalctl -u ledmatrix -n 20 --no-pager
echo ""

echo "3. Configuration:"
cat config/config.json | grep -E "(web_display_autostart|enabled)"
echo ""

echo "4. Network Status:"
ip addr show | grep -E "(wlan|eth|inet )"
curl -s http://localhost:5000 > /dev/null && echo "Web interface: OK" || echo "Web interface: FAILED"
echo ""

echo "5. File Structure:"
ls -la web_interface/ | head -10
ls -la plugin-repos/ | head -10
echo ""

echo "6. Python Imports:"
python3 -c "from src.config_manager import ConfigManager" && echo "ConfigManager: OK" || echo "ConfigManager: FAILED"
python3 -c "from web_interface.app import app" && echo "Web app: OK" || echo "Web app: FAILED"
echo ""

echo "=== End Diagnostic Report ==="
```

---

## Success Indicators

A properly functioning system should show:

1. **Services Running:**
   ```
   ● ledmatrix.service - active (running)
   ● ledmatrix-web.service - active (running)
   ```

2. **Web Interface Accessible:**
   - Navigate to http://your-pi-ip:5000
   - Page loads successfully
   - Display preview visible

3. **Logs Show Normal Operation:**
   ```
   Starting LED Matrix Web Interface V3, binding to 0.0.0.0:5000
   ```

4. **Process Listening on Port:**
   ```bash
   $ sudo lsof -i :5000
   COMMAND   PID USER   FD   TYPE DEVICE SIZE/OFF NODE NAME
   python3  1234 ledpi  3u   IPv4  12345      0t0  TCP *:5000 (LISTEN)
   ```

5. **Plugins Loading:**
   - Logs show plugin initialization
   - Plugins appear in web interface
   - Display cycles through enabled plugins

---

## Emergency Recovery

If the system is completely broken:

### 1. Git Rollback

```bash
# View recent commits
git log --oneline -10

# Rollback to previous commit
git reset --hard HEAD~1

# Or rollback to specific commit
git reset --hard <commit-hash>

# On the Stable update channel HEAD is a release tag, not a branch:
# go back to an earlier release instead (the next update moves forward again)
git tag --list 'v*' --sort=-v:refname | head
git checkout --detach v3.7.0

# Restart all services
sudo systemctl restart ledmatrix
sudo systemctl restart ledmatrix-web
```

### 2. Fresh Service Installation

```bash
# Reinstall WiFi monitor
sudo ./scripts/install/install_wifi_monitor.sh

# Recreate service files (substitutes __PROJECT_ROOT_DIR__ in systemd/ units)
sudo ./scripts/install/install_service.sh
sudo ./scripts/install/install_web_service.sh

# Restart
sudo systemctl restart ledmatrix ledmatrix-web
```

### 3. Full System Reboot

```bash
# As a last resort
sudo reboot
```

---

## Related Documentation

- [WEB_INTERFACE_GUIDE.md](WEB_INTERFACE_GUIDE.md) - Web interface usage
- [WIFI_NETWORK_SETUP.md](WIFI_NETWORK_SETUP.md) - WiFi configuration
- [PLUGIN_STORE_GUIDE.md](PLUGIN_STORE_GUIDE.md) - Plugin installation
- [REST_API_REFERENCE.md](REST_API_REFERENCE.md) - API documentation
