# LEDMatrix in Docker

Beta. The image is published from the first release that includes it. Until then,
or to try a branch, [build it yourself](#build-it-yourself).

The Docker image runs your plugins and the web interface on a PC, NAS or
home server, and sends the picture to a Pi with panels
([NETWORK_DISPLAY.md](NETWORK_DISPLAY.md)) or an ESP32 board ([WLED.md](WLED.md)). It can't drive panels itself. For a
Pi that does everything on its own, use the normal installation instead.

The image is built for PCs (amd64) and 64-bit ARM such as a Raspberry Pi.

## Set it up

You need Docker with Compose on the server, and a Pi with LEDMatrix installed and
its panels working. (With an ESP32, do step 1 of [WLED.md](WLED.md) instead of
step 1 here, and its steps 2 and 3 once the container runs.)

1. In the Pi's web interface, under Display > Network Display, choose "Shows the
   picture of another LEDMatrix", enter the server's address, save, and restart
   the display. The panel now says "No signal" and shows the Pi's address.
2. On the server, save [`docker/compose.yaml`](../docker/compose.yaml), set your
   time zone, the Pi's address and what kind of device it is in it, and start it:

   ```bash
   docker compose up -d
   ```

3. Open `http://<server>:5000`. On the Display tab, the status line under Network
   Display says whether the picture arrives. If it says that the sizes differ,
   choose **Use the display's panel settings** below it, save, and choose Restart
   Display Service on the Overview tab. Without that button, or for anything
   else, see [NETWORK_DISPLAY.md](NETWORK_DISPLAY.md#set-it-up).
4. Install and set up plugins in this web interface, not on the Pi.

To move an existing setup, make a backup on the Pi (Backup & Restore) and
restore it in the container's web interface. Then enter the display's address
again under Display: the backup has the Pi's settings.

`TZ`, `LEDMATRIX_DISPLAY_ADDRESS` and `LEDMATRIX_DISPLAY_DEVICE` are only used on
the very first start.
After that the settings are in `config/config.json`, as on a Pi.

The Overview tab shows the processor and memory use of the container, not of the
whole computer. Settings that only matter for panels on a Pi are hidden.

## Displays of different sizes

Displays that show the same picture must be the same size: a picture made for one
size can't be read when it is shrunk to another. **Matching sizes are the simplest
choice**: one LEDMatrix, and the displays stay in step.

For displays of different sizes, or with different plugins, run one LEDMatrix for
each. [`docker/compose.two-displays.yaml`](../docker/compose.two-displays.yaml) does
that for two. Each draws for its own display, so text and logos fit, and has its own
web page, on ports 5000 and 5001. An existing setup made with `compose.yaml` goes on
as the first one; stop it before you start this file. Keep in mind that:

- the two don't change screens at the same moment;
- plugins and settings are set up twice. A backup from the first (Backup & Restore)
  can be restored in the second; then enter the second display's address and size
  again;
- each took 110 to 140 MB of memory in our tests;
- every `docker compose` command, such as an update, needs the same
  `-f compose.two-displays.yaml`. Without it, Docker uses `compose.yaml`.

## Updates

```bash
docker compose pull && docker compose up -d
```

The web interface has no button for this in Docker, and there are no weekly
automatic updates. With two displays:
`docker compose -f compose.two-displays.yaml pull`, then the same with `up -d`.

Update plugins in the Plugin Manager. To stay on one version,
put it in `compose.yaml` instead of `latest`, without the `v`:
`ghcr.io/chuckbuilds/ledmatrix:3.11.0`.

## What is kept

Everything of yours is in the volume mounted on `/data`: `config`, `plugins`,
`fonts`, `uploads`, `starlark-apps`, `cache`, and `python` (packages your plugins
need). Bundled fonts, plugins and config templates in there follow the image.
`config` holds your API keys, so treat a copy of the volume as private.

To use a folder instead of the named volume, create it first and make it
writable for user 1000, or set `user: "UID:GID"` to the folder's owner (`99:100`
on Unraid).

Backup & Restore in the web interface saves your settings, fonts, uploads and the
list of plugins. To keep everything, Starlark apps included, copy the volume
while the container is stopped:

```bash
docker compose stop
docker run --rm -v ledmatrix:/data -v "$PWD":/backup debian \
  tar czf /backup/ledmatrix.tar.gz -C /data .
docker compose start
```

If you mounted a folder instead, copy that folder.

With two displays, stop and start both with `-f compose.two-displays.yaml`, and
between that copy the second volume too:

```bash
docker compose -f compose.two-displays.yaml stop
for volume in ledmatrix ledmatrix-2; do
  docker run --rm -v $volume:/data -v "$PWD":/backup debian \
    tar czf /backup/$volume.tar.gz -C /data .
done
docker compose -f compose.two-displays.yaml start
```

## Build it yourself

From a checkout of this repository:

```bash
docker build -f docker/Dockerfile -t ledmatrix .
docker run -d --name ledmatrix --restart unless-stopped -p 5000:5000 \
  -v ledmatrix:/data -e TZ=America/New_York \
  -e LEDMATRIX_DISPLAY_ADDRESS=192.168.1.50 ledmatrix
```

Podman works the same way. On Fedora and others with SELinux, add `:Z` to a
mounted folder (`-v ./data:/data:Z`); a named volume needs nothing.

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
- The Overview page's temperature and disk figures are the server's.
- Logs: the Logs tab, or `docker compose logs -f`.

## If something is wrong

| What you see | What to do |
| --- | --- |
| The container stops at once, "is not writable by user 1000" | Give user 1000 the mounted folder, or set `user:` to its owner |
| "address is empty" on the Display tab | Choose **Find displays on my network** there, or enter the Pi's address, save, restart the display |
| The panel says "No signal" | [Troubleshooting](NETWORK_DISPLAY.md#troubleshooting) |
| A plugin can't install its packages | See the Logs tab. Packages that must be compiled need tools the image doesn't have |

## For developers

`docker/supervisor.py` is the container's main process. It does systemd's job:
it starts the display service and the web interface, restarts them if they end,
and stops them cleanly. In the image `systemctl`, `journalctl` and `sudo` are
links to it, so the web interface's service buttons and logs work unchanged.
On every start it copies the image's own fonts, plugins and config templates to
`/data`, and creates `config.json` only if there is none.

`.github/workflows/docker.yml` builds and starts the image on pull requests that
change it, and publishes it on a release. A pre-release doesn't move `latest`.
Tests: `test/test_docker.py`.
