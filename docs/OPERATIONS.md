# Running LEDMatrix from the command line

You don't need this page for normal use: the web interface starts, stops, restarts and
updates everything. It is for installing by hand, for debugging, and for people who
prefer a terminal.

## Installing by hand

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

## Starting and stopping the display

The web interface's quick actions (Start/Stop/Restart Display) call
`sudo systemctl start|stop|restart ledmatrix.service` — see
`execute_system_action()` in
[`web_interface/blueprints/api_v3/system.py`](../web_interface/blueprints/api_v3/system.py).
The service runs [`run.py`](../run.py) as root.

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

## The display service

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

## The web interface service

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

## Settings files

The system automatically handles configuration updates:
- **New installations**: Creates `config.json` from the template automatically
- **Existing installations**: Automatically adds new configuration options with default values when the system starts
- **Backup protection**: Creates a backup of your current config before applying updates
- **No conflicts**: Your custom settings are preserved while new options are added

Everything is configured via `config/config.json` and `config/config_secrets.json` and are not tracked by Git to prevent conflicts during updates.

Every key is in [CONFIG_REFERENCE.md](CONFIG_REFERENCE.md). To edit by hand:
`sudo nano config/config.json`.
