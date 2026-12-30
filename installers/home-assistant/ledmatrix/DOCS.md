# LEDMatrix

You need a display on the same network: a Raspberry Pi with LEDMatrix, or an ESP32
with WLED. To prepare one, see
[Network display](https://github.com/ChuckBuilds/LEDMatrix/blob/main/docs/NETWORK_DISPLAY.md)
or [WLED](https://github.com/ChuckBuilds/LEDMatrix/blob/main/docs/WLED.md).

1. Start the app and choose **Open Web UI**.
2. On the **Display** tab, under Network Display, enter the display's address and
   what kind of device it is. Save, and restart the display service.
3. Install plugins in the Plugin Manager.

There is nothing to set on the Configuration tab except the port. Change it there
if something else already uses 5000.

A Raspberry Pi only accepts the picture from the server address entered on it:
use the address of your Home Assistant machine.

- **Updates** arrive in Home Assistant like those of any other app.
- **Backups:** Home Assistant's backups include your settings, plugins and API
  keys, so keep them private.
- **Access:** anyone who can reach the port can change the settings. Turn on the
  login under General, and don't forward the port to the internet.
- **Problems:** look at the Log tab, then
  [report it](https://github.com/ChuckBuilds/LEDMatrix/issues).
