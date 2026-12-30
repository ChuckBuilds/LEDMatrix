# SSH Unavailable After Installation - Troubleshooting Guide

## Why SSH Becomes Unavailable

After running `first_time_install.sh`, SSH may become unavailable for the following reasons:

### 1. WiFi Monitor Service Enables AP Mode

**Primary Cause**: The WiFi monitor service (`ledmatrix-wifi-monitor`) automatically enables Access Point (AP) mode when it detects that the Raspberry Pi is not connected to WiFi. When AP mode is active:

- The Pi creates its own WiFi network: **LEDMatrix-Setup** (open, no password)
- The Pi's WiFi interface (`wlan0`) switches from client mode to AP mode
- **This disconnects the Pi from your original WiFi network**
- SSH becomes unavailable because the Pi is no longer on your network

### 2. Network Configuration Changes

The installation script:
- Installs and configures `hostapd` (Access Point daemon)
- Installs and configures `dnsmasq` (DHCP server for AP mode)
- These services can interfere with normal WiFi client mode

### 3. The Board Ran Out of Memory

On a 512MB or 1GB board, memory exhaustion stops `sshd` being able to fork a
session process. The connection is accepted and then closed immediately, before
any banner:

```text
kex_exchange_identification: Connection closed by remote host
```

The giveaway is that the board is otherwise healthy — ping is clean and the web
UI still responds — but nothing that needs to start a new process works, and
the panel is usually dark. Only a power cycle clears it. See
[LOW_MEMORY_BOARDS.md](LOW_MEMORY_BOARDS.md).

### 4. Reboot After Installation

If the script reboots the Pi (which it recommends), network services may restart in a different state, potentially triggering AP mode.

## How to Regain SSH Access

### Option 1: Connect to AP Mode (Recommended for Initial Setup)

1. **Find the AP Network**:
   - Look for a WiFi network named **LEDMatrix-Setup** on your phone/computer
   - It is an open network: no password

2. **Connect to the AP**:
   - Connect your device to the **LEDMatrix-Setup** network
   - The Pi will have IP address: `192.168.4.1`

3. **SSH via AP Mode**:
   ```bash
   ssh ledpi@192.168.4.1
   ```

4. **Disable AP Mode and Reconnect to WiFi**:
   Once connected via SSH:
   ```bash
   # Check WiFi status
   nmcli device status
   
   # Join your WiFi network. This ends the hotspot, and with it this SSH
   # connection: reconnect over your own network.
   sudo nmcli device wifi connect "YourWiFiSSID" password "YourPassword"
   
   # Or use the web interface at http://192.168.4.1:5000
   # Navigate to WiFi tab and connect to your network
   ```

### Option 2: Disable WiFi Monitor Service Temporarily

Use this with a keyboard and monitor, or over Ethernet. **Not over the
`LEDMatrix-Setup` network:** it ends your connection halfway, and if joining your WiFi
then fails, the Pi can no longer be reached. Over that network, use Option 1.

```bash
# Stop the WiFi monitor service
sudo systemctl stop ledmatrix-wifi-monitor

# Disable it from starting on boot (optional)
sudo systemctl disable ledmatrix-wifi-monitor

# Turn the setup hotspot off
curl -X POST http://localhost:5000/api/v3/wifi/ap/disable
# or, if the web interface is not running:
sudo systemctl stop hostapd dnsmasq
sudo nmcli connection down LEDMatrix-Setup-AP

# Reconnect to your WiFi network
sudo nmcli device wifi connect "YourWiFiSSID" password "YourPassword"
```

### Option 3: Use Ethernet Connection

If your Pi is connected via Ethernet:
- SSH should remain available via Ethernet even if WiFi is in AP mode
- Connect via: `ssh ledpi@<pi-ip-address>`

### Option 4: Physical Access

If you have physical access to the Pi:
1. Connect a keyboard and monitor
2. Log in locally
3. Follow Option 2 to disable AP mode and reconnect to WiFi

## Preventing SSH Loss in the Future

### Method 1: Configure WiFi Before Installation

