# Installers for the LEDMatrix server

To install LEDMatrix, see [docs/DOCKER.md](../docs/DOCKER.md#choose-how-to-install-it).
This page is for maintaining the installers. All of them run the image from
[`docker/`](../docker/).

| Where | What it is | How a new release gets there |
| --- | --- | --- |
| [`proxmox/`](proxmox/) | A script that creates a Debian container with Docker | It uses `latest` |
| [home-assistant-apps](https://github.com/ChuckBuilds/home-assistant-apps) | A Home Assistant app: a thin layer on the image | A job there looks for a new release every six hours |
| [unraid-templates](https://github.com/ChuckBuilds/unraid-templates) | The template for Unraid | It uses `latest` |

## When to change something

When the image's port, `/data` or variables change: all three.
`.github/workflows/docker.yml` starts the image as Home Assistant and Unraid do, and
`test/test_installers.py` compares the Proxmox script with `docker/compose.yaml`. Neither
can see a change that the Unraid template needs.

The display is set in the web interface only. As a variable it would count on the first
start and then no longer, which is confusing.

## Once, with the first release

1. The first image on ghcr.io is private. Make the package `ledmatrix` public in its
   settings on GitHub.
2. In home-assistant-apps, run the workflow **Follow LEDMatrix releases**, and take the
   note about the first release out of its README.
3. Try all three with the published image. They were tried on Unraid 7.4, Proxmox VE 9.2
   and Home Assistant 2026.12, all amd64, with an image copied there by hand.
4. Submit [unraid-templates](https://github.com/ChuckBuilds/unraid-templates), not this
   repository, at [ca.unraid.net/submit](https://ca.unraid.net/submit), and when it is
   listed, shorten the Unraid section in `docs/DOCKER.md`.
