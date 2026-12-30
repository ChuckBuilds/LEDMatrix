# LEDMatrix in Docker

Beta. The image is published from the first release that includes it. Until then,
or to try a branch, [build it yourself](#build-it-yourself).

The Docker image runs your plugins and the web interface on a PC, NAS or
home server, and sends the picture to a Pi with panels
([NETWORK_DISPLAY.md](NETWORK_DISPLAY.md)) or an ESP32 board ([WLED.md](WLED.md)). It can't drive panels itself. For a
Pi that does everything on its own, use the normal installation instead.

The image is built for PCs (amd64) and 64-bit ARM such as a Raspberry Pi.

## Choose how to install it

| The server is | Do this |
| --- | --- |
| A machine with Docker | [Set it up](#set-it-up) with Docker Compose |
| Home Assistant OS | [Add it as an app](#home-assistant) (formerly add-on) |
| Unraid | [Use the template](#unraid) |
| Proxmox VE | [Run one command](#proxmox-ve) |

All of them run the same image, and need a release that includes it. With the last
three, prepare the display first (step 1 below) and go on with steps 3 and 4
afterwards.

## Set it up

You need Docker with Compose on the server, and a Pi with LEDMatrix installed and
its panels working. (With an ESP32, do step 1 of [WLED.md](WLED.md) instead of
step 1 here, and its steps 2 and 3 once the container runs.)

1. In the Pi's web interface, under Display > Network Display, choose "Shows the
   picture of another LEDMatrix", enter the server's address, save, and restart
   the display. The panel now says "No signal" and shows the Pi's address.
2. On the server, save [`docker/compose.yaml`](../docker/compose.yaml), set your
   time zone in it, and start it:

   ```bash
   docker compose up -d
   ```

3. Open `http://<server>:5000`. On the Display tab, under Network Display, choose
   **Find displays on my network** and add the Pi, or add it by hand with its address
   and size. Save, and choose Restart Display Service on the Overview tab. The status
   line under Network Display then says whether the picture arrives. If it says that the sizes differ,
   choose **Use the size it says it has** in the display's entry, save, and restart
   again. For anything else, see [NETWORK_DISPLAY.md](NETWORK_DISPLAY.md#set-it-up).
4. Install and set up plugins in this web interface, not on the Pi.

To move an existing setup, make a backup on the Pi (Backup & Restore) and
restore it in the container's web interface. Then enter the display's address
again under Display: the backup has the Pi's settings.

`TZ` is only used on the very first start. After that the settings are in `config/config.json`, as on a Pi.

The Overview tab shows the processor and memory use of the container, not of the
whole computer. Settings that only matter for panels on a Pi are hidden.

## Home Assistant

This needs Home Assistant OS, on a 64-bit PC or Pi. It runs the LEDMatrix server; to
control a display from Home Assistant, see
[MQTT and Home Assistant](../integrations/mqtt_bridge/README.md).

1. In Settings > Apps, open the app store, then Repositories in the menu at the top
   right, and add this address:

   ```text
   https://github.com/ChuckBuilds/home-assistant-apps
   ```

2. Install LEDMatrix from the store and start it. The first time, this downloads about
   600 MB.
3. Choose **Open Web UI**, and enter the display's address on the Display tab.

Another port can be set on the app's Configuration tab. New versions appear in Home
Assistant like those of any other app. Its backups include your settings, plugins and
API keys.

## Unraid

Until LEDMatrix is listed in the Apps tab, add the template by hand. In Unraid's
terminal:

```bash
curl -fsSL -o /boot/config/plugins/dockerMan/templates-user/my-LEDMatrix.xml \
  https://raw.githubusercontent.com/ChuckBuilds/unraid-templates/main/templates/ledmatrix.xml
```

Then on the Docker tab choose **Add Container**, pick LEDMatrix under Template, and
apply. If port 5000 is taken (Frigate uses it, too), change it there. Then open the
WebUI from the container's icon, and enter the display's address on the Display tab.
Your data is in `/mnt/user/appdata/ledmatrix`. To update, use the
Docker tab.

## Proxmox VE

In the shell of a Proxmox VE host (8.4 or newer), as root:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/ChuckBuilds/LEDMatrix/main/installers/proxmox/ledmatrix.sh)"
```

This creates an unprivileged Debian container (LXC) with Docker and LEDMatrix in it.
It shows what it will create and asks before it does. At the end it says where the web
interface is.
[Read the script](../installers/proxmox/ledmatrix.sh) first if you like. To choose
something yourself, put it in front of the command, as in
`STORAGE=local-zfs VLAN=20 bash -c ...`:

| Setting | Default |
| --- | --- |
| `CTID`, `CT_HOSTNAME` | The next free number, `ledmatrix` |
| `CORES`, `MEMORY` (MB), `DISK` (GB) | 2, 1024, 8 |
| `STORAGE`, `TEMPLATE_STORAGE` | `local-lvm`, `local-zfs` or `local` if it takes containers or templates, else the first that does |
| `BRIDGE`, `VLAN` | `vmbr0`, none |
| `IP`, `GATEWAY` | `dhcp`; or as in `192.168.1.60/24` and `192.168.1.1` |

To update LEDMatrix, run `pct exec <number> -- update` on the host. Debian itself is
updated separately, with `apt` in the container.

## Displays of different sizes

Displays that show the same picture must be the same size: a picture made for one
size can't be read when it is shrunk to another. Displays side by side need only the
same height. **Matching sizes are the simplest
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

This is for Docker Compose; the sections above say how the others update.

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
`fonts`, `uploads`, `starlark-apps`, `data` (such as the history of plugin updates),
`cache`, and `python` (packages your plugins need). Bundled fonts, plugins and config templates in there follow the image.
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
  -v ledmatrix:/data -e TZ=America/New_York ledmatrix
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
| "Add a network display first" on the Display tab | Choose **Find displays on my network** there, or add it by hand with its address, width and height. Save, restart the display |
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

What Proxmox needs is in [`installers/`](../installers/README.md), which also says where
the Home Assistant app and the Unraid template are.