Before running `first_time_install.sh`, ensure WiFi is properly configured and connected:

```bash
# Check WiFi status
nmcli device status

# If not connected, connect to WiFi
sudo nmcli device wifi connect "YourWiFiSSID" password "YourPassword"

# Verify connection
ping -c 3 8.8.8.8
```

### Method 2: Disable WiFi Monitor Service

If you don't need the WiFi setup feature:

```bash
# After installation, disable the WiFi monitor service
sudo systemctl stop ledmatrix-wifi-monitor
sudo systemctl disable ledmatrix-wifi-monitor
```

### Method 3: Configure WiFi Monitor to Not Auto-Enable AP

Turn off `auto_enable_ap_mode` so the monitor never starts AP mode on its
own (you can still enable AP mode by hand). Either switch off
**Auto-Enable AP Mode** in the web interface's **WiFi** tab, or use the API:

```bash
curl -X POST http://<pi-ip-address>:5000/api/v3/wifi/ap/auto-enable \
  -H "Content-Type: application/json" \
  -d '{"auto_enable_ap_mode": false}'
```

Or set `"auto_enable_ap_mode": false` in `config/wifi_config.json` by hand.
The WiFi monitor notices the change by itself; no restart is needed.

## Verification Steps

After regaining SSH access, verify your installation:

```bash
cd ~/LEDMatrix   # wherever you installed LEDMatrix
./scripts/verify_installation.sh
```

This script will check:
- Systemd services status
- Python dependencies
- Configuration files
- File permissions
- Web interface availability (`ledmatrix-web` listening on port 5000)
- Network connectivity

Once it passes, the web interface is at `http://<pi-ip>:5000`.

## Quick Reference Commands

```bash
# Check WiFi status
nmcli device status
nmcli device wifi list

# Check AP mode status
sudo systemctl status hostapd
sudo systemctl status dnsmasq

# Check WiFi monitor service
sudo systemctl status ledmatrix-wifi-monitor

# View WiFi monitor logs
sudo journalctl -u ledmatrix-wifi-monitor -f

# Connect to WiFi
sudo nmcli device wifi connect "SSID" password "password"

# Turn the setup hotspot off
curl -X POST http://localhost:5000/api/v3/wifi/ap/disable
# or, if the web interface is not running:
sudo systemctl stop hostapd dnsmasq
sudo nmcli connection down LEDMatrix-Setup-AP

# Restart network services
sudo systemctl restart NetworkManager
```

## Web Interface Access

Even if SSH is unavailable, you can access the web interface:

1. **Via AP Mode**: Connect to **LEDMatrix-Setup** network and visit `http://192.168.4.1:5000`
2. **Via WiFi**: If WiFi is connected, visit `http://<pi-ip-address>:5000`
3. **Via Ethernet**: Visit `http://<pi-ip-address>:5000`

The web interface allows you to:
- Configure WiFi connections
- Enable/disable AP mode
- Check service status
- View logs
- Manage the LED Matrix display

## Summary

**SSH becomes unavailable because** — two unrelated causes, and they need
different responses:

*AP mode (most common):*
- WiFi monitor service enables AP mode when WiFi disconnects
- AP mode switches WiFi from client to access point mode
- Pi loses connection to your original network

*Memory exhaustion (low-memory boards):*
- The board runs out of memory, so `sshd` cannot fork a session process
- The connection is accepted and closed before any banner
- Ping still answers and the web UI still responds, so it looks healthy
- The panel is usually dark and the service cannot restart
- **Only a power cycle clears this** — there is no remote recovery, because
  every remote route needs a new process
- Prevention and tuning: [LOW_MEMORY_BOARDS.md](LOW_MEMORY_BOARDS.md)

**To regain SSH**:
1. Connect to **LEDMatrix-Setup** AP network (open, no password)
2. SSH to `192.168.4.1`
3. Disable AP mode and reconnect to your WiFi network
4. Or disable the WiFi monitor service if not needed

**To prevent future issues**:
- Ensure WiFi is connected before installation
- Or disable WiFi monitor service if you don't need AP mode feature

