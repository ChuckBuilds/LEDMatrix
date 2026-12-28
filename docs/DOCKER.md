# LEDMatrix in Docker

Beta. The Docker image runs your plugins and the web interface on a PC, NAS or
home server, and sends the picture to a Pi with panels
([NETWORK_DISPLAY.md](NETWORK_DISPLAY.md)). It can't drive panels itself. For a
Pi that does everything on its own, use the normal installation instead.

The image is built for PCs (amd64) and 64-bit ARM such as a Raspberry Pi.

## Set it up

1. On the server, save [`docker/compose.yaml`](../docker/compose.yaml), set your
   time zone and the address of the Pi in it, and start it:

   ```bash
   docker compose up -d
   ```

2. In the Pi's web interface, under Display > Network Display, choose "Shows the
   picture of another LEDMatrix", enter the server's address, save, and restart
   the display.
3. Open `http://<server>:5000`. Under Display, set the same rows, columns, chain
   length and orientation as on the Pi, and restart the display.

To move an existing setup, make a backup on the Pi (Backup & Restore) and
restore it in the container's web interface. Then enter the display's address
again under Display: the backup has the Pi's settings.

`TZ` and `LEDMATRIX_DISPLAY_ADDRESS` are only used on the very first start.
After that the settings are in `config/config.json`, as on a Pi.

## Updates

```bash
docker compose pull && docker compose up -d
```

The web interface's own update buttons don't apply here and say so, and there are
no weekly automatic updates, for LEDMatrix or for plugins. Update plugins in the
Plugin Manager.

## What is kept

Everything of yours is in the volume mounted on `/data`: `config`, `plugins`,
`fonts`, `uploads`, `starlark-apps`, `cache`, and `python` (packages your plugins
need). Bundled fonts, plugins and config templates in there follow the image.
`config` holds your API keys, so treat a copy of the volume as private.

To use a folder instead of the named volume, create it first and make it
writable for user 1000, or set `user: "UID:GID"` to the folder's owner (`99:100`
on Unraid).

## Good to know

- The container does not run as root and needs no extra privileges.
- Anyone who can reach port 5000 can change your settings, as on a Pi. Turn on
  the login under General, and don't forward the port to the internet.
- The server and the Pi should be on the same network. UDP port 4048 goes from
  the server to the Pi; nothing needs to be opened for it on the server.
- The Pi only accepts pictures from the address in `display.receiver.server`.
  That is the server's address, not the container's.
- Plugins that need the machine's own hardware or network discovery may not
  work with Docker's default network. `network_mode: host` helps with discovery.
- The Overview page's temperature, disk and memory figures are the server's.
- Logs: the Logs tab, or `docker compose logs -f`.
