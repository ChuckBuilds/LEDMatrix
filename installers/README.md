# Installers for the LEDMatrix server

To install LEDMatrix, see [docs/DOCKER.md](../docs/DOCKER.md#choose-how-to-install-it).
This page is for maintaining what is in this folder. All of it runs the image from
[`docker/`](../docker/).

| Folder | What it is | How a new release gets there |
| --- | --- | --- |
| `home-assistant/` | A Home Assistant app: a thin layer on the image | The release workflow puts it on the branch `home-assistant` |
| [unraid-templates](https://github.com/ChuckBuilds/unraid-templates), a repository of its own | The template for Unraid | It uses `latest` |
| `proxmox/` | A script that creates a Debian container with Docker | It uses `latest` |

## When to change something

When the image's port, `/data` or variables change: all three. `test/test_installers.py`
fails when one in this folder is forgotten; it can't see the Unraid template.

The display is set in the web interface only. As a variable it would count on the first
start and then no longer, which is confusing.

## The Home Assistant branch

Home Assistant downloads a whole branch, and `main` is over 400 MB. So the app has a
branch of its own, made by `publish_home_assistant.sh`; don't edit it by hand. The
version in `home-assistant/ledmatrix/config.yaml` is filled in there. Pre-releases are
not published.

To send out a fix to the app between releases, merge it to `main`, then run the workflow
**Home Assistant app** with the release and a number, such as `3.11.0-1`.

## Once, with the first release

1. The first image on ghcr.io is private, so the job **Home Assistant app** fails and
   says so. Make the package `ledmatrix` public in its settings on GitHub, then run the
   failed job again.
2. Try all three with the published image. They were tried on Unraid 7.4, Proxmox VE 9.2
   and Home Assistant 2026.12, all amd64, with an image copied there by hand.
3. Submit [unraid-templates](https://github.com/ChuckBuilds/unraid-templates), not this
   repository, at [ca.unraid.net/submit](https://ca.unraid.net/submit), and when it is listed, shorten the Unraid section in `docs/DOCKER.md`.
